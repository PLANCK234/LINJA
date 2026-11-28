"""Cutting material into lessons (REQUIREMENTS §4.15 拆成一节一节的课, ARCHITECTURE §7).

Four steps, the program checking each (2026-11-27: a 267-page scanned book had become four
lessons, because nothing of it had been read and every page counted half a minute):

1. Only pages with their text are cut; a scan still being read is cut up to its first unread page.
2. The structure: bookmarks, the Coach's chapters checked against the pages, or headings
   (structure.py).
3. Minutes per page by the kind of material and its difficulty, within limits (structure.py).
4. Material worth more than ``STAGED`` lessons is first divided into stages and then cut stage by
   stage; less is cut at once. Every answer is checked (pages, coverage, length, section starts,
   titles, goals); problems go back to the Coach twice, and what is still wrong is cut by rules
   from the same structure and minutes.

Pages: a PDF's pages, a PPTX's slides. Other files (Markdown, Word, code) are one piece each.
Their text is cached per page in the course's working folder (``_course/pages/<file>.json``).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from linja import params, prompts
from linja.backends import ChatBackend
from linja.core.db import record_event, utcnow
from linja.library.sync import text_of
from linja.packs.loader import data_block
from linja.selfcourse import structure

log = logging.getLogger(__name__)

MAX_PAGES = 2000
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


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
    """Minutes for a piece that has no pages (Markdown, Word, code), from its words."""
    cjk = len(_CJK.findall(text))
    latin = len(text) - cjk
    return cjk / structure.CJK_PER_MIN + latin / structure.OTHER_PER_MIN


def outline(path: Path, depth: int = 3) -> list[tuple[int, str, int]]:
    """A PDF's bookmarks to ``depth`` levels: (level, title, first page), in page order."""
    return [(e.level, e.title, e.page) for e in structure.bookmarks(path, depth)]


# ------------------------------------------------------------------ the material


@dataclass
class Material:
    """A file, or the pages ``lo``..``hi`` of it, as the cut sees it."""

    key: str  # "f<id>"
    file_id: int
    title: str
    pages: int  # 0: one piece, not paged
    minutes: list[float]  # per page; one entry for a piece
    outline: list[tuple[int, str, int]] = field(default_factory=list)  # (level, title, first page)
    kind: str = "other"
    source: str = "none"  # where the outline came from (structure.Survey.source)
    lo: int = 1
    hi: int = 0  # 0: the last page
    heads: list[str] = field(default_factory=list)  # the first words of each page

    def __post_init__(self) -> None:
        if self.pages and not self.hi:
            self.hi = self.pages

    @property
    def total(self) -> float:
        if not self.pages:
            return sum(self.minutes)
        return self.span(self.lo, self.hi)

    @property
    def whole(self) -> bool:
        return (self.lo, self.hi) == (1, self.pages)

    def span(self, first: int, last: int) -> float:
        if not self.pages:
            return sum(self.minutes)
        return sum(self.minutes[first - 1 : last])

    def window(self, lo: int, hi: int) -> Material:
        return replace(self, lo=lo, hi=hi)

    def starts(self) -> list[int]:
        """First pages of the sections inside this part."""
        return sorted({p for _, _, p in self.outline if self.lo <= p <= self.hi})

    def section_at(self, page: int) -> tuple[str, int, int]:
        """The deepest section holding ``page``: its title, first and last page (within this part)."""
        title, first, level = self.title, self.lo, 0
        for lv, t, p in self.outline:
            if self.lo <= p <= page and (p > first or lv >= level):
                title, first, level = t, p, lv
        nxt = next((p for p in self.starts() if p > page), self.hi + 1)
        return title, first, nxt - 1


@dataclass
class Reading:
    """How much of a file has its text."""

    ready: int  # pages from the start with their text known
    unknown: set[int]  # pages that will not be read (they failed, or reading stopped for good)
    unread: set[int]  # pages still to be read (now, or when they are needed)
    known: set[int]  # pages read, or with their text from the start
    pictures: int = 0  # pages that are pictures to be read by the AI

    @property
    def left(self) -> int:
        return len(self.unread)


def _reading(cdir: Path, row: sqlite3.Row, pages: list[str]) -> Reading:
    from linja.selfcourse import scanread
    from linja.workspace import scans

    st = scanread.state(cdir, int(row["id"]))
    if st.get("hash") != row["content_hash"]:
        st = {}
    pictures = [int(n) for n in st.get("pictures") or []]
    if not pictures and scans.is_scan(pages) and Path(str(row["path"])).suffix.lower() == ".pdf":
        pictures = scans.needs_reading(pages)  # a scan not started yet
    read = {int(n) for n in st.get("read") or []}
    failed = {int(n) for n in st.get("failed") or {}}
    retry = scanread.will_retry(st)
    if retry:
        failed = set()  # a better way to picture them is here: they are read again, not given up
    waiting = [n for n in pictures if n not in read and n not in failed]
    known = {n for n in range(1, len(pages) + 1) if n not in set(pictures) or n in read}
    # Reading that will not go on by itself (finished, or stopped for a reason the student has to
    # change, no AI among them): those pages are cut by their length alone. A long scan read by
    # priority is finished with pages left for when they are needed: those are still to be read.
    later = {int(n) for n in st.get("later") or []}
    if not retry and (st.get("finished") or st.get("stopped") in (scanread.FINAL | {"no_ai"})):
        if later:
            return Reading(len(pages), failed | (set(waiting) - later), set(waiting) & later, known, len(pictures))
        return Reading(len(pages), failed | set(waiting), set(), known, len(pictures))
    if waiting:
        return Reading(min(waiting) - 1, failed, set(waiting), known, len(pictures))
    return Reading(len(pages), failed, set(), known, len(pictures))


def gather(
    conn: sqlite3.Connection, course_id: int, coach: ChatBackend | None = None, language: str = "English"
) -> tuple[list[Material], list[dict[str, Any]]]:
    """What there is to cut, in Main's study order, and the files whose pages are still being read
    ({"title", "pages"} waiting)."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    cdir = Path(course["dir"])
    order: list[tuple[sqlite3.Row, list[str], set[int]]] = []
    paged: list[structure.Paged] = []
    waiting: list[dict[str, Any]] = []
    for r in conn.execute(
        "SELECT * FROM course_file WHERE course_id = ? AND path IS NOT NULL AND category = 'slides' "
        "AND (text_chars > 0 OR lower(path) LIKE '%.pdf') ORDER BY COALESCE(learn_order, 9999), title, id",
        (course_id,),
    ):
        fid = int(r["id"])
        pages = pages_of(cdir, fid)
        if not pages and Path(r["path"]).suffix.lower() in (".pdf", ".pptx") and Path(r["path"]).is_file():
            # A Canvas deck has no page cache yet (only folders of one's own are read page by page).
            cache_pages(cdir, fid, Path(r["path"]))
            pages = pages_of(cdir, fid)
        if not pages:
            if int(r["text_chars"] or 0) > 0:
                order.append((r, [], set()))
            continue
        got = _reading(cdir, r, pages)
        if got.ready:
            order.append((r, pages, got))
            # A scan read page by page is not asked about until it is read; a long one read by
            # priority is, once its front is read (its answer does not go stale as it is read).
            ask = not got.unread or got.pictures > PRIORITY_FROM
            paged.append(structure.Paged(f"f{fid}", fid, r["title"], Path(r["path"]), pages, got.ready, got.known, ask))
        elif got.left:
            waiting.append({"title": r["title"], "pages": got.left, "whole": False})
    surveys = structure.survey(cdir, paged, coach, str(course["name"]), language)
    out: list[Material] = []
    for r, pages, got in order:
        fid = int(r["id"])
        if not pages:
            out.append(
                Material(f"f{fid}", fid, r["title"], 0, [max(1.0, minutes_for(text_of(cdir, fid)))], kind="notes")
            )
            continue
        s = surveys[fid]
        # A structure that holds for the pages not read yet lets the whole file be cut now: those
        # pages are counted like the body read so far (REQUIREMENTS §4.15 先读目录再按重点读).
        whole = s.whole and bool(got.unread)
        if got.left:
            waiting.append({"title": r["title"], "pages": got.left, "whole": whole})
        first_entry = min((e.page for e in s.entries), default=1)
        out.append(
            Material(
                f"f{fid}",
                fid,
                r["title"],
                len(pages),
                structure.page_minutes(pages, s.kind, s.pace, got.unknown, got.unread if whole else None, first_entry),
                [(e.level, e.title, e.page) for e in s.entries],
                s.kind,
                s.source,
                1,
                len(pages) if whole else got.ready,
                [" ".join(p.split())[: structure.HEAD_CHARS] for p in pages],
            )
        )
    return out, waiting


def materials(conn: sqlite3.Connection, course_id: int) -> list[Material]:
    """What there is to cut, by the program's own judgement (no Coach)."""
    return gather(conn, course_id)[0]


HEADS_UP_TO = 160  # pages: a part this long shows the Coach the first words of every page
PRIORITY_FROM = 60  # picture pages above which a scan is read by priority (scanread.reading_order)
WEIGHTS = ("core", "normal", "minor")
MOST_MINOR = 0.5  # of the course's minutes; more minor than that and none is


def describe(m: Material, heads: bool = False, max_level: int | None = None) -> str:
    """One file (or part of one) for the Coach: kind, pages, minutes, the sections with the minutes
    of each, and the first words of each page when asked."""
    if not m.pages:
        return f"{m.key}: {m.title} (one piece, about {round(m.total)} min)"
    part = "" if m.whole else f"; this part is pages {m.lo}-{m.hi}"
    lines = [f"{m.key}: {m.title} ({m.kind}, {m.pages} pages{part}, about {round(m.total)} min)"]
    entries = [(lv, t, p) for lv, t, p in m.outline if m.lo <= p <= m.hi and (max_level is None or lv <= max_level)][
        :400
    ]
    if entries and entries[0][2] > m.lo:
        end = entries[0][2] - 1
        lines.append(f"  - p. {m.lo}-{end}: (before the first section) (~{round(m.span(m.lo, end))} min)")
    for i, (level, title, page) in enumerate(entries):
        nxt = next((p for lv, _, p in entries[i + 1 :] if lv <= level), m.hi + 1)
        end = max(page, nxt - 1)
        lines.append(f"{'  ' * level}- p. {page}-{end}: {title[:120]} (~{round(m.span(page, end))} min)")
    if not entries:
        # No sections: the pages in blocks of ten, so the Coach can still cut by length.
        for start in range(m.lo, m.hi + 1, 10):
            end = min(m.hi, start + 9)
            lines.append(f"  - p. {start}-{end} (~{round(m.span(start, end))} min)")
    if heads and m.heads and m.hi - m.lo < HEADS_UP_TO:
        # With sections, the pages around where each begins are enough to cut at a section start;
        # without, every page (2026-11-28: the Coach's input is kept small).
        starts = {p for _, _, p in entries}
        shown = [
            n for n in range(m.lo, m.hi + 1) if m.heads[n - 1] and (not starts or any(abs(n - p) <= 1 for p in starts))
        ]
        if shown:
            lines.append(
                "  First words of the pages around each section start:" if starts else "  First words of each page:"
            )
            lines += [f"  [p. {n}] {m.heads[n - 1]}" for n in shown]
    return "\n".join(lines)


# ------------------------------------------------------------------ the Coach's cut

_PARTS: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["file", "from", "to"],
        "properties": {"file": {"type": "string"}, "from": {"type": "integer"}, "to": {"type": "integer"}},
    },
}
_SKIP: dict[str, Any] = {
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
}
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
                "required": ["title", "stage", "goals", "weight", "parts"],
                "properties": {
                    "title": {"type": "string"},
                    "stage": {"type": "integer"},
                    "goals": {"type": "array", "items": {"type": "string"}},
                    "weight": {"type": "string", "enum": list(WEIGHTS)},
                    "parts": _PARTS,
                },
            },
        },
        "skip": _SKIP,
    },
}
STAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["stages", "skip"],
    "properties": {
        "stages": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "lessons", "parts"],
                "properties": {"title": {"type": "string"}, "lessons": {"type": "integer"}, "parts": _PARTS},
            },
        },
        "skip": _SKIP,
    },
}


@dataclass
class Lesson:
    title: str
    stage: int
    goals: list[str]
    parts: list[tuple[int, int | None, int | None]]  # file id, first, last page (None: the whole)
    minutes: int = 0
    by: str = ""  # "coach" or "cut"; "" takes the cut's
    weight: str = "normal"  # for the course's goal: core, normal, minor (REQUIREMENTS §4.15 分轻重)


@dataclass
class Skipped:
    title: str
    first: int
    last: int
    why: str


EDGE_SLACK = 2  # cover pages and blank pages at either end of a file may go unmentioned
SHORTEST, LONGEST = 0.6, 1.4  # of the target, for a lesson
MOST_SKIPPED = 0.2  # of a file's pages in one part
STAGED = 10  # lessons' worth of material above which stages are planned first
SMALLEST_STAGE = 2  # lessons' worth; a smaller stage joins its neighbour
TRIES = 3  # the Coach's first answer and two more with the problems listed
GOALS = (2, 4)
_NUMBERED = re.compile(
    r"\s*(?:[（(]\s*(?:[一二三四五六七八九十百上中下]+|\d+)\s*[)）]"  # noqa: RUF001 - Chinese brackets
    r"|[-–—:：·,，]?\s*(?:part|lesson|section|unit|piece)\s*\d+"  # noqa: RUF001
    r"|[-–—:：·,，]?\s*第\s*[\d一二三四五六七八九十]+\s*(?:部分|节课|部|课))\s*$",  # noqa: RUF001
    re.IGNORECASE,
)


def _windows(mats: list[Material]) -> dict[str, list[Material]]:
    out: dict[str, list[Material]] = {}
    for m in mats:
        out.setdefault(m.key, []).append(m)
    return out


def _within(windows: list[Material], first: int, last: int) -> Material | None:
    return next((m for m in windows if m.lo <= first <= last <= m.hi), None)


def _parts(
    raw: list[Any], by_key: dict[str, list[Material]], where: str, problems: list[str]
) -> list[tuple[Material, int | None, int | None]]:
    out: list[tuple[Material, int | None, int | None]] = []
    for p in raw or []:
        windows = by_key.get(str(p.get("file")))
        if not windows:
            problems.append(f"{where}: no file {p.get('file')}")
            continue
        m = windows[0]
        if not m.pages:
            out.append((m, None, None))
            continue
        first, last = int(p.get("from") or 0), int(p.get("to") or 0)
        w = _within(windows, first, last)
        if w is None:
            allowed = ", ".join(f"{x.lo}-{x.hi}" for x in windows)
            problems.append(f"{where}: pages {first}-{last} are not in {m.key} (pages {allowed})")
            continue
        out.append((w, first, last))
    return out


def _coverage(
    mats: list[Material],
    used: dict[tuple[str, int], list[tuple[int, int, int]]],
    problems: list[str],
    condense: bool = False,
) -> None:
    """Every page of every part in exactly one lesson or skipped; neighbours may share one page."""
    for m in mats:
        spans = used.get((m.key, m.lo), [])
        if not m.pages:
            if not spans:
                problems.append(f"{m.key} ({m.title}) is in no lesson and not skipped")
            continue
        count: dict[int, int] = {}
        owner: dict[int, set[int]] = {}
        for first, last, idx in spans:
            for n in range(first, last + 1):
                count[n] = count.get(n, 0) + 1
                owner.setdefault(n, set()).add(idx)
        start = m.lo + (EDGE_SLACK if m.lo == 1 else 0)
        end = m.hi - (EDGE_SLACK if m.hi == m.pages else 0)
        missing = [n for n in range(start, end + 1) if not count.get(n)]
        if missing:
            problems.append(f"{m.key} ({m.title}): pages {_ranges(missing)} are in no lesson and not skipped")
        twice: list[int] = []
        shared: dict[tuple[int, int], list[int]] = {}
        for n in range(m.lo, m.hi + 1):
            mine = owner.get(n, set()) - {-1}
            if len(mine) > 2 or (len(mine) == 2 and max(mine) - min(mine) != 1):
                twice.append(n)
            elif len(mine) == 2:
                shared.setdefault((min(mine), max(mine)), []).append(n)
        twice += [n for pages in shared.values() if len(pages) > 1 for n in pages]  # one boundary page at most
        if twice:
            problems.append(f"{m.key} ({m.title}): pages {_ranges(sorted(twice))} are in more than one lesson")
        skipped = {n for n in range(m.lo, m.hi + 1) if owner.get(n) == {-1}}
        size = m.hi - m.lo + 1
        if size >= 10 and len(skipped) > MOST_SKIPPED * size and not condense:
            problems.append(
                f"{m.key} ({m.title}): {len(skipped)} of its {size} pages are skipped; skip only front matter, "
                "contents, index, bibliography or a duplicate, and put the rest into lessons"
            )


def _skips(
    raw: list[Any], by_key: dict[str, list[Material]], used: dict[tuple[str, int], list[tuple[int, int, int]]]
) -> list[Skipped]:
    out: list[Skipped] = []
    for s in raw or []:
        windows = by_key.get(str(s.get("file")))
        if not windows:
            continue
        m = windows[0]
        if not m.pages:
            used.setdefault((m.key, m.lo), []).append((0, 0, -1))
            out.append(Skipped(m.title, 0, 0, str(s.get("why") or "")[:200]))
            continue
        first, last = int(s.get("from") or 0), int(s.get("to") or 0)
        w = _within(windows, first, last)
        if w is not None:
            used.setdefault((w.key, w.lo), []).append((first, last, -1))
            out.append(Skipped(m.title, first, last, str(s.get("why") or "")[:200]))
    return out


def check(answer: dict[str, Any], mats: list[Material], target: int) -> tuple[list[Lesson], list[str], list[str]]:
    """The lessons in the answer, the problems with them, and the stage titles."""
    lessons, problems, stages, _ = _check(answer, mats, target)
    return lessons, problems, stages


def _check(
    answer: dict[str, Any], mats: list[Material], target: int, most: int | None = None
) -> tuple[list[Lesson], list[str], list[str], list[Skipped]]:
    """``most``: at most this many lessons (a course of one's own, REQUIREMENTS §4.15 最多 20 节); when
    the material is worth more, the Coach keeps what matters most and skips the rest."""
    whole = sum(m.total for m in mats)
    condense = most is not None and whole > most * target
    by_key = _windows(mats)
    problems: list[str] = []
    made: list[tuple[Lesson, list[tuple[Material, int | None, int | None]]]] = []
    used: dict[tuple[str, int], list[tuple[int, int, int]]] = {}
    for i, raw in enumerate(answer.get("lessons") or []):
        title = str(raw.get("title") or "").strip()[:160]
        where = f'lesson {i + 1} "{title}"'
        parts = _parts(raw.get("parts") or [], by_key, where, problems)
        if not parts:
            problems.append(f"{where}: no valid parts")
            continue
        for m, first, last in parts:
            used.setdefault((m.key, m.lo), []).append((first or 0, last or 0, len(made)))
        goals = [str(g).strip()[:200] for g in raw.get("goals") or [] if str(g).strip()]
        lesson = Lesson(
            title or f"Lesson {i + 1}",
            max(1, int(raw.get("stage") or 1)),
            goals[: GOALS[1]],
            [(m.file_id, first, last) for m, first, last in parts],
            round(sum(m.span(first, last) if first is not None else m.total for m, first, last in parts)),
            weight=str(raw.get("weight")) if raw.get("weight") in WEIGHTS else "normal",
        )
        made.append((lesson, parts))
        if not title:
            problems.append(f"lesson {i + 1}: give it a title")
        if len(goals) < GOALS[0]:
            problems.append(f"{where}: give {GOALS[0]} to {GOALS[1]} goals")
    skipped = _skips(answer.get("skip") or [], by_key, used)
    _coverage(mats, used, problems, condense)
    if most is not None and len(made) > most:
        problems.append(
            f"{len(made)} lessons: at most {most}. Keep what matters most for the goal and skip the rest "
            "(say why in skip)"
            if condense
            else f"{len(made)} lessons: at most {most}; join neighbours"
        )
    if condense and most is not None:
        kept = sum(lesson.minutes for lesson, _ in made)
        least = SHORTEST * min(whole, most * target)
        if kept < least:
            problems.append(
                f"the lessons keep only about {round(kept)} min of {round(whole)}: keep at least {round(least)} "
                f"min, in up to {most} lessons"
            )
    skip_ends = {(s.title, s.last) for s in skipped}
    lo, hi = SHORTEST * target, LONGEST * target
    for i, (lesson, parts) in enumerate(made):
        where = f'lesson {i + 1} "{lesson.title}"'
        whole_only = all(first is None for _, first, _ in parts)
        if lesson.minutes > hi and not (whole_only and len(parts) == 1):
            problems.append(f"{where} takes about {lesson.minutes} min: split it (at most {round(hi)})")
        elif lesson.minutes < lo and i < len(made) - 1 and not whole_only:
            problems.append(
                f"{where} takes only about {lesson.minutes} min: join it with a neighbour (at least {round(lo)})"
            )
        for m, first, _ in parts:
            if first is None or not m.starts():
                continue
            if first <= m.lo + (EDGE_SLACK if m.lo == 1 else 0) or (m.title, first - 1) in skip_ends:
                continue
            if any(abs(first - s) <= 1 for s in m.starts()):
                continue
            section, s0, s1 = m.section_at(first)
            if m.span(s0, s1) > hi:
                continue  # a section too long for one lesson may be cut between its pages
            problems.append(
                f'{where} starts on p. {first}, inside the section "{section[:80]}" (p. {s0}-{s1}): '
                "start at the beginning of a section"
            )
    _title_problems([lesson for lesson, _ in made], [parts for _, parts in made], problems)
    stages = [str(s).strip()[:120] for s in answer.get("stages") or [] if str(s).strip()]
    return [lesson for lesson, _ in made], problems, stages, skipped


def _title_problems(
    lessons: list[Lesson], parts: list[list[tuple[Material, int | None, int | None]]], problems: list[str]
) -> None:
    """Titles say what a lesson teaches: not numbered pieces of one name, not the file's name."""
    seen: dict[str, int] = {}
    bases: dict[str, list[int]] = {}
    for i, lesson in enumerate(lessons):
        key = structure._norm(lesson.title)
        if key in seen:
            problems.append(f'lessons {seen[key] + 1} and {i + 1} have the same title "{lesson.title}"')
        seen.setdefault(key, i)
        if _NUMBERED.search(lesson.title):
            bases.setdefault(structure._norm(_NUMBERED.sub("", lesson.title)), []).append(i)
        for m, _, _ in parts[i]:
            if m.starts() and key == structure._norm(Path(m.title).stem):
                problems.append(
                    f'lesson {i + 1} is titled with the file\'s name "{lesson.title}": use the title of its section'
                )
                break
    for base, idx in bases.items():
        if len(idx) > 1 or base in {structure._norm(Path(m.title).stem) for ps in parts for m, _, _ in ps}:
            names = ", ".join(f'"{lessons[i].title}"' for i in idx[:4])
            problems.append(f"lessons {names} are numbered pieces of one name: name each after what it teaches")


def _check_stages(
    answer: dict[str, Any], mats: list[Material], most: int | None = None, target: int = 40
) -> tuple[list[tuple[str, list[Material]]], list[str], list[Skipped], list[int]]:
    """The stages, the problems with them, what is skipped, and how many lessons each stage gets."""
    by_key = _windows(mats)
    problems: list[str] = []
    stages: list[tuple[str, list[Material]]] = []
    counts: list[int] = []
    used: dict[tuple[str, int], list[tuple[int, int, int]]] = {}
    titles: set[str] = set()
    for i, raw in enumerate(answer.get("stages") or []):
        title = str(raw.get("title") or "").strip()[:120]
        where = f'stage {i + 1} "{title}"'
        parts = _parts(raw.get("parts") or [], by_key, where, problems)
        if not title:
            problems.append(f"stage {i + 1}: give it a title")
        elif structure._norm(title) in titles:
            problems.append(f"{where}: another stage has the same title")
        titles.add(structure._norm(title))
        if not parts:
            problems.append(f"{where}: no valid parts")
            continue
        for m, first, last in parts:
            used.setdefault((m.key, m.lo), []).append((first or 0, last or 0, len(stages)))
        windows = [m if first is None else m.window(first, last or first) for m, first, last in parts]
        stages.append((title or f"Stage {i + 1}", windows))
        counts.append(max(1, int(raw.get("lessons") or 1)))
    if most is not None and sum(counts) > most:
        problems.append(f"the stages have {sum(counts)} lessons in all: at most {most}")
    condense = most is not None and sum(m.total for m in mats) > most * target
    skipped = _skips(answer.get("skip") or [], by_key, used)
    # Stages may not share pages at all; reuse the lesson rule with neighbours far apart.
    for key, spans in used.items():
        used[key] = [(a, b, 2 * idx if idx >= 0 else idx) for a, b, idx in spans]
    _coverage(mats, used, problems, condense)
    return stages, problems, skipped, counts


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


def _cut_part(m: Material, target: int) -> list[Lesson]:
    """One paged part cut at section starts near the target length; a section too long for one
    lesson is cut between its pages."""
    starts = set(m.starts())
    hi = LONGEST * target
    out: list[Lesson] = []
    first, acc = m.lo, 0.0
    for n in range(m.lo, m.hi + 1):
        acc += m.minutes[n - 1]
        if n == m.hi:
            break
        cut = False
        if starts and (n + 1) in starts:
            following = next((p for p in sorted(starts) if p > n + 1), m.hi + 1)
            rest = m.span(n + 1, following - 1)
            cut = acc >= SHORTEST * target and (acc >= target or acc + rest > hi)
        elif acc >= target:
            _, s0, s1 = m.section_at(n)
            cut = not starts or m.span(s0, s1) > hi or acc >= hi
        if cut:
            out.append(Lesson(_rule_title(m, first, n), 1, [], [(m.file_id, first, n)], round(acc), "cut"))
            first, acc = n + 1, 0.0
    out.append(Lesson(_rule_title(m, first, m.hi), 1, [], [(m.file_id, first, m.hi)], round(acc), "cut"))
    if len(out) > 1 and out[-1].minutes < 0.3 * target:
        tail = out.pop()
        fid, a, _ = out[-1].parts[-1]
        out[-1].parts[-1] = (fid, a, tail.parts[0][2])
        out[-1].minutes += tail.minutes
    return out


def _rule_title(m: Material, first: int, last: int) -> str:
    inside = [t for _, t, p in m.outline if first <= p <= last]
    if inside:
        return inside[0][:160]
    section, s0, _ = m.section_at(first)
    if m.starts() and s0 >= m.lo and section != m.title:
        return f"{section[:140]} · p. {first}-{last}"
    return f"{Path(m.title).stem[:120]} · p. {first}-{last}"


def by_rules(mats: list[Material], target: int) -> list[Lesson]:
    """Without the Coach: small whole files together, long ones cut at their sections."""
    out: list[Lesson] = []
    pending: list[Material] = []

    def flush() -> None:
        if pending:
            title = Path(pending[0].title).stem if len(pending) == 1 else f"{Path(pending[0].title).stem} …"
            out.append(
                Lesson(
                    title,
                    1,
                    [],
                    [(m.file_id, None, None) for m in pending],
                    round(sum(m.total for m in pending)),
                    "cut",
                )
            )
            pending.clear()

    for m in mats:
        if not m.pages:
            if pending and sum(x.total for x in pending) + m.total > LONGEST * target:
                flush()
            pending.append(m)
            continue
        flush()
        if m.total <= LONGEST * target:
            out.append(Lesson(_rule_title(m, m.lo, m.hi) if not m.whole else Path(m.title).stem, 1, [],
                              [(m.file_id, m.lo, m.hi)], round(m.total), "cut"))  # fmt: skip
            continue
        out += _cut_part(m, target)
    flush()
    return out


def _join_to(lessons: list[Lesson], most: int) -> list[Lesson]:
    """Neighbouring lessons joined, the shortest pair first (the same stage preferred), until there
    are at most ``most``: the rules cannot tell what to leave out, so nothing is."""
    out = list(lessons)
    while len(out) > most:
        pairs = range(len(out) - 1)
        same = [i for i in pairs if out[i].stage == out[i + 1].stage]
        i = min(same or pairs, key=lambda k: out[k].minutes + out[k + 1].minutes)
        a, b = out[i], out[i + 1]
        weight = a.weight if a.weight == b.weight else "normal"
        goals = (a.goals + b.goals)[: GOALS[1]]
        out[i : i + 2] = [Lesson(a.title, a.stage, goals, a.parts + b.parts, a.minutes + b.minutes, a.by, weight)]
    return out


def rule_stages(mats: list[Material], target: int) -> list[tuple[str, list[Material]]]:
    """Stages without the Coach: a book's chapters, other files one by one; small ones joined."""
    stages: list[tuple[str, list[Material]]] = []
    for m in mats:
        chapters = [(t, p) for lv, t, p in m.outline if lv == 1 and m.lo <= p <= m.hi] if m.pages else []
        if len(chapters) >= 2:
            for i, (title, page) in enumerate(chapters):
                start = m.lo if i == 0 else page
                end = chapters[i + 1][1] - 1 if i + 1 < len(chapters) else m.hi
                stages.append((title[:120], [m.window(start, end)]))
        elif not m.pages and stages:
            stages[-1][1].append(m)
        else:
            stages.append((Path(m.title).stem[:120], [m]))
    return _join_small(stages, target)


def _join_small(stages: list[tuple[str, list[Material]]], target: int) -> list[tuple[str, list[Material]]]:
    out: list[tuple[str, list[Material]]] = []
    for title, parts in stages:
        size = sum(p.total for p in parts)
        if out and (size < SMALLEST_STAGE * target or sum(p.total for p in out[-1][1]) < SMALLEST_STAGE * target):
            before_title, before = out[-1]
            bigger = before_title if sum(p.total for p in before) >= size else title
            out[-1] = (bigger, before + parts)
        else:
            out.append((title, list(parts)))
    return out


# ------------------------------------------------------------------ planning


def _ask(coach: ChatBackend, talk: str, schema: dict[str, Any], checker: Any) -> tuple[Any, list[str]]:
    """The Coach's answer, checked; problems go back to it up to twice."""
    got: Any = None
    problems: list[str] = []
    for attempt in range(TRIES):
        try:
            result = coach.complete(talk, schema)
            answer = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
        except Exception as err:  # noqa: BLE001 - the caller cuts by rules instead; said in the result
            return None, [f"{type(err).__name__}: {err}"[:300]]
        got, problems = checker(answer)
        if got and not problems:
            return got, []
        if attempt < TRIES - 1:
            talk += f"\n\n## Your answer number {attempt + 1} had these problems; answer again, fixed\n\n"
            talk += "\n".join(f"- {p}" for p in problems[:40])
    return got, problems


def ask_coach(
    coach: ChatBackend,
    name: str,
    goal: str,
    planned_stages: list[str],
    mats: list[Material],
    target: int,
    language: str,
    stage: str = "",
    before: list[str] | None = None,
) -> tuple[list[Lesson], list[str], list[str]]:
    """The Coach's lessons for ``mats`` (a whole course, or one stage of it), checked. Returns
    lessons, problems, stage titles."""
    lessons, problems, stages, _ = _ask_lessons(
        coach, name, goal, planned_stages, mats, target, language, stage, before
    )
    return lessons, problems, stages


def _ask_lessons(
    coach: ChatBackend,
    name: str,
    goal: str,
    planned_stages: list[str],
    mats: list[Material],
    target: int,
    language: str,
    stage: str = "",
    before: list[str] | None = None,
    most: int | None = None,
    wishes: str = "",
) -> tuple[list[Lesson], list[str], list[str], list[Skipped]]:
    sections = [("Course", f"{name}\nGoal: {goal}")]
    if stage:
        sections.append(
            ("This stage", f"{stage}\nLessons just before it:\n" + "\n".join(f"- {t}" for t in before or []))
        )
    else:
        sections.append(("Stages already planned", "\n".join(f"- {x}" for x in planned_stages) or "(none)"))
    sections.append(("Material in study order", "\n\n".join(describe(m, heads=True) for m in mats)))
    if most is not None:
        sections.append(("Limit", _limit(mats, target, most)))
    if wishes:
        sections.append(("The student's wishes", wishes))
    _, block = data_block(sections)
    talk = f"{prompts.coach('lessons', language=language, minutes=str(target))}\n\n{block}\n"
    kept: dict[str, Any] = {}

    def checker(answer: dict[str, Any]) -> tuple[Any, list[str]]:
        lessons, problems, stages, skipped = _check(answer, mats, target, most)
        kept.update(stages=stages, skipped=skipped)
        return lessons, problems

    lessons, problems = _ask(coach, talk, SCHEMA, checker)
    return lessons or [], problems, kept.get("stages", []), kept.get("skipped", [])


def _limit(mats: list[Material], target: int, most: int) -> str:
    whole = round(sum(m.total for m in mats))
    if whole <= most * target:
        return f"At most {most} lessons."
    return (
        f"At most {most} lessons, and the material is worth about {whole} min, more than {most} lessons of "
        f"{target} min. Condense: keep what matters most for the goal, in up to {most} lessons, and list the "
        'rest in skip with the reason ("condensed: ...").'
    )


def _ask_stages(
    coach: ChatBackend,
    name: str,
    goal: str,
    planned: list[str],
    mats: list[Material],
    target: int,
    language: str,
    most: int | None = None,
) -> tuple[list[tuple[str, list[Material]]], list[str], list[Skipped], dict[str, int]]:
    """Stages, problems, what is skipped, and lessons per stage (by title) when there is a cap."""
    sections = [
        ("Course", f"{name}\nGoal: {goal}"),
        ("Stages already planned", "\n".join(f"- {x}" for x in planned) or "(none)"),
        ("Material in study order", "\n\n".join(describe(m, max_level=_stage_level(m)) for m in mats)),
    ]
    if most is not None:
        sections.append(("Limit", _limit(mats, target, most)))
    _, block = data_block(sections)
    talk = f"{prompts.coach('stages', language=language, minutes=str(target))}\n\n{block}\n"
    kept: dict[str, Any] = {}

    def checker(answer: dict[str, Any]) -> tuple[Any, list[str]]:
        stages, problems, skipped, counts = _check_stages(answer, mats, most, target)
        kept.update(skipped=skipped, counts=counts)
        return stages, problems

    stages, problems = _ask(coach, talk, STAGE_SCHEMA, checker)
    if problems:
        return [], problems, [], {}
    stages = stages or []
    shares = {title: n for (title, _), n in zip(stages, kept.get("counts", []), strict=False)}
    return stages, [], kept.get("skipped", []), shares


def _stage_level(m: Material) -> int:
    """Chapters, or sections too when a file has fewer than three chapters."""
    return 1 if sum(1 for lv, _, _ in m.outline if lv == 1) >= 3 else 2


def plan(
    conn: sqlite3.Connection,
    course_id: int,
    coach: ChatBackend | None,
    language: str,
    asked: bool = False,
) -> dict[str, Any]:
    """Cut the course into lessons and store them. Returns how it went (also the event
    ``lessons_planned``, which the course page shows). ``asked``: the student asked for the
    Coach's cut, so it is made even while a book is still being read."""
    mats, waiting = gather(conn, course_id, coach, language)  # the survey may ask the Coach (gather)
    if coach is not None and not asked and any(not w.get("whole") for w in waiting):
        # A book read page by page is cut again every few dozen pages: by rules until it is read,
        # then once by the Coach, so a long scan does not cost the Coach's whole cut each time. A
        # book whose structure holds for its unread pages is cut whole now, once (gather).
        coach = None
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if course["source"] == "self":
        return _plan_own(conn, course, mats, waiting, coach, language, asked)
    target = int(params.get(conn, "lesson.minutes"))
    if not mats:
        record_event(conn, "lessons_planned", "course", course_id, lessons=0, by="none", waiting=waiting)
        return {"lessons": 0, "by": "none", "problems": [], "waiting": waiting}
    plan_row = conn.execute("SELECT plan FROM course_plan WHERE course_id = ?", (course_id,)).fetchone()
    course_plan = json.loads(plan_row["plan"]) if plan_row else {}
    goal = course["goal"] or course_plan.get("goal", "")
    planned_stages = [str(x.get("title", "")) for x in course_plan.get("stages", [])]
    total = sum(m.total for m in mats)
    # A course of one's own is at most lessons.max lessons (REQUIREMENTS §4.15); Canvas follows lectures.
    most = int(params.get(conn, "lessons.max")) if course["source"] == "self" else None
    condensing = most is not None and total > most * target
    lessons: list[Lesson] = []
    stage_titles: list[str] = []
    problems: list[str] = []
    skipped: list[Skipped] = []
    if total > STAGED * target:
        stages: list[tuple[str, list[Material]]] = []
        shares: dict[str, int] = {}
        if coach is not None:
            stages, problems, skipped, shares = _ask_stages(
                coach, course["name"], goal, planned_stages, mats, target, language, most
            )
            if not condensing:  # when condensing, the Coach's share of lessons per stage stands
                stages = _join_small(stages, target)
        if not stages:
            stages = rule_stages(mats, target)
        for number, (title, parts) in enumerate(stages, start=1):
            got: list[Lesson] = []
            if coach is not None:
                before = [x.title for x in lessons[-5:]]
                # Condensing: each stage keeps the lessons the Coach gave it (by its minutes if none);
                # otherwise only the course's total is held to the cap (_join_to below).
                share = None
                if condensing and most is not None:
                    share = shares.get(title) or max(1, round(most * sum(m.total for m in parts) / total))
                got, trouble, _, gone = _ask_lessons(
                    coach, course["name"], goal, [], parts, target, language, title, before, share
                )
                if trouble:
                    problems += [f"{title}: {p}" for p in trouble]
                    got = []
                else:
                    skipped += gone
            if not got:
                got = by_rules(parts, target)
            for x in got:
                x.stage = number
            lessons += got
            stage_titles.append(title)
    else:
        if coach is not None:
            lessons, problems, stage_titles, skipped = _ask_lessons(
                coach, course["name"], goal, planned_stages, mats, target, language, most=most
            )
            if problems:
                lessons, stage_titles, skipped = [], [], []
        if not lessons:
            lessons, stage_titles = by_rules(mats, target), []
    if most is not None and len(lessons) > most:
        problems.append(f"{len(lessons)} lessons were joined into {most}: the rules cannot tell what matters most")
        lessons = _join_to(lessons, most)
    by = "coach" if any(x.by != "cut" for x in lessons) else "cut"
    for x in lessons:
        if x.by == "cut":
            x.weight = "normal"
    total_minutes = sum(x.minutes for x in lessons) or 1
    if sum(x.minutes for x in lessons if x.weight == "minor") > MOST_MINOR * total_minutes:
        problems.append("more than half of the course was made optional: every lesson is kept as normal")
        for x in lessons:
            if x.weight == "minor":
                x.weight = "normal"
    made = store(conn, course_id, lessons, stage_titles, by)
    # job_mark holds a time elsewhere; here it holds what the cut was made from.
    conn.execute(
        "INSERT INTO job_mark (key, fired_at) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET fired_at = excluded.fired_at",
        (f"lessons:{course_id}", signature(conn, course_id)),
    )
    how = {
        "lessons": made,
        "by": by,
        "minutes": round(sum(x.minutes for x in lessons)),
        "stages": len(stage_titles),
        "weights": {w: sum(1 for x in lessons if x.weight == w) for w in WEIGHTS},
        "most": most,
        "condensed": max(0, round(total - sum(x.minutes for x in lessons))) if most and total > most * target else 0,
        "files": [
            {
                "id": m.file_id,
                "title": m.title,
                "source": m.source,
                "kind": m.kind,
                "entries": len(m.outline),
                "pages": m.pages,
                "whole": any(w["title"] == m.title and w.get("whole") for w in waiting),
            }
            for m in mats
        ],
        "skipped": [{"title": s.title, "from": s.first, "to": s.last, "why": s.why} for s in skipped][:20],
        "waiting": waiting,
        "problems": problems[:20],
    }
    record_event(conn, "lessons_planned", "course", course_id, **how)
    return how


# ------------------------------------------------------------------ a course of one's own, by its scope

DEPTH_NOTES = {
    "deep": "The student wants this taught in detail: every section, worked examples, nothing glossed over.",
    "light": "The student wants only the main line of this: the key ideas, not every detail.",
}


def _record(conn: sqlite3.Connection, course_id: int, how: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        "INSERT INTO job_mark (key, fired_at) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET fired_at = excluded.fired_at",
        (f"lessons:{course_id}", signature(conn, course_id)),
    )
    record_event(conn, "lessons_planned", "course", course_id, **how)
    return how


def _unit_spans(conn: sqlite3.Connection, unit_id: int) -> list[tuple[int, int, int]]:
    return [
        (int(r[0]), int(r[1] or 0), int(r[2] or 0))
        for r in conn.execute(
            "SELECT course_file_id, page_from, page_to FROM unit_part WHERE unit_id = ? ORDER BY position", (unit_id,)
        )
    ]


def _inside(span: tuple[int, int, int], row: sqlite3.Row) -> bool:
    fid, a, b = span
    return fid == row["course_file_id"] and (row["page_from"] == 0 or (row["page_from"] <= a and b <= row["page_to"]))


def _meets(span: tuple[int, int, int], row: sqlite3.Row) -> bool:
    fid, a, b = span
    return fid == row["course_file_id"] and (row["page_from"] == 0 or not (b < row["page_from"] or a > row["page_to"]))


def _drop_lessons(conn: sqlite3.Connection, course_id: int, rows: list[sqlite3.Row], fresh: list[sqlite3.Row]) -> int:
    """Lessons left out of the scope, or over a part about to be cut again: removed when not studied
    yet and not changed by the student (a finished lesson stays)."""
    gone = 0
    for u in conn.execute(
        "SELECT id FROM learning_unit WHERE course_id = ? AND user_edited = 0 AND done_at IS NULL "
        "AND planned_by IN ('coach', 'cut')",
        (course_id,),
    ).fetchall():
        spans = _unit_spans(conn, int(u["id"]))
        outside = any(not any(_inside(sp, r) for r in rows) for sp in spans)
        again = any(_meets(sp, r) for sp in spans for r in fresh)
        if outside or again:
            conn.execute("DELETE FROM unit_part WHERE unit_id = ?", (u["id"],))
            conn.execute("DELETE FROM learning_unit WHERE id = ?", (u["id"],))
            gone += 1
    return gone


def _add_lessons(conn: sqlite3.Connection, course_id: int, new: list[tuple[Lesson, str]], order: dict[int, int]) -> int:
    """New lessons go between the ones there by their place in the material; the order of those there
    (the student may have changed it) is kept. Stages are numbered again by their first lesson."""
    now = utcnow()

    def key(fid: int, first: int) -> tuple[int, int]:
        return (order.get(fid, 9999), first)

    there = []
    for u in conn.execute("SELECT id FROM learning_unit WHERE course_id = ? ORDER BY position, id", (course_id,)):
        spans = _unit_spans(conn, int(u["id"]))
        there.append(("old", int(u["id"]), key(spans[0][0], spans[0][1]) if spans else (9999, 0)))
    placed: list[tuple[str, Any, tuple[int, int]]] = list(there)
    for lesson, title in sorted(new, key=lambda x: key(x[0].parts[0][0], x[0].parts[0][1] or 0)):
        k = key(lesson.parts[0][0], lesson.parts[0][1] or 0)
        at = next((i for i, x in enumerate(placed) if x[0] == "old" and x[2] > k), len(placed))
        placed.insert(at, ("new", (lesson, title), k))
    made = 0
    for position, (kind, item, _) in enumerate(placed, start=1):
        if kind == "old":
            conn.execute("UPDATE learning_unit SET position = ? WHERE id = ?", (position, item))
            continue
        lesson, title = item
        uid = conn.execute(
            "INSERT INTO learning_unit (course_id, title, position, user_edited, created_at, updated_at, minutes, "
            "goals, stage, stage_title, brief, planned_by, done_at, weight, chosen_at) "
            "VALUES (?, ?, ?, 0, ?, ?, ?, ?, 0, ?, '', ?, NULL, ?, NULL)",
            (course_id, lesson.title, position, now, now, lesson.minutes, json.dumps(lesson.goals, ensure_ascii=False),
             title, lesson.by or "cut", lesson.weight if lesson.weight in WEIGHTS else "normal"),
        ).lastrowid  # fmt: skip
        for i, (fid, first, last) in enumerate(lesson.parts):
            conn.execute(
                "INSERT INTO unit_part (unit_id, course_file_id, page_from, page_to, position) VALUES (?, ?, ?, ?, ?)",
                (uid, fid, first, last, i),
            )
        made += 1
    numbers: dict[str, int] = {}
    for u in conn.execute(
        "SELECT id, stage_title FROM learning_unit WHERE course_id = ? ORDER BY position", (course_id,)
    ):
        n = numbers.setdefault(str(u["stage_title"] or ""), len(numbers) + 1)
        conn.execute("UPDATE learning_unit SET stage = ? WHERE id = ?", (n, u["id"]))
    return made


def _plan_own(
    conn: sqlite3.Connection,
    course: sqlite3.Row,
    mats: list[Material],
    waiting: list[dict[str, Any]],
    coach: ChatBackend | None,
    language: str,
    asked: bool,
) -> dict[str, Any]:
    """A course of one's own (REQUIREMENTS §4.15 先有索引、学什么拆什么): only the parts of its scope not
    cut yet are cut, by the course's own requirements; the lessons there stay. ``asked``: the student
    asked for the whole scope to be cut again."""
    from linja.selfcourse import scope

    course_id = int(course["id"])
    if not mats:
        how = {"lessons": 0, "by": "none", "problems": [], "waiting": waiting}
        record_event(conn, "lessons_planned", "course", course_id, **how)
        return how
    target = scope.lesson_minutes(conn, course_id)
    most = scope.max_lessons(conn, course_id)
    wishes = scope.settings(conn, course_id)["notes"]
    started = scope.ensure(conn, course_id, mats, target)
    if asked:
        conn.execute("UPDATE course_scope SET cut_at = NULL WHERE course_id = ?", (course_id,))
    rows = scope.rows(conn, course_id)
    fresh = [r for r in rows if r["cut_at"] is None]
    removed = _drop_lessons(conn, course_id, rows, fresh)
    have = conn.execute("SELECT COUNT(*) FROM learning_unit WHERE course_id = ?", (course_id,)).fetchone()[0]
    budget = max(0, most - have)
    by_file = {m.file_id: m for m in mats}
    plan_row = conn.execute("SELECT plan FROM course_plan WHERE course_id = ?", (course_id,)).fetchone()
    goal = course["goal"] or (json.loads(plan_row["plan"]) if plan_row else {}).get("goal", "")

    # The parts to cut now, each with its depth; a scan not read that far is cut as far as it is read.
    pieces: list[tuple[sqlite3.Row, Material, bool]] = []
    for r in fresh:
        m = by_file.get(int(r["course_file_id"]))
        if m is None:
            continue
        if not m.pages:
            pieces.append((r, m, True))
            continue
        lo, hi = max(int(r["page_from"]), m.lo), min(int(r["page_to"]), m.hi)
        if lo <= hi:
            pieces.append((r, m.window(lo, hi), hi >= int(r["page_to"])))
    problems: list[str] = []
    skipped: list[Skipped] = []
    new: list[tuple[Lesson, str]] = []
    if pieces and budget <= 0:
        problems.append(f"the course has {have} lessons, its limit is {most}: nothing more was cut")
    elif pieces:

        def length(depth: str) -> int:
            return max(15, min(120, round(target * scope.DEPTH_MINUTES.get(depth, 1.0))))

        def chapter_of(lesson: Lesson) -> str:
            fid, first, _ = lesson.parts[0]
            m = by_file.get(fid)
            if m is None or not m.pages or not first:
                return ""
            return next((t for t, a, b in scope.chapters(m) if a <= first <= b), "")

        # A part worth more than STAGED lessons is cut chapter by chapter (one call each); small
        # neighbours of the same depth go together in one call.
        items: list[tuple[str, Material]] = []
        for r, part, _ in pieces:
            depth = str(r["depth"])
            split = scope.chapters(part) if part.pages and part.total > STAGED * length(depth) else []
            items += [(depth, part.window(a, b)) for _, a, b in split] or [(depth, part)]
        groups: list[tuple[str, list[Material]]] = []
        for depth, part in items:
            if (
                groups
                and groups[-1][0] == depth
                and sum(x.total for x in groups[-1][1]) + part.total <= STAGED * length(depth)
            ):
                groups[-1][1].append(part)
            else:
                groups.append((depth, [part]))
        need = sum(sum(x.total for x in parts) / length(depth) for depth, parts in groups)
        for depth, parts in groups:
            minutes = length(depth)
            first = parts[0]
            title = first.section_at(first.lo)[0] if first.pages else Path(first.title).stem
            size = sum(x.total for x in parts)
            share = max(1, round(budget * (size / minutes) / need)) if need > budget else None
            note = "\n".join(x for x in (wishes, DEPTH_NOTES.get(depth, "")) if x)
            got: list[Lesson] = []
            names: list[str] = []
            if coach is not None:
                before = [x[0].title for x in new[-5:]]
                got, trouble, names, gone = _ask_lessons(
                    coach, course["name"], goal, [], parts, minutes, language, title, before, share, note
                )
                if trouble:
                    problems += [f"{title}: {p}" for p in trouble]
                    got = []
                else:
                    skipped += gone
            if not got:
                got = by_rules(parts, minutes)
            if share is not None and len(got) > share:
                problems.append(f"{title}: {len(got)} lessons joined into {share} (the rules cannot tell what matters)")
                got = _join_to(got, share)
            for x in got:
                if x.by == "cut":
                    x.weight = "normal"
                if depth == "deep":
                    x.weight = "core"
            # The Coach's own stage names when it gave them, else the chapter the lesson begins in.
            new += [
                (x, names[x.stage - 1] if x.by != "cut" and 0 < x.stage <= len(names) else chapter_of(x) or title)
                for x in got
            ]
        if len(new) > budget:
            problems.append(f"{len(new)} new lessons were joined into {budget} to stay within {most}")
            joined = _join_to([x for x, _ in new], budget)
            titles = {id(x): t for x, t in new}
            new = [(x, titles.get(id(x), "")) for x in joined]
    minor = sum(x.minutes for x, _ in new if x.weight == "minor")
    if new and minor > MOST_MINOR * (sum(x.minutes for x, _ in new) or 1):
        problems.append("more than half of the new lessons were made optional: they are kept as normal")
        for x, _ in new:
            if x.weight == "minor":
                x.weight = "normal"
    order = {m.file_id: i for i, m in enumerate(mats)}
    made = _add_lessons(conn, course_id, new, order)
    for r, _, whole in pieces:
        if whole and not (pieces and budget <= 0):
            conn.execute("UPDATE course_scope SET cut_at = ? WHERE id = ?", (utcnow(), r["id"]))
    total = conn.execute("SELECT COUNT(*) FROM learning_unit WHERE course_id = ?", (course_id,)).fetchone()[0]
    left_out = sum(m.total for _, m, _ in pieces) - sum(x.minutes for x, _ in new)
    by = "coach" if any(x.by != "cut" for x, _ in new) else ("cut" if new else "kept")
    how = {
        "lessons": total,
        "new": made,
        "removed": removed,
        "by": by,
        "minutes": round(
            conn.execute(
                "SELECT COALESCE(SUM(minutes), 0) FROM learning_unit WHERE course_id = ?", (course_id,)
            ).fetchone()[0]
        ),
        "stages": conn.execute(
            "SELECT COUNT(DISTINCT stage_title) FROM learning_unit WHERE course_id = ?", (course_id,)
        ).fetchone()[0],
        "weights": {w: sum(1 for x, _ in new if x.weight == w) for w in WEIGHTS},
        "most": most,
        "condensed": max(0, round(left_out)) if new and left_out > target else 0,
        "scope": {"parts": len(rows), "started": started == "started"},
        "files": [
            {
                "id": m.file_id,
                "title": m.title,
                "source": m.source,
                "kind": m.kind,
                "entries": len(m.outline),
                "pages": m.pages,
                "whole": any(w["title"] == m.title and w.get("whole") for w in waiting),
            }
            for m in mats
        ],
        "skipped": [{"title": s.title, "from": s.first, "to": s.last, "why": s.why} for s in skipped][:20],
        "waiting": waiting,
        "problems": problems[:20],
    }
    _record(conn, course_id, how)
    if rows:  # the Coach speaks once there is a start (not while the contents are still being looked for)
        scope.say_opening(conn, course_id)
    return how


def cut_whole(conn: sqlite3.Connection, course_id: int, file_id: int) -> bool:
    """Whether the last cut took the whole of a file still being read, by its structure: reading
    it further then changes nothing to cut."""
    how = last_plan(conn, course_id) or {}
    return any(int(f.get("id") or 0) == file_id and f.get("whole") for f in how.get("files") or [])


def page_priority(conn: sqlite3.Connection, file_id: int) -> tuple[list[int], set[int]]:
    """A file's pages in the order they are needed, and those left until they are: the next
    ``lessons.ahead`` lessons to study, then core, normal and opened minor lessons; minor lessons
    not opened and pages in no lesson (skipped) wait."""
    rows = conn.execute(
        "SELECT u.id, u.course_id, u.weight, u.chosen_at, u.done_at, p.page_from, p.page_to FROM unit_part p "
        "JOIN learning_unit u ON u.id = p.unit_id WHERE p.course_file_id = ? AND p.page_from IS NOT NULL "
        "ORDER BY u.position, u.id, p.position",
        (file_id,),
    ).fetchall()
    ahead = int(params.get(conn, "lessons.ahead"))
    first: list[int] = []
    for r in rows:
        if r["done_at"] is None and (r["weight"] != "minor" or r["chosen_at"]) and r["id"] not in first:
            first.append(int(r["id"]))
    first = first[:ahead]
    rank = {"core": 1, "normal": 2, "minor": 3}

    def key(r: sqlite3.Row) -> int:
        return 0 if int(r["id"]) in first else rank.get(str(r["weight"]), 2)

    order: list[int] = []
    later: set[int] = set()
    for r in sorted(rows, key=key):  # sorted() keeps the lessons' order within each rank
        pages = range(int(r["page_from"]), int(r["page_to"] or r["page_from"]) + 1)
        if r["weight"] == "minor" and not r["chosen_at"]:
            later.update(pages)
            continue
        order += [n for n in pages if n not in order]
    later -= set(order)
    return order, later


def last_plan(conn: sqlite3.Connection, course_id: int) -> dict[str, Any] | None:
    """How the course's lessons were last cut (the event ``lessons_planned``)."""
    row = conn.execute(
        "SELECT payload FROM event WHERE type = 'lessons_planned' AND entity = 'course' AND entity_id = ? "
        "ORDER BY id DESC LIMIT 1",
        (course_id,),
    ).fetchone()
    return json.loads(row[0]) if row else None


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
    keeps its brief, whether it was done and whether the student opened it."""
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
                "goals, stage, stage_title, brief, planned_by, done_at, weight, chosen_at) "
                "VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    lesson.by or by,
                    before["done_at"] if before is not None else None,
                    lesson.weight if lesson.weight in WEIGHTS else "normal",
                    before["chosen_at"] if before is not None else None,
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
    """The next lesson to study: minor lessons only once the student opened them (分轻重)."""
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM learning_unit WHERE course_id = ? AND done_at IS NULL "
        "AND (weight != 'minor' OR chosen_at IS NOT NULL) ORDER BY position, id LIMIT 1",
        (course_id,),
    ).fetchone()
    return row


def unread_pages(conn: sqlite3.Connection, unit_id: int) -> int:
    """Pages of a lesson still to be read: its brief and questions wait for them."""
    from linja.selfcourse import scanread

    course = conn.execute(
        "SELECT c.dir FROM course c JOIN learning_unit u ON u.course_id = c.id WHERE u.id = ?", (unit_id,)
    ).fetchone()
    if course is None:
        return 0
    cdir = Path(course["dir"])
    left = 0
    for p in conn.execute(
        "SELECT p.*, f.content_hash FROM unit_part p JOIN course_file f ON f.id = p.course_file_id "
        "WHERE p.unit_id = ? AND p.page_from IS NOT NULL",
        (unit_id,),
    ):
        st = scanread.state(cdir, int(p["course_file_id"]))
        if st.get("hash") != p["content_hash"]:
            continue
        read = {int(n) for n in st.get("read") or []}
        failed = {int(n) for n in st.get("failed") or {}}
        pics = {int(n) for n in st.get("pictures") or []}
        span = range(int(p["page_from"]), int(p["page_to"] or p["page_from"]) + 1)
        left += sum(1 for n in span if n in pics and n not in read and (n not in failed or scanread.will_retry(st)))
    return left
