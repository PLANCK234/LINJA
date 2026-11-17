"""Which assignments LINJA still cares about (REQUIREMENTS §4.6.1).

Not worth handling: the deadline has passed (due date, or the closing date when there
is no due date), or there is no online submission at all (types only `none` /
`on_paper`). Decided at query time from the current clock, so an assignment drops out
the moment its deadline passes, without waiting for a sync. Locally added assignments
have no submission types and always count as active.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

NO_ONLINE_SUBMISSION = frozenset({"none", "on_paper"})


def now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_active(
    due_at: str | None, lock_at: str | None, submission_types: list[str] | str | None, now: datetime | None = None
) -> bool:
    types = json.loads(submission_types) if isinstance(submission_types, str) else (submission_types or [])
    if types and set(types) <= NO_ONLINE_SUBMISSION:
        return False
    deadline = due_at or lock_at
    return deadline is None or deadline > now_iso(now)


def active_sql(alias: str = "a") -> str:
    """SQL condition matching is_active(); takes one parameter: the current UTC ISO time.
    ISO-8601 UTC strings with a Z suffix compare correctly as text."""
    return (
        f"((json_array_length({alias}.submission_types) = 0 OR EXISTS ("
        f"SELECT 1 FROM json_each({alias}.submission_types) WHERE json_each.value NOT IN ('none', 'on_paper'))) "
        f"AND (COALESCE({alias}.due_at, {alias}.lock_at) IS NULL OR COALESCE({alias}.due_at, {alias}.lock_at) > ?))"
    )
