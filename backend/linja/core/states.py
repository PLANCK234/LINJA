"""Assignment lifecycle (ARCHITECTURE §5). Transitions happen only through
``transition()``, which validates the edge and writes an Event."""

from __future__ import annotations

import sqlite3
from enum import StrEnum

from linja.core.db import record_event, utcnow


class State(StrEnum):
    DISCOVERED = "DISCOVERED"
    AWAITING_GO = "AWAITING_GO"
    IDLE = "IDLE"
    QUEUED = "QUEUED"
    ANALYZING = "ANALYZING"
    SOLVING = "SOLVING"
    REVIEWING = "REVIEWING"
    DISTILLING = "DISTILLING"
    READY = "READY"
    READY_PARTIAL = "READY_PARTIAL"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"


S = State
ALLOWED: dict[State, frozenset[State]] = {
    S.DISCOVERED: frozenset({S.AWAITING_GO, S.IDLE, S.QUEUED}),
    S.AWAITING_GO: frozenset({S.QUEUED, S.IDLE}),
    S.IDLE: frozenset({S.QUEUED}),
    # DISTILLING: resume; REVIEWING: re-read a report that could not be read (§5)
    # SOLVING: revise the latest version from the student's chat (§4.12)
    S.QUEUED: frozenset({S.ANALYZING, S.DISTILLING, S.REVIEWING, S.SOLVING, S.FAILED}),
    S.ANALYZING: frozenset({S.BLOCKED, S.SOLVING, S.FAILED}),
    S.SOLVING: frozenset({S.REVIEWING, S.BLOCKED, S.FAILED}),
    S.REVIEWING: frozenset({S.SOLVING, S.DISTILLING, S.BLOCKED, S.FAILED}),  # BLOCKED: Main stops (§7)
    S.DISTILLING: frozenset({S.READY, S.READY_PARTIAL, S.FAILED}),
    S.READY: frozenset({S.QUEUED}),
    S.READY_PARTIAL: frozenset({S.QUEUED}),
    S.BLOCKED: frozenset({S.QUEUED}),
    S.FAILED: frozenset({S.QUEUED}),
}

IN_PROGRESS = frozenset({S.QUEUED, S.ANALYZING, S.SOLVING, S.REVIEWING, S.DISTILLING})
STARTABLE = frozenset(s for s, targets in ALLOWED.items() if S.QUEUED in targets)


class TransitionError(Exception):
    pass


def transition(conn: sqlite3.Connection, assignment_id: int, to: State, reason: str = "") -> State:
    row = conn.execute("SELECT state FROM assignment WHERE id = ?", (assignment_id,)).fetchone()
    if row is None:
        raise TransitionError(f"assignment {assignment_id} not found")
    current = State(row["state"])
    if to not in ALLOWED[current]:
        raise TransitionError(f"illegal transition {current} -> {to} for assignment {assignment_id}")
    conn.execute("UPDATE assignment SET state = ?, updated_at = ? WHERE id = ?", (to, utcnow(), assignment_id))
    record_event(conn, "state_changed", "assignment", assignment_id, frm=current, to=to, reason=reason)
    return current
