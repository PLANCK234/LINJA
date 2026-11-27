"""Cutting material into lessons (REQUIREMENTS §4.15 拆成一节一节的课, ARCHITECTURE §7).

The Coach sees every file's outline (several levels), its pages and how long each part takes to
study, and cuts the whole into lessons of about ``lesson.minutes`` (40 by default). The program
checks the answer: files and pages exist, pages are neither used twice nor forgotten, lessons
are of a sensible length. A bad answer goes back once with the problems listed; a second bad
one, or no model, gives way to a cut by the outline and the page lengths.

Pages: a PDF's pages, a PPTX's slides. Other files (Markdown, Word, code) are one piece each.
Their text is cached per page in the course's working folder (``_course/pages/<file>.json``).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from linja import params, prompts
from linja.backends import ChatBackend
from linja.core.db import record_event, utcnow
from linja.library.sync import text_of
from linja.packs.loader import data_block

log = logging.getLogger(__name__)

MAX_PAGES = 2000
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
# Study pace, reading with care: about 150 English words (900 letters) or 300 Chinese
# characters a minute; the questions of a lesson come on top and are not counted here.
LATIN_PER_MIN = 900
CJK_PER_MIN = 300
MIN_PAGE_MINUTES = 0.5  # a figure-only page still takes a moment


# ------------------------------------------------------------------ pages


def read_pages(path: Path) -> list[str]:
    """Text of each page (PDF) or slide (PPTX); [] when it cannot be read."""
    return read_pages_checked(path)[0]


def read_pages_checked(path: Path) -> tuple[list[str], str]:
    """The pages, and why there are none when there are none: "password" (locked with a
    password), "damaged" (not a PDF LINJA can open), or "" (read; the pages may still be pictures,
    workspace/scans.py). Encrypted PDFs without a password open with pypdf's crypto extra."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            logging.getLogger("pypdf").setLevel(logging.ERROR)
            reader = PdfReader(str(path))
            if reader.is_encrypted and not reader.decrypt(""):
                return [], "password"
            pages = []
            for p in reader.pages[:MAX_PAGES]:
                try:
                    pages.append((p.extract_text() or "").strip())
                except Exception:  # noqa: BLE001 - one broken page: the rest of the book is still read
                    pages.append("")
            return pages, ""
        if suffix == ".pptx":
            return _pptx_slides(path), ""
    except Exception as err:  # noqa: BLE001 - untrusted files: an unreadable one is listed with its reason
        name = type(err).__name__
        log.info("cannot read pages of %s: %s", path.name, name)
        return [], "password" if "Password" in name or "NotDecrypted" in name else "damaged"
    return [], ""


_SLIDE = re.compile(r"ppt/slides/slide(\d+)\.xml$")
_TEXT_RUN = re.compile(r"<a:t>([^<]*)</a:t>")


def _pptx_slides(path: Path) -> list[str]:
    """The words on each slide, from the slide XML (no dependency; layout and pictures are lost)."""
    import html

    with zipfile.ZipFile(path) as z:
        names = sorted(
            ((int(m.group(1)), n) for n in z.namelist() if (m := _SLIDE.search(n))),
        )
        out = []
        for _, name in names[:MAX_PAGES]:
            xml = z.read(name).decode("utf-8", errors="replace")
            out.append(" ".join(html.unescape(t) for t in _TEXT_RUN.findall(xml)).strip())
        return out


def _pages_path(cdir: Path, file_id: int) -> Path:
    return cdir / "_course" / "pages" / f"{file_id}.json"


def cache_pages(cdir: Path, file_id: int, path: Path) -> int:
    return store_pages(cdir, file_id, read_pages(path))


def store_pages(cdir: Path, file_id: int, pages: list[str]) -> int:
    target = _pages_path(cdir, file_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    return len(pages)


def pages_of(cdir: Path, file_id: int) -> list[str]:
    p = _pages_path(cdir, file_id)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [str(x) for x in data] if isinstance(data, list) else []


def page_text(cdir: Path, file_id: int, first: int, last: int) -> str:
    """Pages ``first``..``last`` (1-based), each headed "[p. N]" so that sources can name pages."""
    pages = pages_of(cdir, file_id)
    return "\n\n".join(f"[p. {n}]\n{pages[n - 1]}" for n in range(max(1, first), min(last, len(pages)) + 1))


def minutes_for(text: str) -> float:
    cjk = len(_CJK.findall(text))
    latin = len(text) - cjk
    return cjk / CJK_PER_MIN + latin / LATIN_PER_MIN


def page_minutes(pages: list[str]) -> list[float]:
    return [max(MIN_PAGE_MINUTES, minutes_for(p)) for p in pages]


def outline(path: Path, depth: int = 3) -> list[tuple[int, str, int]]:
    """A PDF's outline to ``depth`` levels: (level, title, first page), in page order."""
    if path.suffix.lower() != ".pdf":
        return []
    out: list[tuple[int, str, int]] = []
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))

        def walk(items: list[Any], level: int) -> None:
            for item in items:
                if isinstance(item, list):
                    if level < depth:
                        walk(item, level + 1)
                    continue
                try:
                    out.append((level, str(item.title).strip(), reader.get_destination_page_number(item) + 1))
                except Exception:  # noqa: BLE001, S112 - a broken entry is skipped
                    continue

        walk(list(reader.outline), 1)
    except Exception:  # noqa: BLE001 - untrusted files
        return []
    return sorted(out, key=lambda e: (e[2], e[0]))


# ------------------------------------------------------------------ the material


@dataclass
class Material:
    key: str  # "f<id>"
    file_id: int
    title: str
    pages: int  # 0: one piece, not paged
    minutes: list[float]  # per page; one entry for a piece
    outline: list[tuple[int, str, int]] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(self.minutes)

    def span(self, first: int, last: int) -> float:
        if not self.pages:
            return self.total
        return sum(self.minutes[first - 1 : last])


def materials(conn: sqlite3.Connection, course_id: int) -> list[Material]:
    """What there is to cut, in Main's study order."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    cdir = Path(course["dir"])
    out = []
    for r in conn.execute(
        "SELECT * FROM course_file WHERE course_id = ? AND path IS NOT NULL AND category = 'slides' "
        "AND text_chars > 0 ORDER BY COALESCE(learn_order, 9999), title, id",
        (course_id,),
    ):
        fid = int(r["id"])
        pages = pages_of(cdir, fid)
        if not pages and Path(r["path"]).suffix.lower() in (".pdf", ".pptx") and Path(r["path"]).is_file():
            # A Canvas deck has no page cache yet (only folders of one's own are read page by page).
            cache_pages(cdir, fid, Path(r["path"]))
            pages = pages_of(cdir, fid)
        if pages:
            out.append(Material(f"f{fid}", fid, r["title"], len(pages), page_minutes(pages), outline(Path(r["path"]))))
        else:
            out.append(Material(f"f{fid}", fid, r["title"], 0, [max(1.0, minutes_for(text_of(cdir, fid)))]))
    return out


def describe(m: Material) -> str:
    """One file for the Coach: pages, minutes, and the outline with the minutes of each entry."""
    if not m.pages:
        return f"{m.key}: {m.title} (one piece, about {round(m.total)} min)"
    lines = [f"{m.key}: {m.title} ({m.pages} pages, about {round(m.total)} min in all)"]
    entries = m.outline[:400]
    for i, (level, title, page) in enumerate(entries):
        nxt = next((p for lv, _, p in entries[i + 1 :] if lv <= level), m.pages + 1)
        end = max(page, nxt - 1)
        lines.append(f"{'  ' * level}- p. {page}-{end}: {title[:120]} (~{round(m.span(page, end))} min)")
    if not entries:
        # No outline: the pages in blocks of ten, so the Coach can still cut by length.
        for start in range(1, m.pages + 1, 10):
            end = min(m.pages, start + 9)
            lines.append(f"  - p. {start}-{end} (~{round(m.span(start, end))} min)")
    return "\n".join(lines)


# ------------------------------------------------------------------ the Coach's cut

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["stages", "lessons", "skip"],
    "properties": {
        "stages": {"type": "array", "items": {"type": "string"}},
        "lessons": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "stage", "goals", "parts"],
                "properties": {
                    "title": {"type": "string"},
                    "stage": {"type": "integer"},
                    "goals": {"type": "array", "items": {"type": "string"}},
                    "parts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["file", "from", "to"],
                            "properties": {
                                "file": {"type": "string"},
                                "from": {"type": "integer"},
                                "to": {"type": "integer"},
                            },
                        },
                    },
                },
            },
        },
        "skip": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["file", "from", "to", "why"],
                "properties": {
                    "file": {"type": "string"},
                    "from": {"type": "integer"},
                    "to": {"type": "integer"},
                    "why": {"type": "string"},
                },
            },
        },
    },
}


@dataclass
class Lesson:
    title: str
    stage: int
    goals: list[str]
    parts: list[tuple[int, int | None, int | None]]  # file id, first, last page (None: the whole)
    minutes: int = 0


EDGE_SLACK = 2  # cover pages and blank pages at either end may go unmentioned


def check(answer: dict[str, Any], mats: list[Material], target: int) -> tuple[list[Lesson], list[str], list[str]]:
    """The lessons in the answer, the problems with them, and the stage titles."""
    by_key = {m.key: m for m in mats}
    problems: list[str] = []
    lessons: list[Lesson] = []
    used: dict[str, list[tuple[int, int, int]]] = {}  # key -> (first, last, lesson index)
    for i, raw in enumerate(answer.get("lessons") or []):
        title = str(raw.get("title") or "").strip()[:160] or f"Lesson {i + 1}"
        parts: list[tuple[int, int | None, int | None]] = []
        minutes = 0.0
        for p in raw.get("parts") or []:
            m = by_key.get(str(p.get("file")))
            if m is None:
                problems.append(f'lesson {i + 1} "{title}": no file {p.get("file")}')
                continue
            if not m.pages:
                parts.append((m.file_id, None, None))
                minutes += m.total
                used.setdefault(m.key, []).append((0, 0, i))
                continue
            first, last = int(p.get("from") or 0), int(p.get("to") or 0)
            if not 1 <= first <= last <= m.pages:
                problems.append(f'lesson {i + 1} "{title}": pages {first}-{last} are not in {m.key} (1-{m.pages})')
                continue
            parts.append((m.file_id, first, last))
            minutes += m.span(first, last)
            used.setdefault(m.key, []).append((first, last, i))
        if not parts:
            problems.append(f'lesson {i + 1} "{title}": no valid parts')
            continue
        lessons.append(
            Lesson(
                title,
                max(1, int(raw.get("stage") or 1)),
                [str(g).strip()[:200] for g in raw.get("goals") or [] if str(g).strip()][:6],
                parts,
                round(minutes),
            )
        )
    for s in answer.get("skip") or []:
        m = by_key.get(str(s.get("file")))
        if m is None:
            continue
        if not m.pages:
            used.setdefault(m.key, []).append((0, 0, -1))
        else:
            first, last = int(s.get("from") or 0), int(s.get("to") or 0)
            if 1 <= first <= last <= m.pages:
                used.setdefault(m.key, []).append((first, last, -1))
    for m in mats:
        spans = used.get(m.key, [])
        if not m.pages:
            if not spans:
                problems.append(f"{m.key} ({m.title}) is in no lesson and not skipped")
            continue
        count = [0] * (m.pages + 2)
        owner: list[set[int]] = [set() for _ in range(m.pages + 2)]
        for first, last, idx in spans:
            for n in range(first, last + 1):
                count[n] += 1
                owner[n].add(idx)
        missing = [n for n in range(1 + EDGE_SLACK, m.pages + 1 - EDGE_SLACK) if count[n] == 0]
        if missing:
            problems.append(f"{m.key} ({m.title}): pages {_ranges(missing)} are in no lesson and not skipped")
        # A page shared by two lessons in a row (a section ends mid-page) is fine; anything
        # else in two lessons is not. A skipped page may also be in a lesson.
        twice = []
        shared: dict[tuple[int, int], list[int]] = {}
        for n in range(1, m.pages + 1):
            mine = owner[n] - {-1}
            if len(mine) > 2 or (len(mine) == 2 and max(mine) - min(mine) != 1):
                twice.append(n)
            elif len(mine) == 2:
                shared.setdefault((min(mine), max(mine)), []).append(n)
        twice += [n for pages in shared.values() if len(pages) > 1 for n in pages]  # one boundary page at most
        twice.sort()
        if twice:
            problems.append(f"{m.key} ({m.title}): pages {_ranges(twice)} are in more than one lesson")
    lo, hi = 0.5 * target, 1.6 * target
    for i, lesson in enumerate(lessons):
        whole_only = all(first is None for _, first, _ in lesson.parts)
        if lesson.minutes > hi and not (whole_only and len(lesson.parts) == 1):
            problems.append(f'lesson {i + 1} "{lesson.title}" takes about {lesson.minutes} min: split it')
        elif lesson.minutes < lo and i < len(lessons) - 1 and not whole_only:
            problems.append(f'lesson {i + 1} "{lesson.title}" takes only about {lesson.minutes} min: join it')
    stages = [str(s).strip()[:120] for s in answer.get("stages") or [] if str(s).strip()]
    return lessons, problems, stages


def _ranges(pages: list[int]) -> str:
    out, start = [], None
    for i, n in enumerate(pages):
        if start is None:
            start = n
        if i == len(pages) - 1 or pages[i + 1] != n + 1:
            out.append(f"{start}-{n}" if n != start else str(n))
            start = None
    return ", ".join(out[:12]) + (" ..." if len(out) > 12 else "")


# ------------------------------------------------------------------ the cut by rules


def by_rules(mats: list[Material], target: int) -> list[Lesson]:
    """Without the Coach: whole small files together, long files cut at outline entries (or
    page breaks) as near to the target length as possible."""
    out: list[Lesson] = []
    pending: list[Material] = []

    def flush() -> None:
        if pending:
            title = pending[0].title if len(pending) == 1 else f"{pending[0].title} …"
            out.append(
                Lesson(title, 1, [], [(m.file_id, None, None) for m in pending], round(sum(m.total for m in pending)))
            )
            pending.clear()

    for m in mats:
        if not m.pages or m.total <= 1.3 * target:
            if pending and sum(x.total for x in pending) + m.total > 1.3 * target:
                flush()
            if m.pages:
                flush()
                out.append(Lesson(m.title, 1, [], [(m.file_id, 1, m.pages)], round(m.total)))
            else:
                pending.append(m)
            continue
        flush()
        starts = sorted({p for _, _, p in m.outline if 1 < p <= m.pages})
        first, acc = 1, 0.0
        for n in range(1, m.pages + 1):
            acc += m.minutes[n - 1]
            if n < m.pages:
                at_break = (n + 1) in starts or not starts
                if not at_break and acc < 1.5 * target:
                    continue
                if at_break:
                    # Cut here unless the next section still fits into this lesson.
                    nxt = next((p for p in starts if p > n + 1), m.pages + 1)
                    rest = m.span(n + 1, nxt - 1) if starts else m.minutes[n]
                    if acc < 0.5 * target or (acc < target and acc + rest <= 1.3 * target):
                        continue
            inside = [t for _, t, p in m.outline if first <= p <= n]
            title = inside[0] if inside else next((t for _, t, p in reversed(m.outline) if p <= first), m.title)
            out.append(Lesson(title[:160], 1, [], [(m.file_id, first, n)], round(acc)))
            first, acc = n + 1, 0.0
    flush()
    # The last piece of a file may be tiny: join it to the one before when they are the same file.
    merged: list[Lesson] = []
    for lesson in out:
        prev = merged[-1] if merged else None
        if (
            prev is not None
            and lesson.minutes < 0.3 * target
            and prev.parts[-1][0] == lesson.parts[0][0]
            and prev.parts[-1][2] is not None
            and lesson.parts[0][1] == prev.parts[-1][2] + 1
        ):
            fid, first, _ = prev.parts[-1]
            prev.parts[-1] = (fid, first, lesson.parts[0][2])
            prev.minutes += lesson.minutes
            continue
        merged.append(lesson)
    return merged


# ------------------------------------------------------------------ planning


def ask_coach(
    coach: ChatBackend,
    name: str,
    goal: str,
    planned_stages: list[str],
    mats: list[Material],
    target: int,
    language: str,
) -> tuple[list[Lesson], list[str], list[str]]:
    """The Coach's cut, checked; problems go back to it once. Returns lessons, problems, stages."""
    sections = [
        ("Course", f"{name}\nGoal: {goal}"),
        ("Stages already planned", "\n".join(f"- {x}" for x in planned_stages) or "(none)"),
        ("Material in study order", "\n\n".join(describe(m) for m in mats)),
    ]
    _, block = data_block(sections)
    talk = f"{prompts.coach('lessons', language=language, minutes=str(target))}\n\n{block}\n"
    lessons: list[Lesson] = []
    problems: list[str] = []
    stages: list[str] = []
    for attempt in range(2):
        try:
            result = coach.complete(talk, SCHEMA)
            answer = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
        except Exception as err:  # noqa: BLE001 - the caller cuts by rules instead; said in the result
            return [], [f"{type(err).__name__}: {err}"[:300]], []
        lessons, problems, stages = check(answer, mats, target)
        if lessons and not problems:
            break
        if attempt == 0:
            talk += "\n\n## Your previous answer had these problems; answer again, fixed\n\n"
            talk += "\n".join(f"- {p}" for p in problems[:40])
    return lessons, problems, stages


def plan(
    conn: sqlite3.Connection,
    course_id: int,
    coach: ChatBackend | None,
    language: str,
) -> dict[str, Any]:
    """Cut the course into lessons and store them. Returns how it went."""
    mats = materials(conn, course_id)
    target = int(params.get(conn, "lesson.minutes"))
    if not mats:
        return {"lessons": 0, "by": "none", "problems": []}
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    plan_row = conn.execute("SELECT plan FROM course_plan WHERE course_id = ?", (course_id,)).fetchone()
    course_plan = json.loads(plan_row["plan"]) if plan_row else {}
    lessons: list[Lesson] = []
    stages: list[str] = []
    problems: list[str] = []
    by = "cut"
    if coach is not None:
        goal = course["goal"] or course_plan.get("goal", "")
        planned_stages = [str(x.get("title", "")) for x in course_plan.get("stages", [])]
        lessons, problems, stages = ask_coach(coach, course["name"], goal, planned_stages, mats, target, language)
        if lessons and not problems:
            by = "coach"
    if by != "coach":
        lessons, stages, by = by_rules(mats, target), [], "cut"
    made = store(conn, course_id, lessons, stages, by)
    # job_mark holds a time elsewhere; here it holds what the cut was made from.
    conn.execute(
        "INSERT INTO job_mark (key, fired_at) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET fired_at = excluded.fired_at",
        (f"lessons:{course_id}", signature(conn, course_id)),
    )
    record_event(conn, "lessons_planned", "course", course_id, lessons=made, by=by)
    return {"lessons": made, "by": by, "problems": problems[:20]}


def signature(conn: sqlite3.Connection, course_id: int) -> str:
    """What the lessons were cut from: the learnable files and their contents."""
    import hashlib

    rows = conn.execute(
        "SELECT id, content_hash FROM course_file WHERE course_id = ? AND path IS NOT NULL AND category = 'slides' "
        "AND text_chars > 0 ORDER BY id",
        (course_id,),
    ).fetchall()
    return hashlib.sha256(json.dumps([[r[0], r[1]] for r in rows]).encode()).hexdigest()


def cut_if_changed(conn: sqlite3.Connection, course_id: int, coach: ChatBackend | None, language: str) -> bool:
    """Cut again only when the material changed since the last cut (Canvas courses too,
    REQUIREMENTS §4.15). True when it cut."""
    now = signature(conn, course_id)
    row = conn.execute("SELECT fired_at FROM job_mark WHERE key = ?", (f"lessons:{course_id}",)).fetchone()
    if row is not None and row[0] == now:
        return False
    plan(conn, course_id, coach, language)
    return True


def store(conn: sqlite3.Connection, course_id: int, lessons: list[Lesson], stages: list[str], by: str) -> int:
    """Replace the lessons the student has not edited. A lesson with the same pages as before
    keeps its brief and whether it was done."""
    now = utcnow()
    kept: dict[str, sqlite3.Row] = {}
    for u in conn.execute("SELECT * FROM learning_unit WHERE course_id = ? AND user_edited = 0", (course_id,)):
        kept[_signature(conn, int(u["id"]))] = u
    edited = {
        (int(r["course_file_id"]), r["page_from"], r["page_to"])
        for r in conn.execute(
            "SELECT p.* FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id WHERE u.course_id = ? AND "
            "u.user_edited = 1",
            (course_id,),
        )
    }
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "DELETE FROM unit_part WHERE unit_id IN (SELECT id FROM learning_unit WHERE course_id = ? AND "
            "user_edited = 0)",
            (course_id,),
        )
        conn.execute("DELETE FROM learning_unit WHERE course_id = ? AND user_edited = 0", (course_id,))
        position = int(
            conn.execute(
                "SELECT COALESCE(MAX(position), 0) FROM learning_unit WHERE course_id = ?", (course_id,)
            ).fetchone()[0]
        )
        made = 0
        for lesson in lessons:
            parts = [p for p in lesson.parts if p not in edited]
            if not parts:
                continue
            position += 1
            sig = json.dumps(parts)
            before = kept.get(sig)
            stage = min(lesson.stage, len(stages)) if stages else lesson.stage
            uid = conn.execute(
                "INSERT INTO learning_unit (course_id, title, position, user_edited, created_at, updated_at, minutes, "
                "goals, stage, stage_title, brief, planned_by, done_at) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    course_id,
                    lesson.title,
                    position,
                    now,
                    now,
                    lesson.minutes,
                    json.dumps(lesson.goals, ensure_ascii=False),
                    stage,
                    stages[stage - 1] if stages and 0 < stage <= len(stages) else "",
                    before["brief"] if before is not None else "",
                    by,
                    before["done_at"] if before is not None else None,
                ),
            ).lastrowid
            for i, (fid, first, last) in enumerate(parts):
                conn.execute(
                    "INSERT INTO unit_part (unit_id, course_file_id, page_from, page_to, position) VALUES (?, ?, ?, "
                    "?, ?)",
                    (uid, fid, first, last, i),
                )
            made += 1
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return made


def _signature(conn: sqlite3.Connection, unit_id: int) -> str:
    parts = [
        (int(r["course_file_id"]), r["page_from"], r["page_to"])
        for r in conn.execute("SELECT * FROM unit_part WHERE unit_id = ? ORDER BY position", (unit_id,))
    ]
    return json.dumps(parts)


def planned(conn: sqlite3.Connection, course_id: int) -> bool:
    """Whether the course is in lessons (so the usual unit proposal leaves it alone)."""
    return (
        conn.execute(
            "SELECT 1 FROM learning_unit WHERE course_id = ? AND planned_by IN ('coach', 'cut') LIMIT 1",
            (course_id,),
        ).fetchone()
        is not None
    )


# ------------------------------------------------------------------ one lesson


BRIEF_CHARS = 24_000  # of the lesson's text given to the Coach for its brief


def lesson_text(conn: sqlite3.Connection, unit_id: int, limit: int = BRIEF_CHARS) -> str:
    unit = conn.execute("SELECT * FROM learning_unit WHERE id = ?", (unit_id,)).fetchone()
    course = conn.execute("SELECT * FROM course WHERE id = ?", (unit["course_id"],)).fetchone()
    cdir = Path(course["dir"])
    chunks = []
    for p in conn.execute(
        "SELECT p.*, f.title FROM unit_part p JOIN course_file f ON f.id = p.course_file_id WHERE p.unit_id = ? "
        "ORDER BY p.position",
        (unit_id,),
    ):
        fid = int(p["course_file_id"])
        body = page_text(cdir, fid, p["page_from"], p["page_to"]) if p["page_from"] else text_of(cdir, fid)
        chunks.append(f"### {p['title']}\n\n{body}")
    return "\n\n".join(chunks)[:limit]


def write_brief(conn: sqlite3.Connection, unit_id: int, coach: ChatBackend, language: str) -> str:
    """The page before a lesson: what it is about, how it connects to the ones before, what
    matters and where people go wrong (coach/brief.md)."""
    unit = conn.execute("SELECT * FROM learning_unit WHERE id = ?", (unit_id,)).fetchone()
    if unit is None:
        raise LookupError(f"lesson {unit_id}")
    before = [
        r["title"]
        for r in conn.execute(
            "SELECT title FROM learning_unit WHERE course_id = ? AND position < ? ORDER BY position DESC LIMIT 5",
            (unit["course_id"], unit["position"]),
        )
    ]
    sections = [
        ("Lesson", f"{unit['title']}\nGoals:\n" + "\n".join(f"- {g}" for g in json.loads(unit["goals"] or "[]"))),
        ("Lessons just before", "\n".join(f"- {t}" for t in reversed(before)) or "(this is the first)"),
        ("Material of the lesson", lesson_text(conn, unit_id)),
    ]
    _, block = data_block(sections)
    result = coach.complete(
        f"{prompts.coach('brief', language=language, minutes=str(unit['minutes'] or ''))}\n\n{block}\n"
    )
    text = str(result.text or "").strip()
    if not text:
        raise ValueError("the brief came back empty")
    conn.execute("UPDATE learning_unit SET brief = ?, updated_at = ? WHERE id = ?", (text[:12_000], utcnow(), unit_id))
    record_event(conn, "lesson_brief", "course", int(unit["course_id"]), unit=unit_id)
    return text


def mark_done(conn: sqlite3.Connection, unit_id: int, done: bool = True) -> None:
    conn.execute("UPDATE learning_unit SET done_at = ? WHERE id = ?", (utcnow() if done else None, unit_id))


def next_lesson(conn: sqlite3.Connection, course_id: int) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM learning_unit WHERE course_id = ? AND done_at IS NULL ORDER BY position, id LIMIT 1",
        (course_id,),
    ).fetchone()
    return row
