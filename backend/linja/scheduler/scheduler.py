"""Scheduler (ARCHITECTURE §11): periodic sync, deadline reminders, the fallback
submission policy, and catch-up after sleep or restart.

Nothing is pre-registered. Each tick derives what is due from the database and
records what it did in ``job_mark``, so missed nodes are handled on the next tick
after a restart or wake-up, and nothing happens twice.

Fallback submission is off unless the user enabled it (AGENTS.md rule 3) and is
done only through the submission service (rule 2).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from linja import canvas_session, services
from linja.core import activity, todos
from linja.core.db import record_event
from linja.i18n import t
from linja.scheduler.sync import SyncAuthError
from linja.submission import service as submission
from linja.submission.service import Outcome, SubmissionTarget
from linja.workspace import mine

log = logging.getLogger(__name__)

REMINDERS = {"24h": timedelta(hours=24), "3h": timedelta(hours=3)}
ISO = "%Y-%m-%dT%H:%M:%SZ"


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime(ISO)


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(UTC)


def marked(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT fired_at FROM job_mark WHERE key = ?", (key,)).fetchone()
    return row["fired_at"] if row else None


def mark(conn: sqlite3.Connection, key: str, at: datetime) -> None:
    conn.execute(
        "INSERT INTO job_mark (key, fired_at) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET fired_at = excluded.fired_at",
        (key, _iso(at)),
    )


def effective_policy(conn: sqlite3.Connection, aid: int) -> tuple[str, int]:
    """Assignment setting wins over the course setting; default is off (rule 3)."""
    row = conn.execute(
        "SELECT p.mode, p.minutes FROM fallback_policy p WHERE p.scope = 'assignment' AND p.scope_id = ? "
        "UNION ALL SELECT p.mode, p.minutes FROM fallback_policy p JOIN assignment a ON a.course_id = p.scope_id "
        "WHERE p.scope = 'course' AND a.id = ? LIMIT 1",
        (aid, aid),
    ).fetchone()
    return (row["mode"], int(row["minutes"])) if row else ("off", 0)


SELF_SCAN_MINUTES = 5


class Scheduler:
    def __init__(
        self,
        ctx: services.Context,
        interval_s: float = 60.0,
        target_factory: Callable[[], SubmissionTarget | None] = lambda: None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.ctx = ctx
        self.interval_s = interval_s
        self.target_factory = target_factory
        self.clock = clock
        self._last_tick: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ tick

    def tick(self) -> list[str]:
        """One pass. Returns a short log of what was done (for tests and debugging)."""
        now = self.clock()
        done: list[str] = []
        conn = self.ctx.connect()
        try:
            if self._last_tick is not None and (now - self._last_tick).total_seconds() > self.interval_s * 3 + 120:
                # The wall clock jumped: the machine slept. Catch up now (§11, REQUIREMENTS §9).
                record_event(conn, "wake_detected", slept_s=int((now - self._last_tick).total_seconds()))
                done.append("wake")
            self._last_tick = now
            done += self._session(conn, now)
            done += self._sync(conn, now)
            done += self._reminders(conn, now)
            done += self._fallback(conn, now)
            done += self._watch_drafts(conn, now)
            done += self._weekly(conn, now)
            done += self._tidy_libraries(conn, now)
            done += self._own_courses(conn, now)
            services.refresh_term(self.ctx, conn, now)
        finally:
            conn.close()
        return done

    def _tidy_libraries(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        """Each course's files sorted by the current name rules, once per rules version
        (REQUIREMENTS §4.9 名字说了算). Offline: an expired Canvas login must not keep a
        library in its old categories."""
        from linja.learning.batches import retire_extra_questions
        from linja.library.catalog import RULES_VERSION
        from linja.library.sync import tidy_library

        done = []
        for course in conn.execute("SELECT * FROM course").fetchall():
            key = f"library-rules:{RULES_VERSION}:{course['id']}"
            if marked(conn, key):
                continue
            try:
                n = tidy_library(conn, course)
                # Then the questions those files and earlier batches left over the caps.
                n += retire_extra_questions(conn, int(course["id"]))
            except OSError as err:  # a locked file: try again next tick
                record_event(conn, "library_tidy_failed", "course", course["id"], error=str(err)[:200])
                continue
            mark(conn, key, now)
            if n:
                done.append(f"tidy:{course['id']}:{n}")
        return done

    def _own_courses(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        """REQUIREMENTS §4.15: what the student put into a course's folder is found within minutes."""
        last = marked(conn, "self-scan")
        if last and now - _parse(last) < timedelta(minutes=SELF_SCAN_MINUTES):
            return []
        mark(conn, "self-scan", now)
        from linja.selfcourse import self_courses
        from linja.selfcourse import service as self_service

        ids = [int(c["id"]) for c in self_courses(conn)]
        for cid in ids:
            self_service.refresh(self.ctx, cid)
        return [f"self-scan:{len(ids)}"] if ids else []

    def _session(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        """One login that lasts (ARCHITECTURE §6 会话续期)."""
        cfg = self.ctx.load_config()
        if not cfg.canvas.base_url or cfg.canvas.auth != "cookie":
            return []
        done = []
        try:
            client = self.ctx.canvas(cfg)
            if client is not None:
                state = canvas_session.keep(conn, client, now)
                done += [f"session:{state}"] if state else []
        except Exception as err:  # noqa: BLE001 - no network is no reason to think anything of the login
            log.info("Canvas session not renewed this time: %s", type(err).__name__)
        if canvas_session.tell(conn, now):
            done.append("session:told")
        return done

    def _sync(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        cfg = self.ctx.load_config()
        if not cfg.canvas.base_url or cfg.sync_interval_hours <= 0:
            return []
        if not services.downloads_agreed(conn, cfg):
            return []  # REQUIREMENTS §8.3: the student has not been told yet what comes down
        if canvas_session.lost_since(conn) is not None:
            return []  # it would only be refused again; a restored session syncs at once
        last = marked(conn, "sync")
        if last and now - _parse(last) < timedelta(hours=cfg.sync_interval_hours):
            return []
        mark(conn, "sync", now)  # mark first: a failing sync must not retry every minute
        try:
            services.sync(self.ctx, conn)
            return ["sync"]
        except services.NotConfigured:
            return []
        except services.SyncBusy:
            return ["sync:busy"]  # someone pressed "sync now"; that sync covers this one
        except SyncAuthError:
            return ["sync:auth"]  # noted by the sync; canvas_session does the rest
        except Exception as err:  # noqa: BLE001 - network trouble must not kill the scheduler
            record_event(conn, "sync_failed", error=f"{type(err).__name__}: {err}"[:300])
            return ["sync:error"]

    def _reminders(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        done = []
        rows = conn.execute(
            "SELECT a.id, a.title, a.due_at, a.state FROM assignment a WHERE a.due_at IS NOT NULL AND a.due_at > ? "
            f"AND a.due_at <= ? AND {activity.active_sql('a')}",
            (_iso(now), _iso(now + REMINDERS["24h"]), activity.now_iso(now)),
        ).fetchall()
        for a in rows:
            due = _parse(a["due_at"])
            if conn.execute(
                "SELECT 1 FROM submission WHERE assignment_id = ? AND status = 'CONFIRMED'", (a["id"],)
            ).fetchone():
                continue  # already handed in
            for label, before in REMINDERS.items():
                key = f"remind:{a['id']}:{label}"
                if now >= due - before and not marked(conn, key):
                    mark(conn, key, now)
                    record_event(conn, "deadline_reminder", "assignment", a["id"], window=label, due_at=a["due_at"])
                    done.append(key)
        return done

    def _fallback(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        done = []
        rows = conn.execute(
            "SELECT DISTINCT a.id, a.due_at, a.lock_at, a.state FROM assignment a "
            "LEFT JOIN fallback_policy pa ON pa.scope = 'assignment' AND pa.scope_id = a.id "
            "LEFT JOIN fallback_policy pc ON pc.scope = 'course' AND pc.scope_id = a.course_id "
            "WHERE COALESCE(pa.mode, pc.mode, 'off') != 'off'"
        ).fetchall()
        for a in rows:
            aid = int(a["id"])
            key = f"fallback:{aid}"
            if marked(conn, key):
                continue
            if conn.execute(
                "SELECT 1 FROM submission WHERE assignment_id = ? AND status IN ('CONFIRMED', 'UNCONFIRMED')", (aid,)
            ).fetchone():
                mark(conn, key, now)
                continue
            mode, minutes = effective_policy(conn, aid)
            if mode == "on_done":
                if a["state"] not in submission.SUBMITTABLE_STATES:
                    continue
            elif mode == "before_deadline":
                if not a["due_at"]:
                    continue
                due = _parse(a["due_at"])
                if now < due - timedelta(minutes=minutes):
                    continue
                closes = _parse(a["lock_at"]) if a["lock_at"] else due
                if now >= closes:
                    # Missed (e.g. the computer slept through it): never submit late.
                    mark(conn, key, now)
                    self._urgent(conn, aid, "fallback_missed", t("todo.fallback_missed"))
                    done.append(f"{key}:missed")
                    continue
            else:
                continue
            result = submission.submit(conn, aid, mode, self.target_factory())  # type: ignore[arg-type]
            if result.outcome in (Outcome.CONFIRMED, Outcome.UNCONFIRMED, Outcome.UNSUPPORTED):
                mark(conn, key, now)
            elif (
                result.outcome is Outcome.REFUSED
                and result.reason == "blocking_todos"
                and not marked(conn, f"{key}:blocked")
            ):
                # §4.8: do not submit while something blocks it; tell the user once, retry later.
                mark(conn, f"{key}:blocked", now)
                self._urgent(conn, aid, "fallback_blocked", t("todo.fallback_blocked"))
            done.append(f"{key}:{result.outcome}:{result.reason}")
        return done

    def _watch_drafts(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        """ARCHITECTURE §10: notice edits in mine/draft (no snapshot)."""
        done = []
        for a in conn.execute("SELECT id, dir FROM assignment").fetchall():
            draft = Path(a["dir"]) / "mine" / "draft"
            if not draft.is_dir():
                continue
            h = mine.tree_hash(draft)
            if h is None:
                continue
            key = f"mine:{a['id']}:{h[:16]}"
            if not marked(conn, key):
                mark(conn, key, now)
                record_event(conn, "mine_changed", "assignment", a["id"])
                done.append(key)
        return done

    def _weekly(self, conn: sqlite3.Connection, now: datetime) -> list[str]:
        """REQUIREMENTS §4.10 每周学习包: one per course and week, made by the executor."""
        if not self.ctx.load_config().learning.auto:
            return []
        from linja.learning import weekly

        return [f"weekly:{i}" for i in weekly.ensure_current(conn, now)]

    @staticmethod
    def _urgent(conn: sqlite3.Connection, aid: int, reason: str, body: str) -> None:
        record_event(conn, "urgent_notification", "assignment", aid, reason=reason)
        todos.add(conn, todos.NewTodo(todos.Kind.FALLBACK, "blocking", body), aid, dedupe=True)
        todos.write_todo_md(conn, aid)

    # ------------------------------------------------------------------ loop

    def _loop(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.tick()
            except Exception:
                log.exception("scheduler tick failed")
            self._stop.wait(max(1.0, self.interval_s - (time.monotonic() - started)))

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="linja-scheduler", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
