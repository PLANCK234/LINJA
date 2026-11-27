"""Submission service (ARCHITECTURE §12): the ONLY place that may write to a course
(AGENTS.md rule 2). Every path through here either submits exactly once with
confirmation, or refuses and says why.

Flow: preconditions -> idempotency -> fresh target state -> submit (network
retries only) -> confirm -> archive. Nothing unconfirmed is ever reported as
success (rule 4).

No real target exists yet: the Canvas write path waits for a human to verify it
in a test course (ROADMAP M0 item 3). Until then `target` is None and every
request ends as UNSUPPORTED with a TODO asking the student to submit by hand.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol

from linja.core import todos
from linja.core.db import record_event, utcnow
from linja.i18n import t
from linja.workspace import paths

Trigger = Literal["manual", "on_done", "before_deadline"]
MAX_NETWORK_RETRIES = 2
SUBMITTABLE_STATES = ("READY", "READY_PARTIAL")


class NetworkError(Exception):
    """The request certainly did not reach the course system; safe to retry."""


class UncertainError(Exception):
    """The request may have gone through (e.g. timeout after sending). Never retried."""


@dataclass
class TargetState:
    locked: bool
    attempts_left: int | None  # None = unlimited
    submitted_hashes: set[str] = field(default_factory=set)


class SubmissionTarget(Protocol):
    name: str

    def state(self, assignment: sqlite3.Row) -> TargetState: ...

    def submit(self, assignment: sqlite3.Row, files: list[Path]) -> dict[str, Any]: ...

    def confirm(self, assignment: sqlite3.Row, receipt: dict[str, Any]) -> bool: ...


class Outcome(StrEnum):
    CONFIRMED = "CONFIRMED"
    UNCONFIRMED = "UNCONFIRMED"
    FAILED = "FAILED"
    UNSUPPORTED = "UNSUPPORTED"
    REFUSED = "REFUSED"  # a precondition failed; nothing was attempted


@dataclass
class SubmitResult:
    outcome: Outcome
    reason: str = ""
    submission_id: int | None = None


# ------------------------------------------------------------------ helpers


def candidate(conn: sqlite3.Connection, aid: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM artifact WHERE assignment_id = ? AND is_candidate = 1 ORDER BY id DESC LIMIT 1", (aid,)
    ).fetchone()


def set_candidate(conn: sqlite3.Connection, aid: int, artifact_id: int) -> None:
    """Exactly one candidate per assignment, chosen by the user (§12)."""
    row = conn.execute("SELECT id FROM artifact WHERE id = ? AND assignment_id = ?", (artifact_id, aid)).fetchone()
    if row is None:
        raise LookupError(f"artifact {artifact_id} does not belong to assignment {aid}")
    conn.execute("BEGIN")
    conn.execute("UPDATE artifact SET is_candidate = 0 WHERE assignment_id = ?", (aid,))
    conn.execute("UPDATE artifact SET is_candidate = 1 WHERE id = ?", (artifact_id,))
    conn.execute("COMMIT")
    record_event(conn, "candidate_set", "assignment", aid, artifact_id=artifact_id)


def content_key(aid: int, artifact: sqlite3.Row) -> str:
    """Idempotency key: assignment + the content of the files (§12)."""
    manifest = json.loads(artifact["manifest_json"])
    basis = json.dumps([aid, sorted((m["path"], m["sha256"]) for m in manifest)])
    return hashlib.sha256(basis.encode()).hexdigest()


def _refuse(conn: sqlite3.Connection, aid: int, trigger: Trigger, reason: str) -> SubmitResult:
    record_event(conn, "submission_refused", "assignment", aid, trigger=trigger, reason=reason)
    return SubmitResult(Outcome.REFUSED, reason)


def _set(conn: sqlite3.Connection, sid: int, status: str, **cols: Any) -> None:
    sets = ", ".join(f"{k} = ?" for k in cols)
    conn.execute(
        f"UPDATE submission SET status = ?, updated_at = ?{', ' + sets if sets else ''} WHERE id = ?",
        (status, utcnow(), *cols.values(), sid),
    )
    record_event(conn, "submission_status", "submission", sid, status=status)


# --------------------------------------------------------------------- main


def submit(conn: sqlite3.Connection, aid: int, trigger: Trigger, target: SubmissionTarget | None) -> SubmitResult:
    a = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid,)).fetchone()
    if a is None:
        raise LookupError(f"assignment {aid}")

    # 1. Preconditions -------------------------------------------------------
    if a["state"] not in SUBMITTABLE_STATES:
        return _refuse(conn, aid, trigger, f"state {a['state']}")
    art = candidate(conn, aid)
    if art is None:
        return _refuse(conn, aid, trigger, "no_candidate")
    if any(r["level"] == "blocking" for r in todos.open_todos(conn, aid)):
        return _refuse(conn, aid, trigger, "blocking_todos")  # REQUIREMENTS §4.8

    # 2. Idempotency --------------------------------------------------------------
    key = content_key(aid, art)
    dup = conn.execute(
        "SELECT id, status FROM submission WHERE idempotency_key = ? AND status IN "
        "('PENDING', 'SUBMITTING', 'CONFIRMED', 'UNCONFIRMED')",
        (key,),
    ).fetchone()
    if dup is not None:
        return _refuse(conn, aid, trigger, f"duplicate of submission {dup['id']} ({dup['status']})")

    now = utcnow()
    cur = conn.execute(
        "INSERT INTO submission (assignment_id, artifact_id, trigger, idempotency_key, status, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'PENDING', ?, ?)",
        (aid, art["id"], trigger, key, now, now),
    )
    sid = int(cur.lastrowid or 0)
    record_event(conn, "submission_status", "submission", sid, status="PENDING", trigger=trigger)

    if target is None:
        _set(conn, sid, "UNSUPPORTED", error="no submission target configured")
        todos.add(
            conn, todos.NewTodo(todos.Kind.SUBMIT_MANUALLY, "blocking", t("todo.submit_manually")), aid, dedupe=True
        )
        todos.write_todo_md(conn, aid)
        return SubmitResult(Outcome.UNSUPPORTED, "no target", sid)

    # 3. Fresh state from the course: locked, attempts, same content ---------------
    try:
        st = target.state(a)
    except Exception as err:  # noqa: BLE001 - cannot verify preconditions: do not submit
        _set(conn, sid, "FAILED", error=f"state check failed: {type(err).__name__}: {err}"[:300])
        return SubmitResult(Outcome.FAILED, "state check failed", sid)
    for cond, reason in (
        (st.locked, "locked"),
        (st.attempts_left == 0, "no_attempts_left"),
        (key in st.submitted_hashes, "already_submitted_upstream"),
    ):
        if cond:
            _set(conn, sid, "FAILED", error=reason)
            record_event(conn, "submission_refused", "assignment", aid, trigger=trigger, reason=reason)
            return SubmitResult(Outcome.REFUSED, reason, sid)

    # 4. Submit: retry only what certainly did not go through ----------------------
    files = sorted(p for p in Path(art["path"]).rglob("*") if p.is_file())
    _set(conn, sid, "SUBMITTING")
    receipt: dict[str, Any] = {}
    uncertain = False
    for attempt in range(MAX_NETWORK_RETRIES + 1):
        try:
            receipt = target.submit(a, files)
            break
        except NetworkError as err:
            record_event(conn, "submission_retry", "submission", sid, attempt=attempt, error=str(err)[:200])
            if attempt == MAX_NETWORK_RETRIES:
                _set(conn, sid, "FAILED", error=f"network: {err}"[:300])
                return SubmitResult(Outcome.FAILED, "network", sid)
        except UncertainError as err:
            uncertain = True  # maybe submitted: never retry, go straight to confirmation
            receipt = {"uncertain": str(err)[:200]}
            break

    # 5. Confirm -------------------------------------------------------------
    try:
        confirmed = target.confirm(a, receipt)
    except Exception as err:  # noqa: BLE001 - an unconfirmable submission is UNCONFIRMED, not FAILED
        confirmed = False
        receipt = {**receipt, "confirm_error": f"{type(err).__name__}: {err}"[:200]}

    # 6. Archive files and receipt in submit/ -----------------------------------
    adir = Path(a["dir"])
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dest = paths.unique_path(adir / "submit" / f"{stamp}-{sid}")
    shutil.copytree(art["path"], dest / "files")
    record = {"submission_id": sid, "trigger": trigger, "target": target.name, "uncertain": uncertain,
              "confirmed": confirmed, "receipt": receipt}  # fmt: skip
    (dest / "receipt.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    if confirmed:
        _set(conn, sid, "CONFIRMED", receipt_json=json.dumps(receipt, ensure_ascii=False))
        return SubmitResult(Outcome.CONFIRMED, "", sid)
    _set(conn, sid, "UNCONFIRMED", receipt_json=json.dumps(receipt, ensure_ascii=False))
    todos.add(conn, todos.NewTodo(todos.Kind.SUBMISSION_UNCONFIRMED, "blocking", t("todo.unconfirmed")), aid)
    record_event(conn, "urgent_notification", "assignment", aid, reason="submission_unconfirmed")
    todos.write_todo_md(conn, aid)
    return SubmitResult(Outcome.UNCONFIRMED, "not confirmed", sid)
