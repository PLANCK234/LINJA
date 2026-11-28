"""What of a course of one's own is learned, and how (REQUIREMENTS §4.15 先有索引、学什么拆什么).

The owner, 2026-11-28: the numbers are only defaults; do not cut everything at once; first know
roughly what the material holds (an index), then cut what the student wants to learn, and talk
with them. So a course has:

- an index: every material's chapters, pages, rough minutes and one sentence of what each covers;
- a scope: the parts to learn (table course_scope), each normal, deep (taught in detail) or light
  (only the main line); a part not cut yet has cut_at NULL;
- its own requirements (course.study_json): minutes per lesson, most lessons, questions per lesson,
  and notes for the Coach; what is not given falls back to the parameters (linja/params.py).

Before the student says anything, the scope is the first chapter, so there is something to study at
once, and the Coach asks in the plan conversation what else to learn.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from linja import params
from linja.core.db import record_event, utcnow
from linja.i18n import t
from linja.selfcourse import structure

PRIORITY_FROM = 60  # pages: a scan this long is read contents first (lessons.PRIORITY_FROM)

DEPTHS = ("deep", "normal", "light")
# How long a lesson is, by how deep the student wants a part taught (of the course's lesson minutes).
DEPTH_MINUTES = {"deep": 0.75, "normal": 1.0, "light": 1.4}
START_LESSONS = 3  # lessons' worth taken to start with when a material has no chapters
UNREAD_MINUTES = 2.0  # a page not read yet, for the start of a scan without chapters (a textbook page's floor)
# The course's own requirements: (lowest, highest); 0 or absent is "the default".
SETTINGS = {"lesson_minutes": (15, 120), "max_lessons": (3, 60), "questions_per_lesson": (5, 100)}
NOTES_CHARS = 1000
OPENING_CHAPTERS = 15


@dataclass
class Part:
    file_id: int
    first: int  # 0 and 0: a file without pages, whole
    last: int
    depth: str = "normal"


# ------------------------------------------------------------------ the course's own requirements


def settings(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT study_json FROM course WHERE id = ?", (course_id,)).fetchone()
    try:
        data = json.loads(row["study_json"] or "{}") if row is not None else {}
    except json.JSONDecodeError:
        data = {}
    out: dict[str, Any] = {k: int(data.get(k) or 0) for k in SETTINGS}
    out["notes"] = str(data.get("notes") or "")[:NOTES_CHARS]
    return out


def set_settings(conn: sqlite3.Connection, course_id: int, given: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Merge what was given (a number out of range is said, not taken; 0 goes back to the default)."""
    now = settings(conn, course_id)
    problems: list[str] = []
    for key, (lo, hi) in SETTINGS.items():
        if key not in given or given[key] is None:
            continue
        try:
            n = int(given[key])
        except (TypeError, ValueError):
            problems.append(f"{key}: not a number")
            continue
        if n and not lo <= n <= hi:
            problems.append(f"{key}: {n} is not between {lo} and {hi}")
            continue
        now[key] = n
    if isinstance(given.get("notes"), str):
        now["notes"] = given["notes"].strip()[:NOTES_CHARS]
    conn.execute("UPDATE course SET study_json = ? WHERE id = ?", (json.dumps(now, ensure_ascii=False), course_id))
    return now, problems


def lesson_minutes(conn: sqlite3.Connection, course_id: int) -> int:
    return settings(conn, course_id)["lesson_minutes"] or int(params.get(conn, "lesson.minutes"))


def max_lessons(conn: sqlite3.Connection, course_id: int) -> int:
    return settings(conn, course_id)["max_lessons"] or int(params.get(conn, "lessons.max"))


def questions_per_lesson(conn: sqlite3.Connection, course_id: int) -> int:
    return settings(conn, course_id)["questions_per_lesson"] or int(params.get(conn, "questions.per_file"))


# ------------------------------------------------------------------ the scope


def rows(conn: sqlite3.Connection, course_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM course_scope WHERE course_id = ? ORDER BY id", (course_id,)).fetchall()


def chapters(m: Any) -> list[tuple[str, int, int]]:
    """A paged material's chapters within its part: (title, first page, last page), at the shallowest
    level it has; the pages before the first chapter (front matter) are no chapter."""
    inside = [(lv, title, page) for lv, title, page in m.outline if m.lo <= page <= m.hi]
    if not inside:
        return []
    top = min(lv for lv, _, _ in inside)
    starts = [(title, page) for lv, title, page in inside if lv == top]
    out = []
    for i, (title, page) in enumerate(starts):
        end = starts[i + 1][1] - 1 if i + 1 < len(starts) else m.hi
        if end >= page:
            out.append((title, page, end))
    return out


def start_parts(mats: list[Any], target: int) -> list[Part]:
    """Something to study before the student said what: the first chapter of the first material, or
    about three lessons' worth from its start when it has no chapters."""
    parts: list[Part] = []
    acc = 0.0
    for m in mats:
        if not m.pages:
            parts.append(Part(m.file_id, 0, 0))
            acc += m.total
        else:
            found = chapters(m)
            if found and not parts:
                _, first, last = found[0]
                return [Part(m.file_id, first, last)]
            if not found and m.hi < min(m.pages, structure.FRONT_MAX) and m.pages > PRIORITY_FROM:
                # A long scan whose contents are still being looked for (scanread.reading_order): its
                # first chapter is known soon; a start by length now would miss it.
                break
            last = m.lo
            for n in range(m.lo, m.hi + 1):
                acc += m.minutes[n - 1]
                last = n
                if acc >= START_LESSONS * target:
                    break
            if acc < START_LESSONS * target and m.hi < m.pages:
                # A scan still being read: the start reaches as far as its unread pages would make up
                # (a page about UNREAD_MINUTES); it is cut as far as it is read, the rest when read.
                more = int((START_LESSONS * target - acc) / UNREAD_MINUTES)
                last = min(m.pages, m.hi + more)
                acc = START_LESSONS * target
            parts.append(Part(m.file_id, m.lo, last))
        if acc >= START_LESSONS * target:
            break
    return parts


def _derived(conn: sqlite3.Connection, course_id: int) -> list[Part]:
    """The parts the lessons cut before scopes existed already cover: kept as they are."""
    spans: dict[int, list[tuple[int, int]]] = {}
    for r in conn.execute(
        "SELECT p.course_file_id, p.page_from, p.page_to FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id "
        "WHERE u.course_id = ? AND u.planned_by IN ('coach', 'cut')",
        (course_id,),
    ):
        spans.setdefault(int(r[0]), []).append((int(r[1] or 0), int(r[2] or 0)))
    parts = []
    for fid, got in spans.items():
        got.sort()
        a, b = got[0]
        for x, y in got[1:]:
            if x <= b + 1:
                b = max(b, y)
            else:
                parts.append(Part(fid, a, b))
                a, b = x, y
        parts.append(Part(fid, a, b))
    return parts


def _insert(conn: sqlite3.Connection, course_id: int, parts: list[Part], by: str, cut_at: str | None) -> None:
    now = utcnow()
    for p in parts:
        conn.execute(
            "INSERT INTO course_scope (course_id, course_file_id, page_from, page_to, depth, chosen_by, cut_at, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (course_id, p.file_id, p.first, p.last, p.depth if p.depth in DEPTHS else "normal", by, cut_at, now),
        )


def ensure(conn: sqlite3.Connection, course_id: int, mats: list[Any], target: int) -> str:
    """A scope for the course: "" when it had one, "derived" from lessons cut before, "started" with
    the first chapter, "none" when there is nothing to learn yet."""
    if rows(conn, course_id):
        return ""
    old = _derived(conn, course_id)
    if old:
        _insert(conn, course_id, old, "coach", utcnow())
        return "derived"
    first = start_parts(mats, target)
    if not first:
        return "none"
    _insert(conn, course_id, first, "start", None)
    record_event(conn, "scope_started", "course", course_id, parts=len(first))
    return "started"


def replace(conn: sqlite3.Connection, course_id: int, parts: list[Part], by: str) -> list[str]:
    """The student's (or the Coach's for them) scope. Parts are checked against the course's files and
    pages; a part that is the same as before keeps its lessons. Returns the problems with what was given."""
    from linja.selfcourse import lessons

    course = conn.execute("SELECT dir FROM course WHERE id = ?", (course_id,)).fetchone()
    cdir = Path(course["dir"])
    problems: list[str] = []
    ok: list[Part] = []
    for p in parts:
        f = conn.execute(
            "SELECT id, title FROM course_file WHERE id = ? AND course_id = ? AND path IS NOT NULL",
            (p.file_id, course_id),
        ).fetchone()
        if f is None:
            problems.append(f"no file {p.file_id} in this course")
            continue
        total = len(lessons.pages_of(cdir, p.file_id))
        if total:
            first, last = max(1, p.first or 1), min(total, p.last or total)
            if first > last:
                problems.append(f"{f['title']}: pages {p.first}-{p.last} are not in it (1-{total})")
                continue
        else:
            first, last = 0, 0
        if any(q.file_id == p.file_id and not (last < q.first or first > q.last) for q in ok):
            problems.append(f"{f['title']}: pages {first}-{last} overlap another part")
            continue
        ok.append(Part(p.file_id, first, last, p.depth if p.depth in DEPTHS else "normal"))
    old = {(r["course_file_id"], r["page_from"], r["page_to"], r["depth"]): r["cut_at"] for r in rows(conn, course_id)}
    conn.execute("DELETE FROM course_scope WHERE course_id = ?", (course_id,))
    now = utcnow()
    for p in ok:
        cut = old.get((p.file_id, p.first, p.last, p.depth))
        conn.execute(
            "INSERT INTO course_scope (course_id, course_file_id, page_from, page_to, depth, chosen_by, cut_at, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (course_id, p.file_id, p.first, p.last, p.depth, by, cut, now),
        )
    record_event(conn, "scope_changed", "course", course_id, parts=len(ok), by=by, problems=problems[:5])
    return problems


# ------------------------------------------------------------------ the index


def _about(cdir: Path) -> dict[tuple[int, str], str]:
    from linja.selfcourse import structure

    out: dict[tuple[int, str], str] = {}
    for fid, said in structure._load_cache(cdir).items():
        for e in said.get("entries") or []:
            if e.get("about"):
                out[(int(fid), structure._norm(str(e.get("title") or "")))] = str(e["about"])[:300]
    return out


def index(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    """Every material with its chapters, rough minutes, what each covers, and what of it is in the
    scope (the course page's 资料目录, and what the Coach talks about)."""
    from linja.selfcourse import lessons, structure

    course = conn.execute("SELECT dir FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        return []
    about = _about(Path(course["dir"]))
    parts = [
        (int(r["course_file_id"]), int(r["page_from"]), int(r["page_to"]), r["depth"]) for r in rows(conn, course_id)
    ]

    def scoped(fid: int, first: int, last: int) -> str:
        for f, a, b, depth in parts:
            if f == fid and (a == 0 or not (last < a or first > b)):
                return str(depth)
        return ""

    out = []
    for m in lessons.materials(conn, course_id):
        found = chapters(m) if m.pages else []
        if not found:
            found = [(m.title, m.lo if m.pages else 0, m.hi if m.pages else 0)]
        items = []
        for title, first, last in found:
            depth = scoped(m.file_id, first, last)
            items.append(
                {
                    "title": title,
                    "from": first,
                    "to": last,
                    "minutes": round(m.span(first, last) if m.pages else m.total),
                    "about": about.get((m.file_id, structure._norm(title)), ""),
                    "in_scope": bool(depth),
                    "depth": depth or "normal",
                }
            )
        out.append(
            {"file_id": m.file_id, "title": m.title, "pages": m.pages, "minutes": round(m.total), "chapters": items}
        )
    return out


def describe(conn: sqlite3.Connection, course_id: int) -> str:
    """The index and the scope for the Coach's plan conversation (coach/intake.md)."""
    lines = []
    for f in index(conn, course_id):
        lines.append(f"f{f['file_id']}: {f['title']} ({f['pages'] or 'one piece'} pages, about {f['minutes']} min)")
        for c in f["chapters"]:
            mark = f"[in scope, {c['depth']}]" if c["in_scope"] else "[not in scope]"
            pages = f"p. {c['from']}-{c['to']}" if c["from"] else "whole file"
            about = f": {c['about']}" if c["about"] else ""
            lines.append(f"  - {pages} {c['title'][:120]} (~{c['minutes']} min) {mark}{about}")
    return "\n".join(lines) or "(no material yet)"


def opening(conn: sqlite3.Connection, course_id: int) -> str:
    """What the Coach says first (made by the program from the index, no model call): what the
    material holds, what was cut to start with, and what the student would like."""
    items = [(f, c) for f in index(conn, course_id) for c in f["chapters"]]
    if not items:
        return ""
    lines = [t("self.opening.head")]
    for _, c in items[:OPENING_CHAPTERS]:
        hours = round(c["minutes"] / 60, 1)
        about = t("self.opening.about", about=c["about"]) if c["about"] else ""
        lines.append(t("self.opening.chapter", title=c["title"][:80], hours=hours, about=about))
    if len(items) > OPENING_CHAPTERS:
        lines.append(t("self.opening.more", n=len(items) - OPENING_CHAPTERS))
    first_only = {r["chosen_by"] for r in rows(conn, course_id)} == {"start"}
    started = [c["title"][:80] for _, c in items if c["in_scope"]] if first_only else []
    if started:
        lines += ["", t("self.opening.started", titles=t("main.sep").join(started[:3]))]
    lines += ["", t("self.opening.ask")]
    return "\n".join(lines)


def say_opening(conn: sqlite3.Connection, course_id: int) -> bool:
    """Put the opening into the plan conversation once. True when it was added."""
    from linja.selfcourse import plan

    now = plan.state(conn, course_id)
    talk = list(now["talk"])
    if any(x.get("kind") == "opening" for x in talk):
        return False
    text = opening(conn, course_id)
    if not text:
        return False
    talk.append({"who": "coach", "text": text, "kind": "opening"})
    plan._save(conn, course_id, now["status"] if now["status"] != "none" else "asking", now["plan"], talk)
    record_event(conn, "course_plan_asked", "course", course_id)
    return True
