"""Learning units (REQUIREMENTS §4.10.0, owner 2026-11-23).

A course's material comes in many shapes: one PDF or PPT per lecture, several versions of
the same file, or lecture notes that cover half a term in one PDF. The course workspace is
organised by units. Main proposes them from the files; the student renames, merges, splits
by page, reorders, creates and deletes them, and a unit the student touched is never
changed by Main again.

Rules for the proposal (ARCHITECTURE 学习单元):
- Files whose names carry the same lecture or week number form one unit.
- Several versions of one file (v2, a date in brackets, the "-2" a download adds) count
  once: the newest; the older ones stay in the library but get no unit of their own.
- Lecture notes (long, with a table of contents, or named part / notes / 讲义 / book) are
  split by the first level of their outline, one unit per entry with its page range; an
  entry that names a lecture or week joins that lecture's unit.
- Anything else is a unit of its own, in name order after the numbered ones.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any

from linja.core.db import utcnow
from linja.i18n import disk, relocalize

NOTES_MIN_PAGES = 60
_LECTURE = re.compile(
    r"(?:\b(?:week|wk|lecture|lec|session|class|topic|module|unit)[\s_-]*0*(\d{1,2})\b)"
    r"|(?:\b[lw]0*(\d{1,2})\b)"
    r"|(?:第\s*(\d{1,2})\s*[讲周课章节])",
    re.IGNORECASE,
)
_LEADING = re.compile(r"^\s*0*(\d{1,2})(?=[\s._-])")
_NOTES = re.compile(r"\bpart\s*\d|\bnotes?\b|\bbook\b|\bhandouts?\b|讲义|全书|教材", re.IGNORECASE)
_VERSION = re.compile(r"(?:[\s_-]*v\d+(?:\.\d+)*)|(?:\s*\(\d{3,8}\))|(?:-\d$)", re.IGNORECASE)
_WEEK_WORD = re.compile(r"week|wk|^w\d|[\s_-]w\d|周", re.IGNORECASE)
_MIN_CHAPTER_PAGES = 4  # outline entries shorter than this are front matter, joined to the next
_NOISE = re.compile(
    r"\b(?:slides?|lecture|lec|week|wk|session|class|notes?|pdf|pptx?|v\d+|final|teaching|preparation|prepare)\b",
    re.IGNORECASE,
)
_PAGE = re.compile(r"(?:\bp(?:age)?\.?\s*|第\s*|\bslide\s*)(\d{1,4})", re.IGNORECASE)


@dataclass
class Part:
    file_id: int
    page_from: int | None = None
    page_to: int | None = None


@dataclass
class Proposed:
    title: str
    key: int | None  # the lecture or week number, if any
    week: bool = False
    parts: list[Part] = field(default_factory=list)


def lecture_number(title: str) -> int | None:
    stem = PurePath(title).stem
    m = _LECTURE.search(stem.replace("_", " "))
    if m:
        return int(next(g for g in m.groups() if g))
    m = _LEADING.match(stem)
    return int(m.group(1)) if m else None


def _is_week(title: str) -> bool:
    m = _LECTURE.search(PurePath(title).stem.replace("_", " "))
    return bool(m and _WEEK_WORD.search(m.group(0)))


def _chapters(outline: list[tuple[str, int]], pages: int) -> list[tuple[str, int, int]]:
    """Outline entries as chapters (title, first, last page). An outline with an entry for
    nearly every slide is not a list of chapters: then there are none. Short entries
    (cover, notation) are joined to the chapter after them."""
    if len(outline) < 2 or len(outline) * _MIN_CHAPTER_PAGES > pages:
        return []
    spans = [
        (title, start, (outline[i + 1][1] - 1) if i + 1 < len(outline) else pages)
        for i, (title, start) in enumerate(outline)
    ]
    out: list[tuple[str, int, int]] = []
    carry: int | None = None
    for title, start, end in spans:
        first = carry if carry is not None else start
        if end - start + 1 < _MIN_CHAPTER_PAGES and (title, start, end) != spans[-1]:
            carry = first
            continue
        out.append((title, first, max(first, end)))
        carry = None
    return out


def version_stem(title: str) -> str:
    """The name without version marks: "Part1-v0908.pdf" and "Part1-v0901.pdf" are one file."""
    stem = PurePath(title).stem.lower()
    while True:
        cut = _VERSION.sub("", stem).strip(" _-")
        if cut == stem:
            return stem
        stem = cut


def _clean(title: str, course_code: str) -> str:
    stem = PurePath(title).stem
    code = re.sub(r"\s*\(.*\)$", "", course_code or "")
    if code:
        stem = re.sub(re.escape(code), " ", stem, flags=re.IGNORECASE)
        for piece in re.findall(r"[A-Za-z]{2,}|\d{3,}", code):  # "AIAA-3072", "3072" alone
            stem = re.sub(rf"(?<![A-Za-z0-9]){re.escape(piece)}(?![A-Za-z0-9])", " ", stem, flags=re.IGNORECASE)
    stem = _VERSION.sub(" ", stem)
    stem = _LECTURE.sub(" ", stem.replace("_", " "))
    stem = _LEADING.sub(" ", stem)
    stem = _NOISE.sub(" ", stem)
    stem = re.sub(r"(?<![A-Za-z])(?:of|the|and)(?![A-Za-z])", " ", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[\s._-]+", " ", stem).strip(" -_.()")
    return stem if re.search(r"[A-Za-z一-鿿]{2,}", stem) else ""


def _pdf_shape(path: str | None) -> tuple[int | None, list[tuple[str, int]]]:
    """Page count and the first level of the outline (title, first page, 1-based)."""
    if not path or PurePath(path).suffix.lower() != ".pdf" or not Path(path).is_file():
        return None, []
    try:
        from pypdf import PdfReader

        # Course PDFs are often slightly malformed; pypdf copes and says so at length.
        logging.getLogger("pypdf").setLevel(logging.ERROR)
        reader = PdfReader(path)
        pages = len(reader.pages)
        top: list[tuple[str, int]] = []
        for item in reader.outline:
            if isinstance(item, list):
                continue  # children of the entry before: only the first level splits units
            try:
                top.append((str(item.title).strip(), reader.get_destination_page_number(item) + 1))
            except Exception:  # noqa: BLE001, S112 - a broken outline entry is skipped, not fatal
                continue
        top.sort(key=lambda e: e[1])
        return pages, top
    except Exception:  # noqa: BLE001 - untrusted files: an unreadable PDF just is not split
        return None, []


def _newest(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """One row per version stem: the newest by Canvas time, then by name (v2 after v1)."""
    best: dict[str, sqlite3.Row] = {}
    for r in rows:
        stem = version_stem(r["title"])
        cur = best.get(stem)
        if cur is None or (r["remote_updated_at"] or "", r["title"]) > (cur["remote_updated_at"] or "", cur["title"]):
            best[stem] = r
    keep = {r["id"] for r in best.values()}
    return [r for r in rows if r["id"] in keep]


def propose(conn: sqlite3.Connection, course_id: int) -> list[Proposed]:
    """Main's proposal for this course, from its slides (课件); nothing is written."""
    course = conn.execute("SELECT code FROM course WHERE id = ?", (course_id,)).fetchone()
    code = course["code"] if course else ""
    rows = conn.execute(
        "SELECT * FROM course_file WHERE course_id = ? AND category = 'slides' "
        "ORDER BY COALESCE(learn_order, 1000000), title COLLATE NOCASE",
        (course_id,),
    ).fetchall()
    keyed: dict[int, Proposed] = {}
    loose: list[Proposed] = []
    notes: list[Proposed] = []
    for r in _newest(rows):
        # Main's reading of the material (the prompt compiler) comes first; names otherwise.
        organized = r["learn_order"] is not None
        n = (r["lecture_no"] or None) if organized else lecture_number(r["title"])
        named_notes = (
            r["material_role"] == "course_notes" if organized else bool(_NOTES.search(PurePath(r["title"]).stem))
        )
        # A file of one lecture is never split, even when it is long or has an outline.
        chapters: list[tuple[str, int, int]] = []
        if n is None or named_notes:
            pages, outline = _pdf_shape(r["path"])
            if pages is not None and (named_notes or pages > NOTES_MIN_PAGES):
                chapters = _chapters(outline, pages)
        if chapters:
            for title, first, last in chapters:
                part = Part(int(r["id"]), first, last)
                k = lecture_number(title) if _LECTURE.search(title) else None
                if k is not None:
                    unit = keyed.setdefault(k, Proposed("", k))
                    unit.week = unit.week or _is_week(title)
                    unit.parts.append(part)
                else:
                    notes.append(Proposed(title[:80] or _clean(r["title"], code), None, parts=[part]))
            continue
        if n is None or named_notes:
            loose.append(
                Proposed(_clean(r["title"], code) or PurePath(r["title"]).stem, None, parts=[Part(int(r["id"]))])
            )
            continue
        unit = keyed.setdefault(n, Proposed("", n))
        unit.week = unit.week or _is_week(r["title"])
        unit.parts.append(Part(int(r["id"])))
        if not unit.title:
            unit.title = _clean(r["title"], code)
    out: list[Proposed] = []
    for n in sorted(keyed):
        unit = keyed[n]
        label = disk("units.week", n=n) if unit.week else disk("units.lecture", n=n)
        unit.title = f"{label} · {unit.title}" if unit.title else label
        out.append(unit)
    return out + notes + loose


def apply_proposal(conn: sqlite3.Connection, course_id: int) -> int:
    """Replace the units the student has not edited by a fresh proposal. Files (or page
    ranges) already in an edited unit are left out. Returns how many units were made. A course
    cut into lessons (selfcourse/lessons.py) keeps its lessons: they are re-cut there."""
    if conn.execute(
        "SELECT 1 FROM learning_unit WHERE course_id = ? AND planned_by IN ('coach', 'cut') LIMIT 1", (course_id,)
    ).fetchone():
        return 0
    now = utcnow()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "DELETE FROM unit_part WHERE unit_id IN "
            "(SELECT id FROM learning_unit WHERE course_id = ? AND user_edited = 0)",
            (course_id,),
        )
        conn.execute("DELETE FROM learning_unit WHERE course_id = ? AND user_edited = 0", (course_id,))
        claimed = {
            r[0]
            for r in conn.execute(
                "SELECT p.course_file_id FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id "
                "WHERE u.course_id = ?",
                (course_id,),
            )
        }
        top = conn.execute("SELECT COALESCE(MAX(position), 0) FROM learning_unit WHERE course_id = ?", (course_id,))
        position = int(top.fetchone()[0])
        made = 0
        for unit in propose(conn, course_id):
            parts = [p for p in unit.parts if p.file_id not in claimed]
            if not parts:
                continue
            position += 1
            uid = conn.execute(
                "INSERT INTO learning_unit (course_id, title, position, user_edited, created_at, updated_at) "
                "VALUES (?, ?, ?, 0, ?, ?)",
                (course_id, unit.title, position, now, now),
            ).lastrowid
            _write_parts(conn, int(uid or 0), parts)
            made += 1
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return made


def _write_parts(conn: sqlite3.Connection, unit_id: int, parts: list[Part]) -> None:
    conn.execute("DELETE FROM unit_part WHERE unit_id = ?", (unit_id,))
    for i, p in enumerate(parts):
        conn.execute(
            "INSERT INTO unit_part (unit_id, course_file_id, page_from, page_to, position) VALUES (?, ?, ?, ?, ?)",
            (unit_id, p.file_id, p.page_from, p.page_to, i),
        )


# ---------------------------------------------------------------- the student's edits


def _unit(conn: sqlite3.Connection, unit_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM learning_unit WHERE id = ?", (unit_id,)).fetchone()
    if row is None:
        raise LookupError(f"unit {unit_id}")
    return row


def create(conn: sqlite3.Connection, course_id: int, title: str) -> int:
    now = utcnow()
    top = conn.execute("SELECT COALESCE(MAX(position), 0) FROM learning_unit WHERE course_id = ?", (course_id,))
    uid = conn.execute(
        "INSERT INTO learning_unit (course_id, title, position, user_edited, created_at, updated_at) "
        "VALUES (?, ?, ?, 1, ?, ?)",
        (course_id, title.strip() or disk("units.untitled"), int(top.fetchone()[0]) + 1, now, now),
    ).lastrowid
    return int(uid or 0)


def rename(conn: sqlite3.Connection, unit_id: int, title: str) -> None:
    _unit(conn, unit_id)
    if not title.strip():
        raise ValueError("a unit needs a name")
    conn.execute(
        "UPDATE learning_unit SET title = ?, user_edited = 1, updated_at = ? WHERE id = ?",
        (title.strip()[:120], utcnow(), unit_id),
    )


def set_parts(conn: sqlite3.Connection, unit_id: int, parts: list[Part]) -> None:
    """This unit's files and page ranges, as the student set them. A file must belong to
    the unit's course; a range must be sensible."""
    unit = _unit(conn, unit_id)
    for p in parts:
        f = conn.execute("SELECT course_id FROM course_file WHERE id = ?", (p.file_id,)).fetchone()
        if f is None or int(f["course_id"]) != int(unit["course_id"]):
            raise ValueError(f"file {p.file_id} is not in this course")
        if (p.page_from is None) != (p.page_to is None) or (
            p.page_from is not None and p.page_to is not None and not 1 <= p.page_from <= p.page_to
        ):
            raise ValueError("a page range needs a first and a last page, first <= last")
    conn.execute("BEGIN IMMEDIATE")
    try:
        _write_parts(conn, unit_id, parts)
        conn.execute("UPDATE learning_unit SET user_edited = 1, updated_at = ? WHERE id = ?", (utcnow(), unit_id))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def delete(conn: sqlite3.Connection, unit_id: int) -> None:
    _unit(conn, unit_id)
    conn.execute("DELETE FROM unit_part WHERE unit_id = ?", (unit_id,))
    conn.execute("DELETE FROM learning_unit WHERE id = ?", (unit_id,))


def reorder(conn: sqlite3.Connection, course_id: int, ids: list[int]) -> None:
    mine = {r[0] for r in conn.execute("SELECT id FROM learning_unit WHERE course_id = ?", (course_id,))}
    if set(ids) != mine:
        raise ValueError("the new order must list every unit of the course once")
    now = utcnow()
    for pos, uid in enumerate(ids, start=1):
        conn.execute(
            "UPDATE learning_unit SET position = ?, user_edited = 1, updated_at = ? WHERE id = ?", (pos, now, uid)
        )


# ---------------------------------------------------------------- what is in a unit


def page_of(hint: str | None) -> int | None:
    m = _PAGE.search(hint or "")
    return int(m.group(1)) if m else None


_WORD = re.compile(r"[A-Za-z]{4,}|[\u4e00-\u9fff]{2,}")
_GENERIC = {"lecture", "slides", "slide", "week", "chapter", "notes", "part", "session", "module", "teaching",
            "preparation", "course", "default", "section", "overview", "introduction", "intro", "with"}  # fmt: skip


def _words(text: str, skip: frozenset[str] = frozenset()) -> set[str]:
    return {w.lower()[:6] for w in _WORD.findall(text or "") if w.lower() not in _GENERIC and w.lower() not in skip}


def point_units(conn: sqlite3.Connection, course_id: int) -> dict[int, int]:
    """Knowledge point id -> unit id. By the point's source file (or a newer version of it
    in a unit) and, for a page range, the page its source names. Points from older batches
    have no source file but a chapter name, which usually names the file ("2_basics.pdf"),
    the topic ("Fertility") or the week ("Week 03: Edges"): tried in that order.
    Supplements from public courses stay outside the units."""
    code = conn.execute("SELECT code FROM course WHERE id = ?", (course_id,)).fetchone()
    skip = frozenset(w.lower() for w in _WORD.findall(code["code"] if code else ""))  # "AIAA" says nothing
    parts = conn.execute(
        "SELECT p.unit_id, p.course_file_id, p.page_from, p.page_to, f.title, u.title AS unit_title "
        "FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id JOIN course_file f ON f.id = p.course_file_id "
        "WHERE u.course_id = ? ORDER BY u.position, p.position",
        (course_id,),
    ).fetchall()
    by_file: dict[int, list[sqlite3.Row]] = {}
    by_stem: dict[str, list[sqlite3.Row]] = {}
    by_number: dict[int, int] = {}
    unit_words: dict[int, set[str]] = {}
    for p in parts:
        by_file.setdefault(int(p["course_file_id"]), []).append(p)
        by_stem.setdefault(version_stem(p["title"]), []).append(p)
        uid = int(p["unit_id"])
        unit_words.setdefault(uid, set()).update(_words(p["unit_title"], skip))
        if p["page_from"] is None:
            unit_words[uid].update(_words(PurePath(p["title"]).stem, skip))
            n = lecture_number(p["title"])
            if n is not None:
                by_number.setdefault(n, uid)
    titles = {
        int(r[0]): r[1] for r in conn.execute("SELECT id, title FROM course_file WHERE course_id = ?", (course_id,))
    }
    out: dict[int, int] = {}
    for kp in conn.execute(
        "SELECT id, source_file_id, source_hint, chapter, origin FROM knowledge_point WHERE course_id = ?",
        (course_id,),
    ):
        if kp["origin"] == "external":
            continue
        if kp["source_file_id"] is not None:
            fid = int(kp["source_file_id"])
            cands = by_file.get(fid) or by_stem.get(version_stem(titles.get(fid, "")), [])
            page = page_of(kp["source_hint"])
            for c in cands:
                if c["page_from"] is None or (page is not None and c["page_from"] <= page <= c["page_to"]):
                    out[int(kp["id"])] = int(c["unit_id"])
                    break
            else:
                if cands and page is None:
                    out[int(kp["id"])] = int(cands[0]["unit_id"])
            continue
        chapter = kp["chapter"] or ""
        named = by_stem.get(version_stem(chapter))
        if named:
            out[int(kp["id"])] = int(named[0]["unit_id"])
            continue
        mine = _words(chapter, skip)
        best = max(unit_words.items(), key=lambda kv: len(kv[1] & mine), default=None)
        if best is not None and len(best[1] & mine) >= 1:
            out[int(kp["id"])] = best[0]
            continue
        n = lecture_number(chapter) if _LECTURE.search(chapter.replace("_", " ")) else None
        if n is not None and n in by_number:
            out[int(kp["id"])] = by_number[n]
    return out


def shown_title(title: str) -> str:
    """Main's "Week 3 · Trees" and the like follow the interface language; the rest of a
    title is the course's own words."""
    head, sep, rest = title.partition(" · ")
    return relocalize(head, "units.") + sep + rest


def listing(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    units = conn.execute(
        "SELECT * FROM learning_unit WHERE course_id = ? ORDER BY position, id", (course_id,)
    ).fetchall()
    kp_unit = point_units(conn, course_id)
    counts: dict[int, dict[str, int]] = {int(u["id"]): {"points": 0, "questions": 0, "due": 0} for u in units}
    other = {"points": 0, "questions": 0, "due": 0}
    for kp in conn.execute("SELECT id FROM knowledge_point WHERE course_id = ?", (course_id,)):
        counts.get(kp_unit.get(int(kp["id"]), -1), other)["points"] += 1
    now = utcnow()
    for q in conn.execute(
        "SELECT q.knowledge_point_id AS kp, "
        "(ri.question_id IS NOT NULL AND ri.graduated = 0 AND ri.due_at <= ?) AS due "
        "FROM question q LEFT JOIN review_item ri ON ri.question_id = q.id WHERE q.course_id = ? AND q.retired = 0",
        (now, course_id),
    ):
        bucket = counts.get(kp_unit.get(int(q["kp"] or 0), -1), other)
        bucket["questions"] += 1
        bucket["due"] += int(q["due"] or 0)
    out = []
    for u in units:
        parts = conn.execute(
            "SELECT p.*, f.title, f.path, f.category FROM unit_part p JOIN course_file f ON f.id = p.course_file_id "
            "WHERE p.unit_id = ? ORDER BY p.position",
            (u["id"],),
        ).fetchall()
        out.append(
            {
                "id": int(u["id"]),
                "title": shown_title(u["title"]),
                "edited": bool(u["user_edited"]),
                # A lesson (REQUIREMENTS §4.15): how long, what for, which stage, done or not.
                "lesson": u["planned_by"] in ("coach", "cut"),
                "minutes": u["minutes"],
                "goals": json.loads(u["goals"] or "[]"),
                "stage": u["stage"],
                "stage_title": u["stage_title"],
                "has_brief": bool(u["brief"]),
                "done": u["done_at"] is not None,
                # 分轻重: core / normal / minor; a minor lesson is in the path once opened.
                "weight": u["weight"],
                "chosen": u["chosen_at"] is not None,
                **counts[int(u["id"])],
                "parts": [
                    {
                        "file_id": int(p["course_file_id"]),
                        "title": p["title"],
                        "page_from": p["page_from"],
                        "page_to": p["page_to"],
                        "readable": bool(
                            p["path"] and PurePath(p["path"]).suffix.lower() == ".pdf" and Path(p["path"]).is_file()
                        ),
                        "downloaded": bool(p["path"] and Path(p["path"]).is_file()),
                    }
                    for p in parts
                ],
            }
        )
    return {"units": out, "other": other}


def unit_point_ids(conn: sqlite3.Connection, unit_id: int) -> list[int]:
    unit = _unit(conn, unit_id)
    mapping = point_units(conn, int(unit["course_id"]))
    return [kp for kp, uid in mapping.items() if uid == unit_id]
