"""Courses of one's own (REQUIREMENTS §4.15, ARCHITECTURE §6 自学课程, owner 2026-11-26).

A course without Canvas: the student names it (or tells the Coach what to learn), puts material
into ``<root>/自学/<course>/资料/`` and LINJA finds it there. The Searcher's finds go to ``收集/``.
Files are registered where they are, never copied, moved or changed (AGENTS rule 10); their text
is cached in the course's own working folder like Canvas files.
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import os
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from linja.core.db import record_event, utcnow
from linja.i18n import disk
from linja.library.sync import _write_text_cache
from linja.workspace import paths, scans
from linja.workspace.extract import extract_text

log = logging.getLogger(__name__)

SOURCE = "self"
# What a course of one's own can learn from; anything else is listed but not read.
READABLE = {
    ".pdf",
    ".docx",
    ".txt",
    ".md",
    ".tex",
    ".html",
    ".htm",
    ".py",
    ".ipynb",
    ".c",
    ".cpp",
    ".h",
    ".java",
    ".js",
    # Photos and screenshots of notes: Main reads the picture (selfcourse/scanread.py).
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
}
IGNORED = {".ds_store", "thumbs.db", "desktop.ini"}
MAX_FILES = 2000


class SelfCourseError(ValueError):
    pass


def user_folder(workspace: Path, name: str) -> Path:
    return workspace / disk("self.root") / paths.safe_filename(name.strip() or "course")


def folders(course: sqlite3.Row) -> dict[str, Path]:
    """The student's folders of a course of one's own: material (theirs), collected, the view."""
    root = Path(course["folder"])
    return {
        "root": root,
        "materials": root / disk("self.materials"),
        "collected": root / disk("self.collected"),
        "view": root / disk("self.view"),
    }


def create(conn: sqlite3.Connection, workspace: Path, name: str, goal: str = "") -> int:
    name = " ".join(name.split())[:80]
    if not name:
        raise SelfCourseError("the course needs a name")
    external = secrets.token_hex(4)
    # A folder the student made beforehand, with material in it, is taken as it is; one that
    # belongs to another course is not shared.
    folder, n = user_folder(workspace, name), 2
    while conn.execute("SELECT 1 FROM course WHERE folder = ?", (str(folder),)).fetchone():
        folder, n = user_folder(workspace, f"{name} ({n})"), n + 1
    cdir = workspace / "self" / f"{paths.slug(name)}-{external}"
    cur = conn.execute(
        "INSERT INTO course (source, external_id, name, code, term, dir, goal, folder, learn) "
        "VALUES (?, ?, ?, ?, '', ?, ?, ?, 1)",
        (SOURCE, external, name, name, str(cdir), goal.strip()[:500], str(folder)),
    )
    course_id = int(cur.lastrowid or 0)
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    for p in (cdir, *folders(course).values()):
        p.mkdir(parents=True, exist_ok=True)
    record_event(conn, "course_created", "course", course_id, source=SOURCE)
    return course_id


def is_self(course: sqlite3.Row) -> bool:
    return str(course["source"]) == SOURCE


def rename(conn: sqlite3.Connection, course_id: int, name: str, goal: str | None = None) -> None:
    name = " ".join(name.split())[:80]
    if not name:
        raise SelfCourseError("the course needs a name")
    conn.execute("UPDATE course SET name = ?, code = ? WHERE id = ? AND source = ?", (name, name, course_id, SOURCE))
    if goal is not None:
        conn.execute("UPDATE course SET goal = ? WHERE id = ?", (goal.strip()[:500], course_id))


# ---------------------------------------------------------------------- finding files


@dataclass
class ScanReport:
    added: list[int] = field(default_factory=list)
    changed: list[int] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)

    @property
    def touched(self) -> list[int]:
        return self.added + self.changed


def _walk(base: Path) -> list[Path]:
    out: list[Path] = []
    if not base.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(base):
        # Hidden folders and LINJA's own are not material.
        dirnames[:] = sorted(d for d in dirnames if not d.startswith((".", "_")))
        for name in sorted(filenames):
            if name.startswith((".", "~$")) or name.lower() in IGNORED:
                continue
            out.append(Path(dirpath) / name)
            if len(out) >= MAX_FILES:
                return out
    return out


def _hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def scan(conn: sqlite3.Connection, course_id: int) -> ScanReport:
    """Register what is in the material and collected folders: new files, changed ones (a new
    version), and files that are gone (kept in the library, marked)."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None or not is_self(course):
        raise SelfCourseError(f"course {course_id} is not a course of one's own")
    report = ScanReport()
    f = folders(course)
    cdir = Path(course["dir"])
    seen: set[str] = set()
    for base, tag in ((f["materials"], "m"), (f["collected"], "c")):
        for path in _walk(base):
            rel = path.relative_to(base).as_posix()
            key = f"self:{tag}:{rel}"
            seen.add(key)
            try:
                st = path.stat()
            except OSError:
                continue
            stamp = datetime.fromtimestamp(st.st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            row = conn.execute(
                "SELECT * FROM course_file WHERE course_id = ? AND kind = 'file' AND external_id = ?", (course_id, key)
            ).fetchone()
            if row is not None and row["size"] == st.st_size and row["remote_updated_at"] == stamp and row["path"]:
                continue
            digest = _hash(path)
            if row is not None and row["content_hash"] == digest:
                conn.execute(
                    "UPDATE course_file SET remote_updated_at = ?, path = ?, skipped_reason = NULL WHERE id = ?",
                    (stamp, str(path), row["id"]),
                )
                continue
            suffix = path.suffix.lower()
            readable = suffix in READABLE
            location = str(Path(rel).parent.as_posix()) if "/" in rel else ""
            if tag == "c":
                location = "/".join(x for x in (disk("self.collected"), location) if x)
            ctype = mimetypes.guess_type(path.name)[0] or ""
            now = utcnow()
            skipped = None if readable else "unsupported"
            if row is None:
                cur = conn.execute(
                    "INSERT INTO course_file (course_id, kind, external_id, title, category, classified_by, location, "
                    "path, size, content_type, remote_updated_at, content_hash, skipped_reason, text_chars, version, "
                    "created_at, updated_at) VALUES (?, 'file', ?, ?, 'slides', 'rule', ?, ?, ?, ?, ?, ?, ?, 0, 1, "
                    "?, ?)",
                    (
                        course_id,
                        key,
                        path.name,
                        location,
                        str(path),
                        st.st_size,
                        ctype,
                        stamp,
                        digest,
                        skipped,
                        now,
                        now,
                    ),
                )
                fid = int(cur.lastrowid or 0)
                report.added.append(fid)
            else:
                fid = int(row["id"])
                conn.execute(
                    "UPDATE course_file SET path = ?, size = ?, content_type = ?, remote_updated_at = ?, "
                    "content_hash = ?, "
                    "skipped_reason = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    (str(path), st.st_size, ctype, stamp, digest, skipped, now, fid),
                )
                report.changed.append(fid)
            text = ""
            if suffix == ".pdf" or suffix in scans.IMAGE_SUFFIXES:
                # Read once: the pages are cached for the lessons; pictures of pages wait for Main.
                from linja.selfcourse import lessons, scanread

                pages, problem = lessons.read_pages_checked(path) if suffix == ".pdf" else ([""], "")
                lessons.store_pages(cdir, fid, pages)
                text = chr(10).join(x for x in pages if x.strip())
                scanread.note(cdir, fid, digest, problem)
                if not text.strip():
                    report.unreadable.append(path.name)
            elif readable:
                text = extract_text(path).text
                if not text.strip():
                    report.unreadable.append(path.name)
            chars = _write_text_cache(cdir, fid, text)
            conn.execute("UPDATE course_file SET text_chars = ? WHERE id = ?", (chars, fid))
    for row in conn.execute(
        "SELECT id, external_id FROM course_file WHERE course_id = ? AND kind = 'file' AND external_id LIKE 'self:%' "
        "AND path IS NOT NULL",
        (course_id,),
    ).fetchall():
        if row["external_id"] not in seen:
            conn.execute(
                "UPDATE course_file SET path = NULL, skipped_reason = 'removed', updated_at = ? WHERE id = ?",
                (utcnow(), row["id"]),
            )
            report.removed.append(int(row["id"]))
    conn.execute("UPDATE course SET synced_at = ? WHERE id = ?", (utcnow(), course_id))
    if report.added or report.changed or report.removed:
        record_event(
            conn,
            "library_changed",
            "course",
            course_id,
            files=len(report.added) + len(report.changed),
            removed=len(report.removed),
        )
    return report


def _pdf_text(path: Path) -> str:
    """The whole PDF (a book has hundreds of pages; Canvas decks stop at 60), page by page."""
    from linja.selfcourse import lessons

    return chr(10).join(p for p in lessons.read_pages(path) if p.strip())


def self_courses(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM course WHERE source = ? AND hidden = 0 ORDER BY id", (SOURCE,)).fetchall()


def overview(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    """What the material panel shows: the folders, what was found, what is being collected,
    what the student was asked to find."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None or not is_self(course):
        raise SelfCourseError(f"course {course_id} is not a course of one's own")
    f = folders(course)
    files = [
        {
            "id": r["id"],
            "title": r["title"],
            "where": "collected" if str(r["external_id"]).startswith("self:c:") else "materials",
            "location": r["location"],
            "chars": r["text_chars"],
            "removed": r["skipped_reason"] == "removed",
            "unreadable": r["skipped_reason"] == "unsupported"
            or (r["text_chars"] == 0 and r["skipped_reason"] is None),
        }
        for r in conn.execute(
            "SELECT * FROM course_file WHERE course_id = ? AND external_id LIKE 'self:%' ORDER BY "
            "COALESCE(learn_order, 9999), title",
            (course_id,),
        )
    ]
    collected = [
        {"id": r["id"], "url": r["url"], "title": r["title"], "status": r["status"], "reason": r["reason"]}
        for r in conn.execute("SELECT * FROM collected WHERE course_id = ? ORDER BY id", (course_id,))
    ]
    asked = [
        {"id": r["id"], "body": r["body"], "done": r["status"] == "done"}
        for r in conn.execute(
            "SELECT * FROM todo WHERE kind = 'material' AND source_ref LIKE ? AND status != 'superseded' ORDER BY id",
            (f"plan:{course_id}:%",),
        )
    ]
    return {
        "id": course_id,
        "name": course["name"],
        "goal": course["goal"],
        "folders": {k: str(v) for k, v in f.items()},
        "files": files,
        "collected": collected,
        "asked": asked,
        "scanned_at": course["synced_at"],
    }
