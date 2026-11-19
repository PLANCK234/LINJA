"""Background executor (ARCHITECTURE §5): runs QUEUED assignments one at a time
inside the server process. The QUEUED state in the database is the queue, so a
restart loses nothing: queued work is picked up again, and runs that were in
progress are marked failed and announced (recover_interrupted).

The executor shares the cross-process run lock with the CLI, so `linja run` and
`linja serve` never run two assignments at once.
"""

from __future__ import annotations

import logging
import threading

from linja import services
from linja.core.db import record_event
from linja.core.states import State
from linja.learning import batches, weekly
from linja.roles import user_review
from linja.roles.orchestrator import RunLock, RunLockError, recover_interrupted

log = logging.getLogger(__name__)
LEARNING_OFFSET = 1_000_000
TRANSLATION_OFFSET = 2_000_000
WEEKLY_OFFSET = 3_000_000


class Executor:
    def __init__(self, ctx: services.Context, interval_s: float = 1.0) -> None:
        self.ctx = ctx
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._translation_failed: set[int] = set()

    def tick(self) -> int | None:
        """Run at most one unit of work, in priority order: a queued assignment (returns
        its id), a Teacher review request (minus its id), a learning batch for the Coach
        (minus 1_000_000 minus its id), a weekly study pack (minus 3_000_000 minus its id),
        a translation (minus 2_000_000 minus the assignment id). None when idle or locked."""
        conn = self.ctx.connect()
        try:
            try:
                lock = RunLock(self.ctx.data_dir).__enter__()
            except RunLockError:
                return None  # another process (e.g. `linja run`) is working
            try:
                recover_interrupted(conn)
                batches.recover_interrupted(conn)
                weekly.recover_interrupted(conn)
                row = conn.execute(
                    "SELECT a.id FROM assignment a WHERE a.state = ? AND NOT EXISTS "
                    "(SELECT 1 FROM run r WHERE r.assignment_id = a.id AND r.status = 'running') "
                    "ORDER BY a.updated_at, a.id LIMIT 1",
                    (State.QUEUED,),
                ).fetchone()
                if row is None:
                    # No queued run: handle one Teacher review request instead (ARCHITECTURE §10).
                    cfg = self.ctx.load_config()
                    done = user_review.process_one(conn, self.ctx.backend(cfg, "teacher"), self.ctx.packs_dir(cfg))
                    if done:
                        return -done
                    batch = batches.next_pending(conn)
                    if batch is None:
                        pack = weekly.next_pending(conn)
                        if pack is not None:
                            services.run_weekly_pack(self.ctx, conn, int(pack["id"]))
                            return -WEEKLY_OFFSET - int(pack["id"])
                        # Lowest priority: Chinese versions of assignment briefs, ahead of time.
                        if cfg.translate_ahead:
                            done = services.translate_next(self.ctx, conn, self._translation_failed)
                            return -TRANSLATION_OFFSET - done if done else None
                        return None
                    services.run_learning_batch(self.ctx, conn, int(batch["id"]))
                    return -LEARNING_OFFSET - int(batch["id"])
                aid = int(row["id"])
                outcome = services.make_orchestrator(self.ctx, conn).execute(aid)
                log.info("assignment %s finished as %s", aid, outcome.state)
                return aid
            finally:
                lock.__exit__(None, None, None)
        except Exception as err:
            log.exception("executor tick failed")
            try:
                record_event(conn, "executor_error", error=f"{type(err).__name__}: {err}"[:300])
            except Exception:
                log.debug("could not record executor_error", exc_info=True)
            return None
        finally:
            conn.close()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self.tick() is None:
                self._stop.wait(self.interval_s)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="linja-executor", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
