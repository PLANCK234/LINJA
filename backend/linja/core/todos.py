"""TODOs (REQUIREMENTS §4.4): what only the student can do or decide.

Two levels: ``blocking`` (blocks submission) and ``info`` (reminder only).
Rule-based TODOs from sync are de-duplicated; TODOs from a run replace those of
the previous run of the same assignment (status ``superseded``), so a re-run
never leaves stale items behind and never deletes history.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from linja.core import activity
from linja.core.db import record_event, utcnow
from linja.i18n import DISK_LOCALE, relocalize, t


class Kind(StrEnum):
    SOLVER_UNFINISHED = "solver_unfinished"
    NEEDS_USER = "needs_user"
    HUMAN_ONLY = "human_only"
    AI_POLICY = "ai_policy"
    AI_STATEMENT = "ai_statement"  # the student's own AI-use statement is still to come (§4.5)
    EXTERNAL_PLATFORM = "external_platform"
    OFFLINE = "offline"
    BLOCKED = "blocked"
    ATTACHMENT_MISSING = "attachment_missing"
    CONNECTION = "connection"
    LIMIT = "limit"
    LOCAL_SUBMIT = "local_submit"
    SUBMIT_MANUALLY = "submit_manually"
    SUBMISSION_UNCONFIRMED = "submission_unconfirmed"
    FALLBACK = "fallback"
    RUNTIME = "runtime"  # a language for code questions is not installed (REQUIREMENTS §4.10)
    MATERIAL = "material"  # material for a course of one's own the student is asked to find (§4.15)


RUN_KINDS = frozenset(
    {Kind.SOLVER_UNFINISHED, Kind.NEEDS_USER, Kind.HUMAN_ONLY, Kind.AI_POLICY, Kind.AI_STATEMENT, Kind.BLOCKED}
)


@dataclass
class NewTodo:
    kind: Kind
    level: str  # "blocking" | "info"
    body: str
    excerpt: str | None = None
    source_ref: str | None = None


def add(
    conn: sqlite3.Connection,
    todo: NewTodo,
    assignment_id: int | None = None,
    run_id: int | None = None,
    dedupe: bool = False,
) -> int | None:
    """Insert a TODO. With ``dedupe``, an identical open TODO is not repeated."""
    if todo.level not in ("blocking", "info"):
        raise ValueError(f"bad level {todo.level}")
    # Stored in one language whatever the student reads now, so switching the language
    # neither repeats a to-do nor changes its identity; shown through ``shown()``.
    body = relocalize(todo.body, "todo.", DISK_LOCALE)
    if dedupe:
        row = conn.execute(
            "SELECT id FROM todo WHERE status = 'open' AND kind = ? AND body = ? "
            "AND assignment_id IS ? AND IFNULL(excerpt, '') = IFNULL(?, '')",
            (todo.kind, body, assignment_id, todo.excerpt),
        ).fetchone()
        if row:
            return None
    cur = conn.execute(
        "INSERT INTO todo (assignment_id, run_id, kind, level, body, excerpt, source_ref, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (assignment_id, run_id, todo.kind, todo.level, body, todo.excerpt, todo.source_ref, utcnow()),
    )
    todo_id = int(cur.lastrowid or 0)
    record_event(conn, "todo_added", "todo", todo_id, kind=todo.kind, level=todo.level, assignment_id=assignment_id)
    return todo_id


def supersede_run_todos(conn: sqlite3.Connection, assignment_id: int, keep_run_id: int) -> int:
    placeholders = ",".join("?" for _ in RUN_KINDS)
    cur = conn.execute(
        f"UPDATE todo SET status = 'superseded', resolved_at = ? WHERE assignment_id = ? AND status = 'open' "
        f"AND kind IN ({placeholders}) AND IFNULL(run_id, -1) != ?",
        (utcnow(), assignment_id, *RUN_KINDS, keep_run_id),
    )
    return cur.rowcount


def supersede_all_run_todos(conn: sqlite3.Connection, assignment_id: int) -> int:
    placeholders = ",".join("?" for _ in RUN_KINDS)
    cur = conn.execute(
        f"UPDATE todo SET status = 'superseded', resolved_at = ? WHERE assignment_id = ? AND status = 'open' "
        f"AND kind IN ({placeholders})",
        (utcnow(), assignment_id, *RUN_KINDS),
    )
    return cur.rowcount


def resolve(conn: sqlite3.Connection, todo_id: int) -> bool:
    cur = conn.execute(
        "UPDATE todo SET status = 'done', resolved_at = ? WHERE id = ? AND status = 'open'", (utcnow(), todo_id)
    )
    if cur.rowcount:
        record_event(conn, "todo_resolved", "todo", todo_id)
    return bool(cur.rowcount)


def open_todos(
    conn: sqlite3.Connection, assignment_id: int | None = None, active_only: bool = False
) -> list[sqlite3.Row]:
    """Open TODOs. ``active_only`` hides those of assignments LINJA no longer cares
    about (REQUIREMENTS §4.6.1); TODOs without an assignment always show."""
    sql = (
        "SELECT t.*, a.title AS assignment_title, a.due_at, c.code AS course_code FROM todo t "
        "LEFT JOIN assignment a ON a.id = t.assignment_id LEFT JOIN course c ON c.id = a.course_id "
        "WHERE t.status = 'open'"
    )
    params: tuple[object, ...] = ()
    if assignment_id is not None:
        sql += " AND t.assignment_id = ?"
        params = (assignment_id,)
    if active_only:
        sql += f" AND (t.assignment_id IS NULL OR {activity.active_sql('a')})"
        params = (*params, activity.now_iso())
    # Blocking first, then nearest due date (NULL due dates last), then oldest.
    sql += " ORDER BY t.level = 'info', a.due_at IS NULL, a.due_at, t.id"
    return list(conn.execute(sql, params))


def shown(row: sqlite3.Row) -> dict[str, Any]:
    """A to-do as the student reads it now."""
    return {**dict(row), "body": relocalize(row["body"], "todo.")}


def render_markdown(title: str, todos: list[sqlite3.Row]) -> str:
    lines = [f"# {t('todo.md.title', title=title)}", ""]
    if not todos:
        lines.append(t("todo.md.empty"))
        return "\n".join(lines) + "\n"
    for level in ("blocking", "info"):
        group = [row for row in todos if row["level"] == level]
        if not group:
            continue
        lines += [f"## {t(f'todo.level.{level}')}", ""]
        for row in group:
            lines.append(f"- [ ] {shown(row)['body']}")
            if row["excerpt"]:
                # Verbatim course text, quoted and attributed, with no commentary (DESIGN.md §5).
                for ex_line in str(row["excerpt"]).splitlines():
                    lines.append(f"  > {ex_line}")
                if row["source_ref"]:
                    lines.append(f"  > —— {row['source_ref']}")
        lines.append("")
    lines.append(t("todo.md.footer"))
    return "\n".join(lines) + "\n"


def write_todo_md(conn: sqlite3.Connection, assignment_id: int) -> Path | None:
    row = conn.execute("SELECT title, dir FROM assignment WHERE id = ?", (assignment_id,)).fetchone()
    if row is None:
        return None
    path = Path(row["dir"]) / "TODO.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(row["title"], open_todos(conn, assignment_id)), encoding="utf-8")
    return path
