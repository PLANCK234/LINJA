"""Background executor (ARCHITECTURE §11 后台执行器): lanes that never wait for each other.

* Assignments: up to ``executor.parallel_runs`` threads (1-4), each taking the next
  QUEUED assignment.
* Learning: one thread for learning batches, then weekly packs, then translations.

The database is the queue, so a restart loses nothing. Locks are held by the operating
system (core/locks.py): one per assignment (shared with `linja run`), one for learning,
one per Solver folder. A run still marked 'running' whose lock is free was interrupted:
it is marked failed and announced (recover_interrupted).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time

from linja import services
from linja.core import activity
from linja.core.db import record_event
from linja.core.locks import LockBusy, assignment_lock, learning_lock, take_solver_slot
from linja.core.states import State
from linja.learning import batches, weekly
from linja.roles.orchestrator import recover_interrupted

log = logging.getLogger(__name__)
LEARNING_OFFSET = 1_000_000
TRANSLATION_OFFSET = 2_000_000
WEEKLY_OFFSET = 3_000_000
CONTENT_OFFSET = 4_000_000
CONTENT_IDLE_S = 60.0
CONTENT_RETRY_S = 1800.0
MAX_PARALLEL_RUNS = 4


def parallel_runs(value: int) -> int:
    return max(1, min(MAX_PARALLEL_RUNS, int(value)))


class Executor:
    def __init__(self, ctx: services.Context, interval_s: float = 1.0) -> None:
        self.ctx = ctx
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._translation_failed: set[int] = set()
        self._content_next = 0.0  # when to look for learning content to translate again

    # ------------------------------------------------------------ one step

    def tick(self) -> int | None:
        """One unit of work, assignments first (tests, and callers that want one step)."""
        done = self.tick_runs()
        return done if done is not None else self.tick_learning()

    def tick_runs(self) -> int | None:
        """The next queued assignment nobody is running (returns its id). None when idle or
        everything is taken."""
        conn = self.ctx.connect()
        try:
            recover_interrupted(conn, self.ctx.data_dir)
            queued = conn.execute(
                "SELECT id, due_at, lock_at, submission_types FROM assignment WHERE state = ? ORDER BY updated_at, id",
                (State.QUEUED,),
            ).fetchall()
            if queued and services.held_back(self.ctx, conn, "start"):
                return None  # they stay queued; the page says why
            for row in queued:
                if not activity.is_active(row["due_at"], row["lock_at"], row["submission_types"]):
                    continue  # REQUIREMENTS §4.6.1: the deadline passed while it waited
                done = self._run_one(conn, int(row["id"]))
                if done is not None:
                    return done
            return None
        except Exception as err:
            log.exception("executor: assignment lane failed")
            self._failed(conn, "runs", err)
            return None
        finally:
            conn.close()

    def _run_one(self, conn: sqlite3.Connection, aid: int) -> int | None:
        lock = assignment_lock(self.ctx.data_dir, aid)
        try:
            lock.acquire()
        except LockBusy:
            return None  # another thread or process has it
        try:
            recover_interrupted(conn, self.ctx.data_dir, held=aid)
            row = conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()
            if row is None or row["state"] != State.QUEUED:
                return None  # finished or recovered between the query and the lock
            name, slot = take_solver_slot(self.ctx.data_dir)
            try:
                outcome = services.make_orchestrator(self.ctx, conn, work_name=name).execute(aid)
            finally:
                slot.release()
            log.info("assignment %s finished as %s", aid, outcome.state)
            return aid
        finally:
            lock.release()

    def tick_learning(self) -> int | None:
        """A learning batch for the Coach (minus 1_000_000 minus its id), else a weekly
        study pack (minus 3_000_000 minus its id), else a translation (minus 2_000_000
        minus the assignment id). None when idle or another process is learning."""
        conn = self.ctx.connect()
        try:
            try:
                lock = learning_lock(self.ctx.data_dir).acquire()
            except LockBusy:
                return None
            try:
                batches.recover_interrupted(conn)
                weekly.recover_interrupted(conn)
                batch = batches.next_pending(conn)
                # What the student asked for waits only for a pause or the day's limit; what
                # LINJA does by itself also leaves the rest of the plan's window alone.
                what = "start" if batch is not None and batch["reason"] == "user" else "background"
                if batch is not None and not services.held_back(self.ctx, conn, what):
                    services.run_learning_batch(self.ctx, conn, int(batch["id"]))
                    return -LEARNING_OFFSET - int(batch["id"])
                pack = weekly.next_pending(conn)
                if pack is not None and not services.held_back(self.ctx, conn, "background"):
                    services.run_weekly_pack(self.ctx, conn, int(pack["id"]))
                    return -WEEKLY_OFFSET - int(pack["id"])
                # Lowest priority: translations ahead of time, assignment briefs first.
                if self.ctx.load_config().translate_ahead:
                    if services.held_back(self.ctx, conn, "background", "translator"):
                        return None
                    done = services.translate_next(self.ctx, conn, self._translation_failed)
                    if done:
                        return -TRANSLATION_OFFSET - done
                    return self._translate_content(conn)
                return None
            finally:
                lock.release()
        except Exception as err:
            log.exception("executor: learning lane failed")
            self._failed(conn, "learning", err)
            return None
        finally:
            conn.close()

    def _translate_content(self, conn: sqlite3.Connection) -> int | None:
        """Learning content, after the briefs. Looking through everything costs some time,
        so an idle lane looks once a minute, and half an hour after a failure (quota)."""
        if time.monotonic() < self._content_next:
            return None
        try:
            batch = services.translate_content(self.ctx, conn)
        except Exception:  # recorded as translation_failed; tried again later
            log.warning("content translation failed", exc_info=True)
            self._content_next = time.monotonic() + CONTENT_RETRY_S
            return None
        if batch is None:
            self._content_next = time.monotonic() + CONTENT_IDLE_S
            return None
        return -CONTENT_OFFSET - batch.items[0][0]

    @staticmethod
    def _failed(conn: sqlite3.Connection, lane: str, err: Exception) -> None:
        try:
            record_event(conn, "executor_error", lane=lane, error=f"{type(err).__name__}: {err}"[:300])
        except Exception:
            log.debug("could not record executor_error", exc_info=True)

    # ------------------------------------------------------------ threads

    def _run_lane(self, index: int) -> None:
        while not self._stop.is_set():
            # The setting applies without a restart: threads above it stay idle.
            wanted = parallel_runs(self.ctx.load_config().executor.parallel_runs)
            if index >= wanted or self.tick_runs() is None:
                self._stop.wait(self.interval_s)

    def _learning_lane(self) -> None:
        while not self._stop.is_set():
            if self.tick_learning() is None:
                self._stop.wait(self.interval_s)

    def start(self) -> None:
        if self._threads:
            return
        for i in range(MAX_PARALLEL_RUNS):
            lane = threading.Thread(target=self._run_lane, args=(i,), name=f"linja-runs-{i}", daemon=True)
            self._threads.append(lane)
        self._threads.append(threading.Thread(target=self._learning_lane, name="linja-learning", daemon=True))
        for th in self._threads:
            th.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for th in self._threads:
            th.join(timeout)
