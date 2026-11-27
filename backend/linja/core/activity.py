"""Which assignments LINJA still cares about (REQUIREMENTS §4.6.1).

Not worth handling: already handed in on Canvas (submitted, graded, waiting for review, or
excused), more than a week past due and not handed in, closed (the closing date has passed), no
online submission at all (types only `none` / `on_paper`), or hidden by the student. Up to a week
after the due date an assignment not handed in is still shown, as missing: most courses take late
work. Decided at query time from the current clock, so an assignment drops out the moment it
passes a limit, without waiting for a sync. Locally added assignments have no submission types
and no Canvas record, and count as active until their deadline.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

NO_ONLINE_SUBMISSION = frozenset({"none", "on_paper"})
HANDED_IN = frozenset({"submitted", "graded", "pending_review"})
LATE_WINDOW = timedelta(days=7)  # missing work is shown this long after the due date


def now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get(row: Mapping[str, Any] | Any, key: str) -> Any:
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def status(row: Mapping[str, Any] | Any, now: datetime | None = None) -> str:
    """One word for what the assignment is now: "open", "missing" (past due, not handed in, within
    a week), or why LINJA leaves it alone: "submitted", "graded", "excused", "old_missing",
    "closed", "offline", "hidden", "not_work" (Main read it as a notice, a grade, attendance:
    REQUIREMENTS §4.6.2; nothing reminds of it, though the student may still start it)."""
    raw_types = _get(row, "submission_types")
    types = json.loads(raw_types) if isinstance(raw_types, str) else (raw_types or [])
    if _get(row, "hidden"):
        return "hidden"
    if _get(row, "excused"):
        return "excused"
    state = _get(row, "submission_state")
    if state == "graded":
        return "graded"
    if state in HANDED_IN or _get(row, "submitted_at"):
        return "submitted"
    if _not_work(_get(row, "sort_json")):
        return "not_work"
    if types and set(types) <= NO_ONLINE_SUBMISSION:
        return "offline"
    now_s = now_iso(now)
    lock, due = _get(row, "lock_at"), _get(row, "due_at")
    if lock and lock <= now_s:
        return "closed"
    if due is None or due > now_s:
        return "open"
    if due > now_iso((now or datetime.now(UTC)) - LATE_WINDOW):
        return "missing"
    return "old_missing"


ACTIVE = frozenset({"open", "missing"})


def _not_work(raw: Any) -> bool:
    if not raw:
        return False
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return False
    return isinstance(data, dict) and data.get("work") is False


def is_active(
    due_at: str | None,
    lock_at: str | None,
    submission_types: list[str] | str | None,
    now: datetime | None = None,
    row: Mapping[str, Any] | Any = None,
) -> bool:
    """``row``: the assignment's stored Canvas record (submission, hidden), when there is one."""
    base: dict[str, Any] = {"due_at": due_at, "lock_at": lock_at, "submission_types": submission_types}
    if row is not None:
        for key in ("submission_state", "submitted_at", "excused", "hidden", "sort_json"):
            base[key] = _get(row, key)
    return status(base, now) in ACTIVE


def active_sql(alias: str = "a") -> str:
    """SQL condition matching is_active(); takes one parameter: the current UTC ISO time.
    ISO-8601 UTC strings with a Z suffix compare correctly as text; SQLite reads the Z itself."""
    a = alias
    # One parameter, used twice: the callers pass the time once, wherever it sits in their query.
    week_ago = f"strftime('%Y-%m-%dT%H:%M:%SZ', now_.t, '-{LATE_WINDOW.days} days')"
    return (
        f"((json_array_length({a}.submission_types) = 0 OR EXISTS ("
        f"SELECT 1 FROM json_each({a}.submission_types) WHERE json_each.value NOT IN ('none', 'on_paper'))) "
        f"AND {a}.hidden = 0 AND {a}.excused = 0 AND {a}.submitted_at IS NULL "
        f"AND COALESCE(json_extract({a}.sort_json, '$.work'), 1) != 0 "
        f"AND COALESCE({a}.submission_state, '') NOT IN ('submitted', 'graded', 'pending_review') "
        f"AND EXISTS (SELECT 1 FROM (SELECT ? AS t) AS now_ WHERE ({a}.lock_at IS NULL OR {a}.lock_at > now_.t) "
        f"AND ({a}.due_at IS NULL OR {a}.due_at > {week_ago})))"
    )
