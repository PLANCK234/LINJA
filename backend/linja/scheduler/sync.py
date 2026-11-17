"""Sync from canvas_api into the database and workspace (ARCHITECTURE §6, §10, §11).

Change detection hashes description, dates, submission types and the attachment
list. A change archives the old ``source/`` and notifies; it never re-runs.
Course materials (syllabus, front page, modules, file list, and files whose names
look like course rules) are fetched so Main can find rubrics and AI rules that are
not in the assignment itself (REQUIREMENTS §3.1).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from linja.core import activity, todos
from linja.core.db import record_event, utcnow
from linja.core.states import State, transition
from linja.i18n import t
from linja.settings.config import TriggerMode
from linja.sources import html_text
from linja.sources.canvas_api import CanvasClient, CanvasError, ErrorKind
from linja.workspace import paths

SOURCE = "canvas"

# Plain "AI" is deliberately absent: it matches course codes such as "AIXX1234".
# Name matching is only a cheap pre-filter; Main decides what is relevant (spike 5b).
MATERIAL_NAME_RE = re.compile(
    r"rubric|grading|marking|assessment|syllabus|outline|policy|policies|course[ _-]?info|handbook|"
    r"评分|大纲|课程(介绍|说明|信息)|考核",
    re.IGNORECASE,
)
MAX_MATERIAL_DOWNLOADS = 5


class SyncAuthError(Exception):
    """Credentials rejected: the whole sync stops and a connection TODO is raised."""


@dataclass
class SyncReport:
    courses: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    attachments: int = 0
    materials: int = 0
    problems: list[str] = field(default_factory=list)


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
        f"- {t('assignment.md.course')}: {course_code}",
        f"- {t('assignment.md.due')}: {a.get('due_at') or t('assignment.md.none')}",
        f"- {t('assignment.md.lock')}: {a.get('lock_at') or t('assignment.md.none')}",
        f"- {t('assignment.md.types')}: {', '.join(a.get('submission_types') or []) or t('assignment.md.none')}",
        f"- {t('assignment.md.attempts')}: "
        + (t("assignment.md.unlimited") if attempts in (-1, None) else str(attempts)),
        f"- {t('assignment.md.url')}: {a.get('html_url') or ''}",
        "",
        f"## {t('assignment.md.description')}",
        "",
        text or t("assignment.md.empty"),
        "",
    ]
    return "\n".join(lines)


def _upsert_course(conn: sqlite3.Connection, c: dict[str, Any], root: Path) -> sqlite3.Row:
    ext_id = str(c["id"])
    term = (c.get("term") or {}).get("name") or ""
    code = c.get("course_code") or c.get("name") or ext_id
    cdir = paths.course_dir(root, term, code, ext_id)
    conn.execute(
        "INSERT INTO course (source, external_id, name, code, term, dir) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (source, external_id) DO UPDATE SET name = excluded.name, code = excluded.code, "
        "term = excluded.term",
        (SOURCE, ext_id, c.get("name") or code, code, term, str(cdir)),
    )
    row = conn.execute("SELECT * FROM course WHERE source = ? AND external_id = ?", (SOURCE, ext_id)).fetchone()
    assert row is not None
    return row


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

    # Candidate materials: by name in the file list, module File items, and file
    # links inside the syllabus / front page.
    candidates: dict[str, str] = {}  # file id -> ref (id or api endpoint)
    for f in files:
        if MATERIAL_NAME_RE.search(str(f.get("display_name") or "")):
            candidates[str(f["id"])] = str(f["id"])
    for m in modules:
        for it in m.get("items") or []:
            hay = f"{it.get('title', '')} {m.get('name', '')}"
            if it.get("type") == "File" and it.get("content_id") and MATERIAL_NAME_RE.search(hay):
                candidates.setdefault(str(it["content_id"]), str(it["content_id"]))
    for lk in syllabus.links + front_text.links:
        if lk.kind == "canvas_file" and lk.file_id and MATERIAL_NAME_RE.search(lk.label or ""):
            ref = lk.api_endpoint if lk.api_endpoint and client.is_own_origin(lk.api_endpoint) else lk.file_id
            candidates.setdefault(lk.file_id, ref)

    basis = json.dumps(
        [syllabus_html, front_html, [(f.get("id"), f.get("updated_at")) for f in files], len(modules)], default=str
    )
    new_hash = hashlib.sha256(basis.encode()).hexdigest()

    mdir = cdir / "materials"
    mdir.mkdir(parents=True, exist_ok=True)
    index_path, failed_path = mdir / "index.json", mdir / "failed.json"
    index: dict[str, str] = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    failed: dict[str, Any] = json.loads(failed_path.read_text(encoding="utf-8")) if failed_path.exists() else {}
    # A file that could not be fetched (e.g. locked) is not retried on every sync,
    # only after the course materials change.
    if failed.get("context_hash") != new_hash:
        failed = {"context_hash": new_hash, "ids": []}
    downloaded = 0
    for file_id, ref in candidates.items():
        if file_id in index or file_id in failed["ids"] or downloaded >= MAX_MATERIAL_DOWNLOADS:
            continue
        obj = _optional(report, f"material {file_id}", lambda ref=ref: client.get_file(ref))
        path = (
            _optional(report, f"material {file_id}", lambda obj=obj: client.download(obj, mdir))
            if obj is not None
            else None
        )
        if path is None:
            failed["ids"].append(file_id)
            continue
        index[file_id] = path.name
        downloaded += 1
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    failed_path.write_text(json.dumps(failed, ensure_ascii=False, indent=2), encoding="utf-8")
    report.materials += downloaded
    if new_hash != course["context_hash"]:
        conn.execute(
            "UPDATE course SET context_hash = ?, synced_at = ? WHERE id = ?", (new_hash, utcnow(), course["id"])
        )
        record_event(conn, "course_context_changed", "course", course["id"], materials=len(index))


def _rule_todos(conn: sqlite3.Connection, assignment_id: int, types: list[str], content: html_text.HtmlContent) -> None:
    check = html_text.check_external_platform(types, content.text, content.links)
    if check.hit:
        ext_links = [lk.url for lk in content.links if lk.kind == "external"]
        todos.add(
            conn,
            todos.NewTodo(
                todos.Kind.EXTERNAL_PLATFORM,
                "blocking",
                t("todo.external_platform", links=", ".join(ext_links) or t("assignment.md.none")),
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
    if row is not None and row["content_hash"] == h:
        report.unchanged += 1
        return

    adir = Path(row["dir"]) if row else paths.assignment_dir(Path(course["dir"]), a.get("name") or ext_id, ext_id)
    if row is not None:
        paths.archive_source(adir)
    # REQUIREMENTS §4.6.1: past-deadline or offline-only assignments get no attachments
    # and no rule TODOs; their files still reach the course library (§4.9).
    active = activity.is_active(a.get("due_at"), a.get("lock_at"), types)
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


def sync_all(
    conn: sqlite3.Connection,
    client: CanvasClient,
    workspace: Path,
    trigger: TriggerMode,
    course_filter: set[str] | None = None,
) -> SyncReport:
    report = SyncReport()
    try:
        courses = client.list_courses()
        for c in courses:
            if course_filter and str(c["id"]) not in course_filter:
                continue
            course = _upsert_course(conn, c, workspace)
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
    except CanvasError as err:
        if err.kind is ErrorKind.AUTH:
            todos.add(conn, todos.NewTodo(todos.Kind.CONNECTION, "blocking", t("todo.connection_expired")), dedupe=True)
            record_event(conn, "sync_auth_failed", detail=str(err))
            raise SyncAuthError(str(err)) from err
        raise
    # A successful sync proves the connection works again.
    conn.execute(
        "UPDATE todo SET status = 'done', resolved_at = ? WHERE kind = ? AND status = 'open'",
        (utcnow(), todos.Kind.CONNECTION),
    )
    record_event(conn, "sync_completed", **{k: v for k, v in report.__dict__.items() if k != "problems"})
    return report
