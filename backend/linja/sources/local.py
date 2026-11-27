"""`local` source (ARCHITECTURE §6, connection level L4): the user hands over files
or text directly. No discovery, no download, no submission: L4 assignments are
always submitted by the user.

The user's files are copied into the workspace, never moved or modified
(AGENTS.md rule 10).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from linja.core import todos
from linja.core.db import record_event, utcnow
from linja.core.states import State, transition
from linja.i18n import disk, t
from linja.settings.config import TriggerMode
from linja.workspace import paths

SOURCE = "local"
DEFAULT_COURSE = "local"


class LocalSourceError(Exception):
    pass


def _course(conn: sqlite3.Connection, workspace: Path, code: str) -> sqlite3.Row:
    cdir = workspace / "local" / paths.slug(code)
    conn.execute(
        "INSERT INTO course (source, external_id, name, code, term, dir) VALUES (?, ?, ?, ?, '', ?) "
        "ON CONFLICT (source, external_id) DO NOTHING",
        (SOURCE, code, code, code, str(cdir)),
    )
    row = conn.execute("SELECT * FROM course WHERE source = ? AND external_id = ?", (SOURCE, code)).fetchone()
    assert row is not None
    return row


def add_assignment(
    conn: sqlite3.Connection,
    workspace: Path,
    title: str,
    text: str,
    files: list[Path],
    trigger: TriggerMode,
    course_code: str = DEFAULT_COURSE,
    due_at: str | None = None,
) -> int:
    title = title.strip()
    if not title:
        raise LocalSourceError("title is empty")
    if not text.strip() and not files:
        raise LocalSourceError("give the assignment text, at least one file, or both")
    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        raise LocalSourceError(f"not a file: {', '.join(missing)}")
    if due_at is not None:
        due_at = _normalize_due(due_at)

    digest = hashlib.sha256(text.encode())
    for f in files:
        digest.update(f.name.encode())
        digest.update(hashlib.sha256(f.read_bytes()).digest())
    content_hash = digest.hexdigest()
    # Local items have no external id; a timestamp keeps folder names unique and sortable.
    ext_id = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")

    course = _course(conn, workspace, course_code.strip() or DEFAULT_COURSE)
    adir = paths.assignment_dir(Path(course["dir"]), title, ext_id)
    paths.ensure_assignment_layout(adir)
    src = adir / "source"
    lines = [
        f"# {title}",
        "",
        f"- {disk('assignment.md.course')}: {course['code']}",
        f"- {disk('assignment.md.due')}: {due_at or disk('assignment.md.none')}",
        f"- {disk('assignment.md.types')}: {disk('assignment.md.local')}",
        "",
        f"## {disk('assignment.md.description')}",
        "",
        text.strip() or disk("assignment.md.empty"),
        "",
    ]
    (src / "assignment.md").write_text("\n".join(lines), encoding="utf-8")
    if files:
        (src / "attachments").mkdir(exist_ok=True)
        for f in files:
            shutil.copy2(f, paths.unique_path(src / "attachments" / paths.safe_filename(f.name)))

    now = utcnow()
    cur = conn.execute(
        "INSERT INTO assignment (course_id, source, external_id, title, description_html, due_at, submission_types, "
        "content_hash, state, dir, discovered_at, updated_at) VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?)",
        (
            course["id"],
            SOURCE,
            ext_id,
            title,
            due_at,
            json.dumps([]),
            content_hash,
            State.DISCOVERED,
            str(adir),
            now,
            now,
        ),
    )
    aid = int(cur.lastrowid or 0)
    record_event(conn, "assignment_added_locally", "assignment", aid, files=len(files))
    transition(conn, aid, State.AWAITING_GO if trigger == "ask" else State.IDLE, reason=f"local; trigger={trigger}")
    # L4 cannot submit for the user (REQUIREMENTS §5): say so up front.
    todos.add(conn, todos.NewTodo(todos.Kind.LOCAL_SUBMIT, "info", t("todo.local_submit")), aid)
    todos.write_todo_md(conn, aid)
    return aid


def _normalize_due(raw: str) -> str:
    """Accept ISO 8601 with or without zone; naive times are the user's local time.
    Stored as UTC (AGENTS.md code rules)."""
    try:
        dt = datetime.fromisoformat(raw.strip())
    except ValueError as err:
        raise LocalSourceError(f"due date must look like 2026-12-01T23:59 ({err})") from err
    if dt.tzinfo is None:
        dt = dt.astimezone()  # interpret as local time
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
