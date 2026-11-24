"""The prompt compiler at work on one course (ARCHITECTURE 9.1, owner 2026-11-23).

Soft decisions come from prompts with fixed-format answers; this module turns the answers
into hard facts in the database:
- ``ensure_subject``: the course's subject (similarity search, then Main picks).
- ``organize``: every file's role, lecture and place in the study order (Main), then the
  learning units are proposed again from those facts.
- ``write_lab_briefs``: the Coach describes labs that have only code and a README.
Each step has a rule-based fallback so that LINJA works without a model, never with a
guess presented as the model's.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path, PurePath
from typing import Any

from linja import prompts
from linja.backends import ChatBackend
from linja.core.db import record_event, utcnow
from linja.learning import translate, units
from linja.library.sync import text_of

log = logging.getLogger(__name__)

_CODE = {".py", ".ipynb", ".c", ".cpp", ".h", ".java", ".js", ".ts", ".m", ".r", ".jl", ".sh"}
_README = re.compile(r"readme|instruction|说明|handout", re.IGNORECASE)
_LAB = re.compile(r"\blab|tutorial|practical|workshop|实验", re.IGNORECASE)
LAB_BRIEFS_PER_RUN = 3


# ---------------------------------------------------------------- subject


SUBJECT_CANDIDATES = 8
SUBJECT_SURE = 0.1  # below this the search alone decides nothing


def course_text(conn: sqlite3.Connection, course: sqlite3.Row) -> str:
    """What is known about a course, for the subject search: code, name, syllabus, file names."""
    cdir = Path(course["dir"])
    parts = [str(course["code"]), str(course["name"])]
    for r in conn.execute(
        "SELECT id FROM course_file WHERE course_id = ? AND kind IN ('syllabus', 'front_page') "
        "ORDER BY id DESC LIMIT 2",
        (course["id"],),
    ):
        parts.append(text_of(cdir, int(r["id"]))[:3000])
    titles = [
        r[0] for r in conn.execute("SELECT title FROM course_file WHERE course_id = ? LIMIT 120", (course["id"],))
    ]
    parts.append(" ".join(titles))
    return "\n".join(p for p in parts if p)


def ensure_subject(
    conn: sqlite3.Connection, course_id: int, main: Callable[[], ChatBackend] | None, force: bool = False
) -> dict[str, Any]:
    """Decide the course's subject once (or again with ``force``); the student's own choice
    is never replaced. ``main``: builds Main's backend; None or a failure: similarity only."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        raise LookupError(f"course {course_id}")
    if course["subject_by"] == "user" or (course["subject"] and not force):
        return subject_view(course)
    text = course_text(conn, course)
    found = prompts.subject_candidates(text, SUBJECT_CANDIDATES)
    names = {s["id"]: s["en"] for s in prompts.subjects()}
    candidates = [(sid, names[sid]) for sid, _ in found]
    likely = {sid for sid, _ in found}
    others = [(sid, name) for sid, name in names.items() if sid not in likely]
    choice: dict[str, Any] | None = None
    if found and found[0][1] >= SUBJECT_SURE:
        choice = {"subject": found[0][0], "secondary": [], "reason": ""}
    by = "similarity"
    if main is not None:
        try:
            from linja.roles import main as main_role

            choice = main_role.pick_subject(main(), text[:6000], candidates, others)
            by = "main"
        except Exception as err:  # noqa: BLE001 - no model, a quota, a bad answer: the search's best stays
            log.warning("subject for course %s by similarity only: %s", course_id, err)
    if choice is None:
        return subject_view(course)  # the general rules apply; asked again before the next batch
    conn.execute(
        "UPDATE course SET subject = ?, subject_secondary = ?, subject_by = ? WHERE id = ?",
        (choice["subject"], json.dumps(choice["secondary"]), by, course_id),
    )
    record_event(conn, "course_subject", "course", course_id, subject=choice["subject"], by=by)
    return subject_view(conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone())


def set_subject(conn: sqlite3.Connection, course_id: int, subject: str, secondary: list[str]) -> dict[str, Any]:
    """The student's choice (ARCHITECTURE 9.1): kept from now on."""
    if prompts.subject(subject) is None:
        raise ValueError(f"unknown subject {subject!r}")
    extra = [s for s in secondary if prompts.subject(s) is not None and s != subject][:2]
    conn.execute(
        "UPDATE course SET subject = ?, subject_secondary = ?, subject_by = 'user' WHERE id = ?",
        (subject, json.dumps(extra), course_id),
    )
    return subject_view(conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone())


def subject_view(course: sqlite3.Row) -> dict[str, Any]:
    return {
        "subject": course["subject"],
        "secondary": json.loads(course["subject_secondary"] or "[]"),
        "by": course["subject_by"],
    }


# ---------------------------------------------------------------- organising the material

_ROLE_RANK = {"admin": 0, "course_notes": 1, "lecture": 2, "lab": 2, "reading": 2, "assignment": 3, "exam": 4,
              "other": 5}  # fmt: skip
_IN_LECTURE = {"lecture": 0, "lab": 2, "reading": 3}


def _ext(r: sqlite3.Row) -> str:
    return PurePath(r["path"] or r["title"]).suffix.lower()


def rule_order(rows: list[sqlite3.Row]) -> dict[int, dict[str, Any]]:
    """Without a model: roles and lectures from names, folders and categories."""
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        name = f"{r['title']} {r['location'] or ''}"
        if r["category"] == "syllabus" or r["kind"] in ("syllabus", "announcement", "front_page"):
            role = "admin"
        elif r["category"] == "slides":
            role = "course_notes" if units._NOTES.search(PurePath(r["title"]).stem) else "lecture"
        elif _LAB.search(name) or _ext(r) in _CODE:
            role = "lab"
        else:
            role = "other"
        n = units.lecture_number(r["title"]) or units.lecture_number(str(r["location"] or "").split("/")[0] or "x")
        out[int(r["id"])] = {"role": role, "lecture": n or 0}
    ranked = sorted(
        out.items(),
        key=lambda kv: (
            _ROLE_RANK[kv[1]["role"]] if not kv[1]["lecture"] or kv[1]["role"] not in _IN_LECTURE else 2,
            kv[1]["lecture"],
            _IN_LECTURE.get(kv[1]["role"], 9),
            next(r["title"].lower() for r in rows if int(r["id"]) == kv[0]),
        ),
    )
    for i, (fid, _) in enumerate(ranked, start=1):
        out[fid]["order"] = i
    return out


def _pages(r: sqlite3.Row) -> str:
    if _ext(r) != ".pdf" or not r["path"]:
        return "-"
    pages, _ = units._pdf_shape(r["path"])
    return str(pages) if pages else "-"


def organize(conn: sqlite3.Connection, course_id: int, main: Callable[[], ChatBackend] | None) -> str:
    """Give every file its role, lecture and study order, then propose the units again
    (the student's edited units stay). Returns who decided: "main" or "rules"."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        raise LookupError(f"course {course_id}")
    rows = conn.execute("SELECT * FROM course_file WHERE course_id = ? ORDER BY title", (course_id,)).fetchall()
    if not rows:
        return "rules"
    decided = rule_order(rows)
    by = "rules"
    if main is not None:
        cdir = Path(course["dir"])
        items = [
            {
                "key": str(r["id"]),
                "name": r["title"],
                "location": r["location"] or "",
                "type": f"{r['kind']} {_ext(r) or ''}".strip(),
                "pages": _pages(r),
                "text": text_of(cdir, int(r["id"]))[:300],
            }
            for r in rows[:400]
        ]
        try:
            from linja.roles import main as main_role

            answer = main_role.organize_materials(main(), items)
            for key, v in answer.items():
                decided[int(key)] = v
            by = "main"
        except Exception as err:  # noqa: BLE001 - the rules' order stands; logged, not hidden
            log.warning("material order for course %s by rules only: %s", course_id, err)
    for fid, v in decided.items():
        conn.execute(
            "UPDATE course_file SET material_role = ?, lecture_no = ?, learn_order = ? WHERE id = ?",
            (v["role"], v["lecture"] or None, v.get("order"), fid),
        )
    units.apply_proposal(conn, course_id)
    record_event(conn, "course_organized", "course", course_id, by=by, files=len(decided))
    return by


def needs_organizing(conn: sqlite3.Connection, course_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM course_file WHERE course_id = ? AND learn_order IS NULL LIMIT 1", (course_id,)
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------- lab descriptions


def lab_folders(conn: sqlite3.Connection, course_id: int) -> dict[str, list[sqlite3.Row]]:
    """Folders of lab material: what Main (or the rules) called a lab, by top folder."""
    out: dict[str, list[sqlite3.Row]] = {}
    for r in conn.execute(
        "SELECT * FROM course_file WHERE course_id = ? AND material_role = 'lab' ORDER BY title", (course_id,)
    ):
        folder = str(r["location"] or "").split("/")[0].strip() or PurePath(r["title"]).stem
        out.setdefault(folder, []).append(r)
    return out


def write_lab_briefs(
    conn: sqlite3.Connection,
    course_id: int,
    coach: ChatBackend,
    language: str,
    only: str | None = None,
    limit: int = LAB_BRIEFS_PER_RUN,
) -> int:
    """The Coach describes labs that have no description yet (or ``only`` that folder,
    again). Returns how many were written."""
    from linja.roles import coach as coach_role

    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    cdir = Path(course["dir"])
    done = {r[0] for r in conn.execute("SELECT folder FROM lab_brief WHERE course_id = ?", (course_id,))}
    written = 0
    for folder, files in lab_folders(conn, course_id).items():
        if (only is not None and folder != only) or (only is None and folder in done):
            continue
        if written >= limit:
            break
        readme = next((f for f in files if _README.search(f["title"])), None)
        sections = [("Lab folder", folder), ("Files", "\n".join(f["title"] for f in files[:80]))]
        if readme is not None:
            sections.append(("README", text_of(cdir, int(readme["id"]))[:6000]))
        for f in [f for f in files if _ext(f) in _CODE][:5]:
            sections.append((f"Code: {f['title']}", text_of(cdir, int(f["id"]))[:1500]))
        body, _usage = coach_role.lab_brief(coach, sections, language)
        conn.execute(
            "INSERT INTO lab_brief (course_id, folder, body, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(course_id, folder) DO UPDATE SET body = excluded.body, created_at = excluded.created_at",
            (course_id, folder, body, utcnow()),
        )
        written += 1
    return written


def lab_briefs(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    return [
        {
            "folder": r["folder"],
            "body": r["body"],
            "created_at": r["created_at"],
            "tr": translate.document_tr(conn, "lab_brief", int(r["id"]), r["body"]),
        }
        for r in conn.execute("SELECT * FROM lab_brief WHERE course_id = ? ORDER BY folder", (course_id,))
    ]
