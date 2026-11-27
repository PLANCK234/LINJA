"""Desktop pet state (ARCHITECTURE §14, DESIGN.md §6). The pet window only renders what
this returns; deciding *what* the pet shows is business logic and lives here (§1).

Bubble copy follows DESIGN §6 and §8: something concrete and the next step, at most
two buttons, no exclamation marks.

What the pet says on its own (DESIGN §6 说话, owner 2026-11-19) is decided here too:
study reminders first (each at most once a day), otherwise a tip from the knowledge
base or a quick quiz from the question bank. Never while a state bubble is up, in
focus mode, while the student asked for quiet, or sooner than the chosen interval.
"""

from __future__ import annotations

import json
import random
import re
import sqlite3
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from linja.core import activity
from linja.core.states import IN_PROGRESS
from linja.i18n import language, t
from linja.learning import translate

ISO = "%Y-%m-%dT%H:%M:%SZ"


@dataclass
class Bubble:
    text: str
    actions: list[dict[str, str]] = field(default_factory=list)  # {label, href}, at most two
    sticky: bool = False  # "needs you" and urgent stay until dismissed (DESIGN §6)


@dataclass
class PetState:
    state: str  # idle | new_assignment | working | done | needs_you | deadline | submission
    urgent: bool = False
    target: str = "#/"  # where clicking the pet should go
    bubble: Bubble | None = None
    talk_every_s: int = 0  # how often the pet asks /api/pet/line; 0: it does not talk
    character: str = "berry"  # which drawing the page uses (DESIGN §6): berry | tide
    sound: bool = True  # whether the page plays its short sound effects
    volume: int = 60

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _iso(dt: datetime) -> str:
    return dt.strftime(ISO)


def pet_state(conn: sqlite3.Connection, focus: bool = False, now: datetime | None = None) -> PetState:
    now = now or datetime.now(UTC)

    # 1. Submission result that is not a confirmed success.
    sub = conn.execute(
        "SELECT s.status, a.id, a.title FROM submission s JOIN assignment a ON a.id = s.assignment_id "
        "WHERE s.status IN ('UNCONFIRMED', 'FAILED') AND s.updated_at >= ? ORDER BY s.id DESC LIMIT 1",
        (_iso(now - timedelta(days=2)),),
    ).fetchone()
    if sub is not None:
        return PetState(
            "submission",
            urgent=True,
            target=f"#/assignments/{sub['id']}",
            bubble=Bubble(
                t(f"pet.submission.{sub['status']}", title=sub["title"]),
                [{"label": t("pet.open"), "href": f"#/assignments/{sub['id']}"}],
                sticky=True,
            ),
        )

    # 2. Something only the student can do.
    blocking = conn.execute(
        "SELECT t.assignment_id, a.title FROM todo t LEFT JOIN assignment a ON a.id = t.assignment_id "
        "WHERE t.status = 'open' AND t.level = 'blocking' AND t.kind != 'connection' "
        f"AND (t.assignment_id IS NULL OR {activity.active_sql('a')}) ORDER BY a.due_at IS NULL, a.due_at, t.id",
        (activity.now_iso(now),),
    ).fetchall()
    if blocking:
        first = blocking[0]
        href = f"#/assignments/{first['assignment_id']}" if first["assignment_id"] else "#/"
        text = t("pet.needs_you", n=len(blocking), title=first["title"] or t("cli.todo_global"))
        return PetState(
            "needs_you",
            target=href,
            bubble=Bubble(text, [{"label": t("pet.open"), "href": href}], sticky=True),
        )

    # 3. Due within 3 hours and not submitted.
    def due_within(hours: int) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT a.id, a.title, a.due_at FROM assignment a WHERE a.due_at > ? AND a.due_at <= ? AND NOT EXISTS "
            "(SELECT 1 FROM submission s WHERE s.assignment_id = a.id AND s.status = 'CONFIRMED') "
            f"AND {activity.active_sql('a')} ORDER BY a.due_at LIMIT 1",
            (_iso(now), _iso(now + timedelta(hours=hours)), activity.now_iso(now)),
        ).fetchone()

    soon = due_within(3)
    if soon is not None:
        return PetState(
            "deadline",
            urgent=True,
            target=f"#/assignments/{soon['id']}",
            bubble=Bubble(
                t("pet.deadline", title=soon["title"]),
                [{"label": t("pet.open"), "href": f"#/assignments/{soon['id']}"}],
                sticky=True,
            ),
        )

    def quiet(state: PetState) -> PetState:
        # Focus mode: only urgent bubbles (DESIGN §6).
        if focus:
            state.bubble = None
        return state

    # 4. Working.
    placeholders = ",".join("?" for _ in IN_PROGRESS)
    working = conn.execute(
        f"SELECT COUNT(*) FROM assignment WHERE state IN ({placeholders})", tuple(IN_PROGRESS)
    ).fetchone()[0]
    if working:
        return PetState("working")  # no bubble while working (DESIGN §6 table)

    # 5. Newly discovered, waiting for a decision.
    new = conn.execute(
        "SELECT a.id, a.title FROM assignment a WHERE a.state = 'AWAITING_GO' AND a.discovered_at >= ? "
        f"AND {activity.active_sql('a')} ORDER BY a.id DESC",
        (_iso(now - timedelta(days=1)), activity.now_iso(now)),
    ).fetchall()
    if new:
        return quiet(
            PetState(
                "new_assignment",
                target=f"#/assignments/{new[0]['id']}",
                bubble=Bubble(
                    t("pet.new", n=len(new), title=new[0]["title"]),
                    [{"label": t("pet.open"), "href": f"#/assignments/{new[0]['id']}"}],
                ),
            )
        )

    # 6. Just finished.
    done = conn.execute(
        "SELECT r.status, a.id, a.title FROM run r JOIN assignment a ON a.id = r.assignment_id "
        "WHERE r.finished_at >= ? AND r.status IN ('done', 'partial') ORDER BY r.id DESC LIMIT 1",
        (_iso(now - timedelta(minutes=10)),),
    ).fetchone()
    if done is not None:
        return quiet(
            PetState(
                "done",
                target=f"#/assignments/{done['id']}",
                bubble=Bubble(t(f"pet.done.{done['status']}", title=done["title"])),
            )
        )

    # 7. Due within 24 hours.
    later = due_within(24)
    if later is not None:
        return quiet(
            PetState(
                "deadline",
                target=f"#/assignments/{later['id']}",
                bubble=Bubble(t("pet.deadline_day", title=later["title"])),
            )
        )

    return PetState("idle")


# ------------------------------------------------------------------ talking

TALK_EVERY = {"off": 0, "sometimes": 45 * 60, "often": 15 * 60}
QUIET_FOR = timedelta(hours=2)
_LABEL = re.compile(r"\*\*[^*]{1,40}\*\*\s*[:：]?\s*")  # noqa: RUF001 - Chinese colon after a label


def _marked(conn: sqlite3.Connection, key: str) -> datetime | None:
    row = conn.execute("SELECT fired_at FROM job_mark WHERE key = ?", (key,)).fetchone()
    return datetime.strptime(row[0], ISO).replace(tzinfo=UTC) if row else None


def _mark(conn: sqlite3.Connection, key: str, at: datetime) -> None:
    conn.execute(
        "INSERT INTO job_mark (key, fired_at) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET fired_at = excluded.fired_at",
        (key, _iso(at)),
    )


def be_quiet(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    """The bubble's "安静一会儿": no lines for two hours."""
    _mark(conn, "pet:quiet_until", (now or datetime.now(UTC)) + QUIET_FOR)


def is_quiet(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    """Within the two hours after "安静一会儿" (no lines and no sound, DESIGN §6)."""
    quiet = _marked(conn, "pet:quiet_until")
    return quiet is not None and (now or datetime.now(UTC)) < quiet


def gist(body: str, limit: int = 90) -> str:
    """The first sentence of a knowledge point, without its bold labels and maths markers."""
    text = _LABEL.sub("", body.replace("$$", " ").replace("$", ""))
    text = " ".join(text.split())
    first = re.split(r"(?<=[。！？；.!?;])\s?", text, maxsplit=1)[0]  # noqa: RUF001 - Chinese sentence ends
    return first if len(first) <= limit else first[: limit - 1] + "…"


def _local_day(now: datetime) -> str:
    return now.astimezone().strftime("%Y-%m-%d")


def _once_today(conn: sqlite3.Connection, kind: str, now: datetime) -> bool:
    """True the first time a reminder is asked for today (and marks it)."""
    key = f"pet:nudge:{kind}:{_local_day(now)}"
    if _marked(conn, key) is not None:
        return False
    _mark(conn, key, now)
    return True


def _line(kind: str, text: str, actions: list[dict[str, str]] | None = None, quiz: Any = None) -> dict[str, Any]:
    return {"kind": kind, "text": text, "actions": actions or [], "quiz": quiz}


def _nudge(conn: sqlite3.Connection, now: datetime) -> dict[str, Any] | None:
    from linja.learning import practice

    for exam in practice.upcoming_exams(conn, now):
        if exam["source"] == "assignment":
            continue
        cid = exam["course_id"]
        if not _once_today(conn, f"exam:{cid}", now):
            continue
        course = conn.execute("SELECT code FROM course WHERE id = ?", (cid,)).fetchone()
        days = max(0, (datetime.strptime(exam["at"], ISO).replace(tzinfo=UTC) - now).days)
        n = conn.execute(
            "SELECT COUNT(*) FROM review_item ri JOIN question q ON q.id = ri.question_id WHERE q.course_id = ? "
            "AND ri.cause = 'misconception'",
            (cid,),
        ).fetchone()[0]
        return _line(
            "nudge",
            t("pet.say.exam" if n else "pet.say.examClean", course=course["code"], title=exam["title"], days=days, n=n),
            [{"label": t("pet.say.review"), "href": f"#/courses/{cid}"}],
        )
    pack = conn.execute(
        "SELECT w.course_id, w.week_no, c.code FROM weekly_pack w JOIN course c ON c.id = w.course_id "
        "LEFT JOIN practice p ON p.id = w.practice_id WHERE w.status = 'done' AND w.finished_at >= ? "
        "AND (p.id IS NULL OR p.finished_at IS NULL) ORDER BY w.id DESC LIMIT 1",
        (_iso(now - timedelta(days=7)),),
    ).fetchone()
    if pack is not None and _once_today(conn, f"weekly:{pack['course_id']}", now):
        return _line(
            "nudge",
            t("pet.say.weekly", course=pack["code"]),
            [{"label": t("pet.say.look"), "href": f"#/courses/{pack['course_id']}"}],
        )
    local = now.astimezone()
    today_start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    practised_today = conn.execute(
        "SELECT 1 FROM attempt WHERE created_at >= ? LIMIT 1", (_iso(today_start),)
    ).fetchone()
    if not practised_today and local.hour >= 18:
        summary = practice.summary(conn, now)
        if summary["today"] and _once_today(conn, "today", now):
            return _line(
                "nudge",
                t("pet.say.today", n=summary["today"], m=summary["reviews"]),
                [{"label": t("pet.say.start"), "href": "#/"}],
            )
    last = conn.execute("SELECT MAX(created_at) FROM attempt").fetchone()[0]
    away = now - datetime.strptime(last, ISO).replace(tzinfo=UTC) if last else timedelta(0)
    if away > timedelta(days=3) and _once_today(conn, "away", now):
        return _line("nudge", t("pet.say.away", days=away.days), [{"label": t("pet.say.start"), "href": "#/"}])
    return None


def _tip(conn: sqlite3.Connection, now: datetime, rng: random.Random) -> dict[str, Any] | None:
    """A knowledge point worth seeing again: weak ones and exam courses first, none
    shown in the past week."""
    from linja.learning import practice

    week_ago = _iso(now - timedelta(days=7))
    seen = {
        int(r[0].rsplit(":", 1)[1])
        for r in conn.execute("SELECT key FROM job_mark WHERE key LIKE 'pet:tip:%' AND fired_at >= ?", (week_ago,))
    }
    exam_courses = {e["course_id"] for e in practice.upcoming_exams(conn, now)}
    rows = conn.execute(
        "SELECT kp.id, kp.course_id, kp.title, kp.body, kp.importance, (SELECT COUNT(*) FROM attempt a "
        "JOIN question q ON q.id = a.question_id WHERE q.knowledge_point_id = kp.id "
        "AND a.error_type = 'misconception') AS wrong FROM knowledge_point kp WHERE kp.importance >= 2"
    ).fetchall()
    pool = [r for r in rows if r["id"] not in seen]
    if not pool:
        return None
    weights = [
        1 + 3 * min(r["wrong"], 3) + (4 if r["course_id"] in exam_courses else 0) + r["importance"] for r in pool
    ]
    kp = rng.choices(pool, weights=weights, k=1)[0]
    _mark(conn, f"pet:tip:{kp['id']}", now)
    title, body = kp["title"], kp["body"]
    full = conn.execute("SELECT * FROM knowledge_point WHERE id = ?", (kp["id"],)).fetchall()
    tr = translate.point_translations(conn, full).get(int(kp["id"]))
    if tr and tr["lang"] == language():
        title, body = tr["title"], tr["body"]
    return _line(
        "tip",
        t("pet.say.tip", title=title, gist=gist(body)),
        [{"label": t("pet.say.more"), "href": f"#/courses/{kp['course_id']}"}],
    )


def _quiz(conn: sqlite3.Connection, now: datetime, rng: random.Random) -> dict[str, Any] | None:
    """A true/false or choice question: open mistakes first, then ones not seen yet."""
    due = conn.execute(
        "SELECT q.* FROM review_item ri JOIN question q ON q.id = ri.question_id WHERE ri.graduated = 0 "
        "AND q.retired = 0 AND q.kind IN ('true_false', 'choice') AND ri.due_at <= ?",
        (_iso(now),),
    ).fetchall()
    fresh = conn.execute(
        "SELECT q.* FROM question q WHERE q.retired = 0 AND q.kind IN ('true_false', 'choice') "
        "AND NOT EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id)"
    ).fetchall()
    pool = due or fresh
    if not pool:
        return None
    q = rng.choice(pool)
    quiz = translate.add_question_tr(conn, [quiz_view(q)], "question_id")[0]
    return _line("quiz", t("pet.say.quiz"), quiz=quiz)


def quiz_view(q: sqlite3.Row) -> dict[str, Any]:
    """What the pet shows of a true/false or choice question (in its bubble or its quiz window)."""
    options = json.loads(q["options_json"]) if q["kind"] == "choice" else ["true", "false"]
    return {"question_id": q["id"], "kind": q["kind"], "stem": q["stem"], "options": options[:4]}


def next_line(
    conn: sqlite3.Connection,
    talk: str,
    quiz: bool,
    focus: bool = False,
    now: datetime | None = None,
    rng: random.Random | None = None,
    said: Callable[[], dict[str, Any] | None] | None = None,
) -> dict[str, Any] | None:
    now = now or datetime.now(UTC)
    rng = rng or random.Random()
    every = TALK_EVERY.get(talk, 0)
    if not every or focus:
        return None
    if pet_state(conn, focus, now).bubble is not None:
        return None  # a state bubble is more important; the pet does not talk over it
    if is_quiet(conn, now):
        return None
    last = _marked(conn, "pet:line")
    if last is not None and now - last < timedelta(seconds=every * 0.8):
        return None
    line = _nudge(conn, now)
    # Every other time, what the pet prepared in its own words (pet_talk.py), if there is something.
    if line is None and said is not None and rng.random() < 0.6:
        own = said()
        if own is not None:
            actions = [{"label": t("pet.open"), "href": own["href"]}] if own["href"] else []
            line = {**_line("remark", own["text"], actions), "motion": own["motion"]}
    if line is None:
        makers = [_tip, _quiz] if quiz else [_tip]
        rng.shuffle(makers)
        for make in makers:
            line = make(conn, now, rng)
            if line is not None:
                break
    if line is not None:
        _mark(conn, "pet:line", now)
    return line
