"""What a material is and how it is built, before it is cut into lessons (REQUIREMENTS §4.15
拆成一节一节的课, ARCHITECTURE §7 结构与时长).

A book cut into four lessons (2026-11-27) had no text the cut could see and no structure, so
every page counted half a minute. Here each paged material gets:

- its structure: the PDF's bookmarks; else the chapters and sections the Coach finds from the
  first words of every page and the contents pages, each checked by the program against the head
  of the page it names; else headings the program finds at the top of pages;
- its kind and difficulty (the Coach's judgement, or a guess), which set how long a page takes
  within limits the program keeps.

The Coach's survey is cached per file by the hash of its page texts, so it is asked again only
when the text changed (a scan read further, a new version)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from linja import prompts
from linja.packs.loader import data_block

log = logging.getLogger(__name__)

# Minutes a page takes, at least and at most, by kind: careful study, the exercises not counted.
KINDS: dict[str, tuple[float, float]] = {
    "textbook": (2.0, 8.0),
    "notes": (1.5, 8.0),
    "slides": (0.7, 4.0),
    "paper": (2.5, 10.0),
    "exercises": (2.0, 10.0),
    "other": (1.0, 8.0),
}
PACE = (0.7, 1.6)  # the Coach's "how hard", a factor on the minutes
CJK_PER_MIN = 250
OTHER_PER_MIN = 800
FORMULA_MIN, FORMULA_MAX = 0.3, 10
CODE_LINE_MIN, CODE_MAX = 0.15, 20
FIGURE_PAGE = 0.3  # read, and (almost) no words on it: a figure or a blank page
TEXTLESS = 25

HEAD_CHARS = 80  # the first words of a page the Coach sees
MATCH_CHARS = 400  # where on its page a section title has to be found
NEAR = 2  # pages either side where a title may be found instead
MIN_VERIFIED = 3
SURVEY_HEADS_LIMIT = 120_000  # characters of page heads in one survey; later files go without
CONTENTS_PAGES, CONTENTS_SCAN, CONTENTS_CHARS = 4, 30, 2500
# A long scan is read from its front (REQUIREMENTS §4.15 先读目录再按重点读): the contents are in
# the first FRONT pages; up to FRONT_MAX are read while no chapter of them is found.
FRONT, FRONT_MAX = 24, 60
OFFSETS = range(-10, 81)  # printed page number + offset = the file's page
PROBES, PROBE_SPAN = 2, (-1, 0, 1)  # chapters whose first pages are read to check the offset

_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
_FORMULA = re.compile(r"\$[^$\n]{1,200}\$|\\(?:frac|sum|int|partial|sqrt|lim|prod|begin\{|mathbb|alpha|beta|theta)")
_CODE = re.compile(
    r"(?m)^\s*(?:#include|def |class |for\s*\(|while\s*\(|if\s*\(|return\b|int |void |printf|import )|[;{}]\s*$"
)
# A line of a contents page ends in its page number. Checked line by line: one pattern over a whole
# page backtracked so badly on long lines that reading a book slowed down (2026-11-28).
_ENDS_IN_NUMBER = re.compile(r"[.·…\s]\s*\d{1,4}$")
_LEADING_NUMBER = re.compile(
    r"^\s*(?:第\s*[\d一二三四五六七八九十百零]+\s*[章节讲部篇]|(?:chapter|lecture|lesson|part|section|unit|week)\s*\d+|\d+(?:\.\d+)*)[\s.:：、-]*",  # noqa: RUF001
    re.IGNORECASE,
)
_TRAILING_PAGE = re.compile(r"(?<=\D)\s+\d{1,4}$")
_HEADINGS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"^第\s*[\d一二三四五六七八九十百零]+\s*章(?:\s*\S.{0,50})?$"), 1),
    (re.compile(r"^(?:chapter|CHAPTER|Chapter)\s+\d+\b.{0,60}$"), 1),
    (re.compile(r"^(?:Lecture|Lesson|Week|LECTURE)\s+\d+\b.{0,60}$"), 1),
    (re.compile(r"^\d+\.\d+\.\d+\s+\S.{1,50}$"), 3),
    (re.compile(r"^\d+\.\d+\s+\S.{1,50}$"), 2),
]


@dataclass
class Entry:
    level: int
    title: str
    page: int


@dataclass
class Survey:
    kind: str = "other"
    pace: float = 1.0
    entries: list[Entry] = field(default_factory=list)
    source: str = "none"  # bookmarks | contents | headings | none
    whole: bool = False  # the structure holds for pages not read yet: the whole file can be cut
    offset: int = 0  # file page = page in the contents + offset
    found: int = 0  # entries found at the head of their page
    probes: list[int] = field(default_factory=list)  # pages to read to check the contents


# ------------------------------------------------------------------ minutes


def page_minutes(
    pages: list[str],
    kind: str,
    pace: float,
    unknown: set[int] | None = None,
    unread: set[int] | None = None,
    body_from: int = 1,
) -> list[float]:
    """Minutes for each page: words, formulas and code, times the difficulty, kept within the
    kind's limits. A page that could not be read counts as a plain page of its kind; a page not
    read yet as the median page of the body read so far (``body_from`` on)."""
    lo, hi = KINDS.get(kind, KINDS["other"])
    pace = min(PACE[1], max(PACE[0], pace))
    out = []
    for n, text in enumerate(pages, start=1):
        if (unknown and n in unknown) or (unread and n in unread):
            out.append(lo)
            continue
        body = text.strip()
        if len(body) < TEXTLESS:
            out.append(FIGURE_PAGE)
            continue
        cjk = len(_CJK.findall(body))
        base = cjk / CJK_PER_MIN + (len(body) - cjk) / OTHER_PER_MIN
        base += FORMULA_MIN * min(FORMULA_MAX, len(_FORMULA.findall(body)))
        base += CODE_LINE_MIN * min(CODE_MAX, len(_CODE.findall(body)))
        out.append(round(min(hi, max(lo, base * pace)), 2))
    if unread:
        body = sorted(
            out[n - 1]
            for n in range(max(1, body_from), len(pages) + 1)
            if n not in unread and not (unknown and n in unknown) and len(pages[n - 1].strip()) >= TEXTLESS
        )
        guess = body[len(body) // 2] if len(body) >= 3 else lo * 1.5
        guess = round(min(hi, max(lo, guess)), 2)
        out = [guess if n in unread else m for n, m in enumerate(out, start=1)]
    return out


def guess_kind(suffix: str, pages: list[str]) -> str:
    """Without the Coach: slides by their file type or their few words a page, long PDFs as books."""
    if suffix == ".pptx":
        return "slides"
    worded = [p for p in pages if len(p.strip()) >= TEXTLESS]
    if worded and sum(len(p) for p in worded) / len(worded) < 350:
        return "slides"
    return "textbook" if len(pages) >= 60 else "notes"


# ------------------------------------------------------------------ structure by the program


def bookmarks(path: Path, depth: int = 3) -> list[Entry]:
    """A PDF's bookmarks to ``depth`` levels, in page order."""
    if path.suffix.lower() != ".pdf":
        return []
    out: list[Entry] = []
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
                    out.append(Entry(level, str(item.title).strip(), reader.get_destination_page_number(item) + 1))
                except Exception:  # noqa: BLE001, S112 - a broken entry is skipped
                    continue

        walk(list(reader.outline), 1)
    except Exception:  # noqa: BLE001 - untrusted files: no bookmarks then
        return []
    return sorted(out, key=lambda e: (e.page, e.level))


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    return "".join(ch for ch in text if ch.isalnum())


def _key(title: str) -> str:
    """What has to be found on the page: the title without its numbering, at most 8 characters."""
    bare = _norm(_LEADING_NUMBER.sub("", title))
    return (bare or _norm(title))[:8]


def looks_like_contents(text: str) -> bool:
    head = text[:200].lower()
    if "目录" in head or "contents" in head:
        return True
    ending = 0
    for line in text.splitlines():
        line = line.rstrip()
        tail = max(0, len(line) - 12)
        m = _ENDS_IN_NUMBER.search(line, tail)
        if m and line[: m.start()].strip():
            ending += 1
            if ending >= 6:
                return True
    return False


def headings(pages: list[str]) -> list[Entry]:
    """Headings at the top of pages ("第 3 章 …", "3.2 …", "Chapter 3"), the first page of each
    title only (a running head repeats it); contents pages are passed over."""
    out: list[Entry] = []
    seen: set[str] = set()
    for n, text in enumerate(pages, start=1):
        if looks_like_contents(text):
            continue
        lines = [line.strip() for line in text.splitlines() if line.strip()][:3]
        for raw in lines:
            # A running head ends in its page number; "Chapter 3" alone keeps its number.
            cut = _TRAILING_PAGE.sub("", raw)
            line = cut if any(pattern.match(cut) for pattern, _ in _HEADINGS) else raw
            for pattern, level in _HEADINGS:
                if pattern.match(line):
                    key = _norm(line)
                    if key not in seen:
                        seen.add(key)
                        out.append(Entry(level, line[:120], n))
                    break
            else:
                continue
            break
    return out if len(out) >= MIN_VERIFIED else []


def _found_at(entries: list[Entry], heads: dict[int, str], offset: int) -> list[tuple[Entry, int, int]]:
    """The entries found near their page by ``offset``: (entry, page, how sure: 2 the whole
    title, 1 its bare words, which also turn up in running text)."""
    out = []
    for e in entries:
        key = _key(e.title)
        if len(key) < 2:
            continue
        near = [q for q in (e.page + offset + d for d in (0, 1, -1, 2, -2)[: 2 * NEAR + 1]) if q in heads]
        # The whole title (numbering too) first; its bare words only where the whole is not found,
        # since a word like "memory" also turns up in running text.
        whole = _norm(e.title)[:16]
        q = next((q for q in near if len(whole) >= 4 and whole in heads[q]), None)
        sure = 2
        if q is None:
            q, sure = next((q for q in near if key in heads[q]), None), 1
        if q is not None:
            out.append((e, q, sure))
    return out


@dataclass
class Placed:
    entries: list[Entry]  # found at their page; when accepted, also the unread ones by the offset
    offset: int
    found: int
    accepted: bool
    unread: list[Entry]  # entries on pages not read yet, at their page + offset


def place(entries: list[Entry], pages: list[str], known: set[int]) -> Placed:
    """Where the entries of a contents table are. Their numbers may be the ones printed in the book:
    the offset that puts most titles at the head of a page that has been read is taken (the
    smallest such when several do as well). Accepted when enough are found: a wrong table is
    worse than none."""
    heads = {
        n: _norm(pages[n - 1][:MATCH_CHARS])
        for n in known
        # Contents pages name every title; they are at the front (and the check is slow on long pages).
        if 1 <= n <= len(pages) and not (n <= CONTENTS_SCAN and looks_like_contents(pages[n - 1]))
    }
    best: list[tuple[Entry, int, int]] = []
    offset, score = 0, 0
    for d in sorted(OFFSETS, key=lambda x: (abs(x), x)):
        got = _found_at(entries, heads, d)
        # A whole title counts more than its bare words, and one on the very page more than one near it.
        mark = sum(3 * sure - abs(q - e.page - d) for e, q, sure in got)
        if mark > score:
            best, offset, score = got, d, mark
    found = [Entry(max(1, min(3, e.level)), e.title.strip()[:160], q) for e, q, _ in best]
    hit = {id(e) for e, _, _ in best}

    def readable(page: int) -> bool:
        return any(page + d in known for d in range(-NEAR, NEAR + 1))

    landing = [e for e in entries if 1 <= e.page + offset <= len(pages) and readable(e.page + offset)]
    unread = [
        Entry(max(1, min(3, e.level)), e.title.strip()[:160], e.page + offset)
        for e in entries
        if id(e) not in hit and 1 <= e.page + offset <= len(pages) and not readable(e.page + offset)
    ]
    accepted = len(found) >= MIN_VERIFIED and len(found) * 2 >= len(landing)
    merged = sorted(found + unread, key=lambda e: (e.page, e.level))
    return Placed(merged if accepted else found, offset, len(found), accepted, unread)


def verify(entries: list[Entry], pages: list[str], ready: int | set[int]) -> list[Entry]:
    """The entries whose title is at the head of their page (or one near it), at the page where it
    was found, and those on pages not read yet at their place by the same offset. None unless
    enough of them are found."""
    known = set(range(1, min(ready, len(pages)) + 1)) if isinstance(ready, int) else ready
    got = place(entries, pages, known)
    return got.entries if got.accepted else []


def probes(placed: Placed, total: int) -> list[int]:
    """Pages to read to check a table only one or two of whose titles were found: the first pages
    of chapters spread over the part not read yet."""
    chapters = [e for e in placed.unread if e.level == 1] or placed.unread
    if not chapters or not placed.found:
        return []
    picks = [chapters[min(len(chapters) - 1, (len(chapters) * (i + 1)) // (PROBES + 1))] for i in range(PROBES)]
    out: list[int] = []
    for e in picks:
        out += [e.page + d for d in PROBE_SPAN if 1 <= e.page + d <= total]
    return sorted(set(out))


# ------------------------------------------------------------------ the Coach's survey

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["files"],
    "properties": {
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["file", "kind", "pace", "entries"],
                "properties": {
                    "file": {"type": "string"},
                    "kind": {"type": "string", "enum": sorted(KINDS)},
                    "pace": {"type": "number"},
                    "entries": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["level", "title", "page", "about"],
                            "properties": {
                                "level": {"type": "integer"},
                                "title": {"type": "string"},
                                "page": {"type": "integer"},
                                "about": {"type": "string"},
                            },
                        },
                    },
                },
            },
        }
    },
}


@dataclass
class Paged:
    """One paged file as the survey sees it."""

    key: str  # "f<id>"
    file_id: int
    title: str
    path: Path
    pages: list[str]
    ready: int  # pages from the start with their text known (a scan may still be read)
    known: set[int] | None = None  # every page read (a long scan is read by priority); None: 1..ready
    ask: bool = True  # whether the Coach may be asked about it now (not for a scan read page by page)

    @property
    def read(self) -> set[int]:
        return self.known if self.known is not None else set(range(1, self.ready + 1))

    @property
    def text_hash(self) -> str:
        # With contents pages the Coach sees only them and the front of the file: reading further
        # does not make its answer stale.
        upto = min(self.ready, FRONT_MAX) if _contents_pages(self) else self.ready
        return hashlib.sha256(json.dumps(self.pages[:upto], ensure_ascii=False).encode()).hexdigest()


def _cache_path(cdir: Path) -> Path:
    return cdir / "_course" / "structure.json"


def _load_cache(cdir: Path) -> dict[str, Any]:
    try:
        data = json.loads(_cache_path(cdir).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_cache(cdir: Path, data: dict[str, Any]) -> None:
    p = _cache_path(cdir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _contents_pages(f: Paged) -> list[int]:
    return [n for n in range(1, min(CONTENTS_SCAN, f.ready) + 1) if looks_like_contents(f.pages[n - 1])][
        :CONTENTS_PAGES
    ]


def _describe(f: Paged, marks: list[Entry], budget: list[int]) -> str:
    lines = [f"{f.key}: {f.title} ({len(f.pages)} pages; text known for pages 1-{f.ready})"]
    if marks:
        lines.append("  Has bookmarks (no entries needed):")
        lines += [f"  {'  ' * e.level}- p. {e.page}: {e.title[:100]}" for e in marks[:60]]
        sample = "\n".join(p for p in f.pages[: f.ready] if p.strip())[:1500]
        lines.append(f"  Opening text:\n{sample}")
        return "\n".join(lines)
    contents = _contents_pages(f)
    for n in contents:
        lines.append(f"  Contents page p. {n}:\n{f.pages[n - 1][:CONTENTS_CHARS]}")
    # With contents pages, their printed numbers and the front of the file are enough: LINJA finds
    # how far the printed numbers are off (place), so every page's head need not be sent.
    upto = min(f.ready, FRONT_MAX) if contents else f.ready
    heads = [f"  [p. {n}] {' '.join(f.pages[n - 1].split())[:HEAD_CHARS]}" for n in range(1, upto + 1)]
    if contents:
        lines.append(
            f"  (contents found: only the first {upto} pages are shown; give the contents' printed page numbers)"
        )
    size = sum(len(h) for h in heads)
    if size <= budget[0]:
        budget[0] -= size
        lines.append("  First words of every page:")
        lines += heads
    else:
        sample = "\n".join(p for p in f.pages[: f.ready] if p.strip())[:1500]
        lines.append(f"  (too long to show every page) Opening text:\n{sample}")
    return "\n".join(lines)


def survey(
    cdir: Path,
    files: list[Paged],
    coach: Any | None,
    course: str,
    language: str,
) -> dict[int, Survey]:
    """Kind, difficulty and structure of every paged file of a course. The Coach is asked about
    the files whose text changed since it was last asked; everything it says about pages is checked."""
    cache = _load_cache(cdir)
    marks = {f.file_id: bookmarks(f.path) for f in files}
    stale = [f for f in files if (cache.get(str(f.file_id)) or {}).get("hash") != f.text_hash and f.ready and f.ask]
    if coach is not None and stale:
        budget = [SURVEY_HEADS_LIMIT]
        sections = [
            ("Course", course),
            ("Files", "\n\n".join(_describe(f, marks[f.file_id], budget) for f in stale)),
        ]
        _, block = data_block(sections)
        try:
            result = coach.complete(f"{prompts.coach('survey', language=language)}\n\n{block}\n", SCHEMA)
            answer = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
            by_key = {f.key: f for f in stale}
            for item in answer.get("files") or []:
                f = by_key.get(str(item.get("file")))
                if f is None:
                    continue
                cache[str(f.file_id)] = {
                    "hash": f.text_hash,
                    "upto": f.ready,
                    "kind": str(item.get("kind")) if item.get("kind") in KINDS else "",
                    "pace": float(item.get("pace") or 1.0),
                    "entries": [
                        {
                            "level": int(e.get("level") or 1),
                            "title": str(e.get("title") or ""),
                            "page": int(e.get("page") or 0),
                            "about": str(e.get("about") or "")[:300],
                        }
                        for e in (item.get("entries") or [])[:400]
                    ],
                }
            _save_cache(cdir, cache)
        except Exception as err:  # noqa: BLE001 - the program's own guesses stand in; said in the cut's notes
            log.info("the Coach's survey failed: %s", f"{type(err).__name__}: {err}"[:300])
    out: dict[int, Survey] = {}
    for f in files:
        said = cache.get(str(f.file_id)) or {}
        if said.get("hash") != f.text_hash and not (said and not f.ask):
            said = {}  # stale; kept while a scan is read, for it is not asked again until then
        out[f.file_id] = _result(f, said, marks[f.file_id])
    return out


def cached(cdir: Path, f: Paged) -> Survey:
    """What is known of a file's structure now, without asking anyone (the reading order uses it)."""
    return _result(f, _load_cache(cdir).get(str(f.file_id)) or {}, bookmarks(f.path))


def looked(cdir: Path, file_id: int) -> int:
    """How many pages from the start the Coach saw when it was last asked about the file (0: never)."""
    said = _load_cache(cdir).get(str(file_id)) or {}
    return int(said.get("upto") or (1 if said else 0))


def _result(f: Paged, said: dict[str, Any], marks: list[Entry]) -> Survey:
    kind = said.get("kind") or guess_kind(f.path.suffix.lower(), f.pages)
    pace = float(said.get("pace") or 1.0)
    if marks:
        return Survey(kind, pace, marks, "bookmarks", whole=True, found=len(marks))
    told = [Entry(int(e["level"]), str(e["title"]), int(e["page"])) for e in said.get("entries") or []]
    if told:
        placed = place(told, f.pages, f.read)
        if placed.accepted:
            return Survey(kind, pace, placed.entries, "contents", whole=True, offset=placed.offset, found=placed.found)
        tried = probes(placed, len(f.pages))
    else:
        tried = []
    found = headings(f.pages[: f.ready])
    return Survey(kind, pace, found, "headings" if found else "none", probes=tried)
