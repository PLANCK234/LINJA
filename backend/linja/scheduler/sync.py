"""Sync from canvas_api into the database and workspace (ARCHITECTURE §6, §10, §11).

Change detection hashes description, dates, submission types and the attachment
list. A change archives the old ``source/`` and notifies; it never re-runs.
Raw course data (syllabus, front page, modules, file list) is kept under ``_course/``;
the course library (``library/``) downloads and sorts everything for the student,
Main, the Solver and the Coach (REQUIREMENTS §3.1, §4.9).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from linja import canvas_session
from linja.core import activity, todos
from linja.core.db import record_event, utcnow
from linja.core.states import State, transition
from linja.i18n import disk, t
from linja.library.sync import Classifier, sync_library
from linja.settings.config import TriggerMode
from linja.sources import html_text
from linja.sources.canvas_api import CanvasClient, CanvasError, ErrorKind
from linja.workspace import paths

SOURCE = "canvas"


class SyncAuthError(Exception):
    """Credentials rejected: the whole sync stops and a connection TODO is raised."""


@dataclass
class SyncReport:
    courses: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    attachments: int = 0
    materials: int = 0  # course library files downloaded or updated
    problems: list[str] = field(default_factory=list)
    library_changed: dict[int, list[int]] = field(default_factory=dict)  # course id -> course_file ids


@dataclass
class Progress:
    """Where a sync is, for the first-run page. Kept in memory: an event per file would fill
    the event log with things nobody reads later."""

    total: int = 0
    index: int = 0
    course: str = ""
    files: int = 0
    bytes: int = 0
    last_file: str = ""

    def file(self, title: str, size: int) -> None:
        self.files += 1
        self.bytes += size
        self.last_file = title


def submission_record(a: dict[str, Any]) -> dict[str, Any]:
    """The student's own submission as Canvas reports it (Submissions API: ``workflow_state`` is
    submitted, unsubmitted, graded or pending_review; ``submitted_at``; ``missing``; ``excused``)."""
    sub = a.get("submission") if isinstance(a.get("submission"), dict) else {}
    return {
        "submission_state": sub.get("workflow_state"),
        "submitted_at": sub.get("submitted_at"),
        "missing": int(bool(sub.get("missing"))),
        "excused": int(bool(sub.get("excused"))),
    }


def _store_submission(conn: sqlite3.Connection, aid: int, record: dict[str, Any], row: sqlite3.Row | None) -> None:
    if row is not None and all(row[k] == v for k, v in record.items()):
        return
    conn.execute(
        "UPDATE assignment SET submission_state = ?, submitted_at = ?, missing = ?, excused = ? WHERE id = ?",
        (record["submission_state"], record["submitted_at"], record["missing"], record["excused"], aid),
    )
    if row is not None and activity.status(record | {"submission_types": row["submission_types"]}) in (
        "submitted",
        "graded",
        "excused",
    ):
        record_event(conn, "assignment_changed", "assignment", aid, handed_in=True)


def content_hash(a: dict[str, Any], attachment_ids: list[str]) -> str:
    basis = {
        "name": a.get("name"),
        "description": a.get("description") or "",
        "due_at": a.get("due_at"),
        "lock_at": a.get("lock_at"),
        "unlock_at": a.get("unlock_at"),
        "submission_types": a.get("submission_types") or [],
        "attachments": sorted(attachment_ids),
    }
    return hashlib.sha256(json.dumps(basis, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def render_assignment_md(a: dict[str, Any], course_code: str, text: str) -> str:
    """Human-readable source file. Also the text Main and the Solver receive."""
    attempts = a.get("allowed_attempts")
    lines = [
        f"# {a.get('name', '')}",
        "",
        f"- {disk('assignment.md.course')}: {course_code}",
        f"- {disk('assignment.md.due')}: {a.get('due_at') or disk('assignment.md.none')}",
        f"- {disk('assignment.md.lock')}: {a.get('lock_at') or disk('assignment.md.none')}",
        f"- {disk('assignment.md.types')}: {', '.join(a.get('submission_types') or []) or disk('assignment.md.none')}",
        f"- {disk('assignment.md.attempts')}: "
        + (disk("assignment.md.unlimited") if attempts in (-1, None) else str(attempts)),
        f"- {disk('assignment.md.url')}: {a.get('html_url') or ''}",
        "",
        f"## {disk('assignment.md.description')}",
        "",
        text or disk("assignment.md.empty"),
        "",
    ]
    return "\n".join(lines)


def _upsert_course(conn: sqlite3.Connection, c: dict[str, Any], root: Path, current: bool = True) -> sqlite3.Row:
    ext_id = str(c["id"])
    term = (c.get("term") or {}).get("name") or ""
    code = c.get("course_code") or c.get("name") or ext_id
    cdir = paths.course_dir(root, term, code, ext_id)
    # Weeks of the semester count from here (REQUIREMENTS §4.10 每周学习包); Canvas
    # documents start_at on the course and, with include[]=term, on the term.
    start_at = _utc(c.get("start_at") or (c.get("term") or {}).get("start_at"))
    conn.execute(
        "INSERT INTO course (source, external_id, name, code, term, dir, start_at, current) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (source, external_id) DO UPDATE SET name = excluded.name, code = excluded.code, "
        "term = excluded.term, start_at = excluded.start_at, current = excluded.current",
        (SOURCE, ext_id, c.get("name") or code, code, term, str(cdir), start_at, int(current)),
    )
    row = conn.execute("SELECT * FROM course WHERE source = ? AND external_id = ?", (SOURCE, ext_id)).fetchone()
    assert row is not None
    return row


def _sync_past_courses(
    conn: sqlite3.Connection,
    client: CanvasClient,
    workspace: Path,
    active: set[str],
    lib: LibraryOptions,
    report: SyncReport,
) -> None:
    """History courses (ARCHITECTURE §13 课程列表): listed only; no assignments; their
    library syncs once the student adds one back to the current list. A failure here
    never fails the sync (except an expired login, which the caller reports)."""
    try:
        past = client.list_past_courses()
    except CanvasError as err:
        if err.kind is ErrorKind.AUTH:
            raise
        report.problems.append(f"history courses: {err}")
        return
    for c in past:
        if str(c["id"]) in active:
            continue
        course = _upsert_course(conn, c, workspace, current=False)
        if not course["pinned"] or not lib.enabled:
            continue
        # Listed only: what comes down is the student's choice (owner, 2026-11-22).
        lrep = sync_library(conn, client, course, c, [], lib.max_file_mb, lib.classify, auto_download=False)
        report.materials += lrep.downloaded + lrep.new_versions
        report.problems += [f"{course['code']}: {p}" for p in lrep.problems]
        if lrep.changed:
            report.library_changed[int(course["id"])] = lrep.changed


def _utc(value: Any) -> str | None:
    """Canvas times may carry an offset ("2012-06-01T00:00:00-06:00"); stored as UTC."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _optional(report: SyncReport, label: str, fn: Any) -> Any:
    """Course-material endpoints vary by school and permission (spike 5a): a failure
    is recorded and the sync goes on. Auth failures still abort the whole sync."""
    try:
        return fn()
    except CanvasError as err:
        if err.kind is ErrorKind.AUTH:
            raise
        report.problems.append(f"{label}: {err}")
        return None


def sync_course_context(
    conn: sqlite3.Connection, client: CanvasClient, course: sqlite3.Row, report: SyncReport
) -> None:
    ext = course["external_id"]
    cdir = Path(course["dir"]) / "_course"
    cdir.mkdir(parents=True, exist_ok=True)

    info = _optional(report, "syllabus", lambda: client.course_with_syllabus(ext)) or {}
    syllabus_html = info.get("syllabus_body") or ""
    front = _optional(report, "front_page", lambda: client.front_page(ext)) or {}
    front_html = front.get("body") or ""
    modules = _optional(report, "modules", lambda: client.modules(ext)) or []
    files = _optional(report, "files", lambda: client.files(ext)) or []

    syllabus = html_text.read_html(syllabus_html, client.origin)
    front_text = html_text.read_html(front_html, client.origin)
    (cdir / "syllabus.html").write_text(syllabus_html, encoding="utf-8")
    (cdir / "syllabus.md").write_text(syllabus.text, encoding="utf-8")
    (cdir / "front_page.html").write_text(front_html, encoding="utf-8")
    (cdir / "front_page.md").write_text(front_text.text, encoding="utf-8")
    (cdir / "modules.json").write_text(json.dumps(modules, ensure_ascii=False, indent=2), encoding="utf-8")
    (cdir / "files.json").write_text(json.dumps(files, ensure_ascii=False, indent=2), encoding="utf-8")

    basis = json.dumps(
        [syllabus_html, front_html, [(f.get("id"), f.get("updated_at")) for f in files], len(modules)], default=str
    )
    new_hash = hashlib.sha256(basis.encode()).hexdigest()
    if new_hash != course["context_hash"]:
        conn.execute(
            "UPDATE course SET context_hash = ?, synced_at = ? WHERE id = ?", (new_hash, utcnow(), course["id"])
        )
        record_event(conn, "course_context_changed", "course", course["id"])


def _rule_todos(conn: sqlite3.Connection, assignment_id: int, types: list[str], content: html_text.HtmlContent) -> None:
    check = html_text.check_external_platform(types, content.text, content.links)
    if check.hit:
        ext_links = [lk.url for lk in content.links if lk.kind == "external"]
        todos.add(
            conn,
            todos.NewTodo(
                todos.Kind.EXTERNAL_PLATFORM,
                "blocking",
                t("todo.external_platform", links=", ".join(ext_links) or disk("assignment.md.none")),
            ),
            assignment_id,
            dedupe=True,
        )
    if check.offline:
        todos.add(
            conn,
            todos.NewTodo(todos.Kind.OFFLINE, "info", t("todo.offline", types=", ".join(types))),
            assignment_id,
            dedupe=True,
        )


def _write_source(
    client: CanvasClient,
    adir: Path,
    a: dict[str, Any],
    course_code: str,
    content: html_text.HtmlContent,
    download: bool = True,
) -> tuple[int, list[str]]:
    paths.ensure_assignment_layout(adir)
    src = adir / "source"
    (src / "assignment.md").write_text(render_assignment_md(a, course_code, content.text), encoding="utf-8")
    (src / "description.html").write_text(a.get("description") or "", encoding="utf-8")
    (src / "canvas.json").write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    got, failed = 0, []
    for lk in content.attachments if download else []:
        ref = lk.api_endpoint if lk.api_endpoint and client.is_own_origin(lk.api_endpoint) else lk.file_id
        if not ref:
            continue
        try:
            client.download(client.get_file(ref), src / "attachments")
            got += 1
        except CanvasError as err:
            if err.kind is ErrorKind.AUTH:
                raise
            failed.append(lk.label or lk.url)
    paths.make_read_only(src)
    return got, failed


def sync_assignment(
    conn: sqlite3.Connection,
    client: CanvasClient,
    course: sqlite3.Row,
    a: dict[str, Any],
    trigger: TriggerMode,
    report: SyncReport,
) -> None:
    ext_id = str(a["id"])
    content = html_text.read_html(a.get("description") or "", client.origin)
    att_ids = [lk.file_id or lk.url for lk in content.attachments]
    h = content_hash(a, att_ids)
    types = list(a.get("submission_types") or [])
    row = conn.execute("SELECT * FROM assignment WHERE source = ? AND external_id = ?", (SOURCE, ext_id)).fetchone()
    record = submission_record(a)
    if row is not None:
        # The student's submission changes without the assignment changing: kept on every sync.
        _store_submission(conn, int(row["id"]), record, row)
    if row is not None and row["content_hash"] == h:
        report.unchanged += 1
        return

    adir = Path(row["dir"]) if row else paths.assignment_dir(Path(course["dir"]), a.get("name") or ext_id, ext_id)
    if row is not None:
        paths.archive_source(adir)
    # REQUIREMENTS §4.6.1: past-deadline or offline-only assignments get no attachments
    # and no rule TODOs; their files still reach the course library (§4.9).
    active = activity.is_active(a.get("due_at"), a.get("lock_at"), types, row=record)
    got, failed = _write_source(client, adir, a, course["code"], content, download=active)
    report.attachments += got
    now = utcnow()
    fields = (
        a.get("name") or ext_id,
        a.get("description") or "",
        json.dumps(a.get("rubric")) if a.get("rubric") else None,
        a.get("due_at"),
        a.get("lock_at"),
        a.get("unlock_at"),
        json.dumps(types),
        a.get("allowed_attempts"),
        a.get("html_url"),
        h,
    )
    if row is None:
        cur = conn.execute(
            "INSERT INTO assignment (course_id, source, external_id, title, description_html, rubric_json, due_at, "
            "lock_at, unlock_at, submission_types, allowed_attempts, html_url, content_hash, state, dir, "
            "discovered_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (course["id"], SOURCE, ext_id, *fields, State.DISCOVERED, str(adir), now, now),
        )
        aid = int(cur.lastrowid or 0)
        _store_submission(conn, aid, record, None)
        record_event(conn, "assignment_discovered", "assignment", aid, course_id=course["id"])
        transition(conn, aid, State.AWAITING_GO if trigger == "ask" else State.IDLE, reason=f"trigger={trigger}")
        report.new += 1
    else:
        aid = int(row["id"])
        conn.execute(
            "UPDATE assignment SET title = ?, description_html = ?, rubric_json = ?, due_at = ?, lock_at = ?, "
            "unlock_at = ?, submission_types = ?, allowed_attempts = ?, html_url = ?, content_hash = ?, "
            "updated_at = ? WHERE id = ?",
            (*fields, now, aid),
        )
        record_event(conn, "assignment_changed", "assignment", aid)  # notify only; never auto re-run
        report.changed += 1

    if active:
        _rule_todos(conn, aid, types, content)
    for name in failed:
        todos.add(
            conn,
            todos.NewTodo(todos.Kind.ATTACHMENT_MISSING, "blocking", t("todo.attachment_missing", name=name)),
            aid,
            dedupe=True,
        )
    todos.write_todo_md(conn, aid)


@dataclass
class LibraryOptions:
    enabled: bool = True
    max_file_mb: int = 200
    classify: Classifier | None = None  # Main's batch classifier; None: rules only


def sync_all(
    conn: sqlite3.Connection,
    client: CanvasClient,
    workspace: Path,
    trigger: TriggerMode,
    course_filter: set[str] | None = None,
    library: LibraryOptions | None = None,
    progress: Progress | None = None,
) -> SyncReport:
    report = SyncReport()
    lib = library or LibraryOptions()
    progress = progress or Progress()
    try:
        courses = client.list_courses()
        wanted = [c for c in courses if not course_filter or str(c["id"]) in course_filter]
        progress.total = len(wanted)
        for n, c in enumerate(wanted, 1):
            course = _upsert_course(conn, c, workspace)
            progress.index, progress.course = n, course["code"]
            report.courses += 1
            sync_course_context(conn, client, course, report)
            course = conn.execute("SELECT * FROM course WHERE id = ?", (course["id"],)).fetchone()
            try:
                assignments = client.list_assignments(course["external_id"])
            except CanvasError as err:
                if err.kind is ErrorKind.AUTH:
                    raise
                report.problems.append(f"{course['code']}: {err}")
                continue
            for a in assignments:
                sync_assignment(conn, client, course, a, trigger, report)
            if lib.enabled:
                lrep = sync_library(
                    conn, client, course, c, assignments, lib.max_file_mb, lib.classify, on_file=progress.file
                )
                report.materials += lrep.downloaded + lrep.new_versions
                report.problems += [f"{course['code']}: {p}" for p in lrep.problems]
                if lrep.changed:
                    report.library_changed[int(course["id"])] = lrep.changed
        if not course_filter:
            _sync_past_courses(conn, client, workspace, {str(c["id"]) for c in courses}, lib, report)
    except CanvasError as err:
        if err.kind is ErrorKind.AUTH and canvas_session.really_lost(client):
            canvas_session.lost(conn, str(err))
            raise SyncAuthError(str(err)) from err
        raise
    # A successful sync proves the connection works.
    canvas_session.restored(conn)
    record_event(
        conn,
        "sync_completed",
        **{k: v for k, v in report.__dict__.items() if k not in ("problems", "library_changed")},
    )
    return report
