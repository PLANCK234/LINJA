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

_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
_FORMULA = re.compile(r"\$[^$\n]{1,200}\$|\\(?:frac|sum|int|partial|sqrt|lim|prod|begin\{|mathbb|alpha|beta|theta)")
_CODE = re.compile(
    r"(?m)^\s*(?:#include|def |class |for\s*\(|while\s*\(|if\s*\(|return\b|int |void |printf|import )|[;{}]\s*$"
)
_ENDS_IN_NUMBER = re.compile(r"(?m)\S.*?[.·…\s]\s*\d{1,4}\s*$")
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


# ------------------------------------------------------------------ minutes


def page_minutes(pages: list[str], kind: str, pace: float, unknown: set[int] | None = None) -> list[float]:
    """Minutes for each page: words, formulas and code, times the difficulty, kept within the
    kind's limits. A page that could not be read counts as a plain page of its kind."""
    lo, hi = KINDS.get(kind, KINDS["other"])
    pace = min(PACE[1], max(PACE[0], pace))
    out = []
    for n, text in enumerate(pages, start=1):
        if unknown and n in unknown:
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
    return "目录" in head or "contents" in head or len(_ENDS_IN_NUMBER.findall(text)) >= 6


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


def verify(entries: list[Entry], pages: list[str], ready: int) -> list[Entry]:
    """The entries whose title is at the head of their page (or one near it), at the page where it
    was found. None unless enough of them are found: a wrong table is worse than none."""
    found: list[Entry] = []
    heads = [_norm(p[:MATCH_CHARS]) for p in pages]
    last = min(ready, len(pages))
    for e in entries:
        key = _key(e.title)
        if len(key) < 2 or not 1 <= e.page <= len(pages):
            continue
        near = [q for q in (e.page + d for d in (0, 1, -1, 2, -2)[: 2 * NEAR + 1]) if 1 <= q <= last]
        # The whole title (numbering too) first; its bare words only where the whole is not found,
        # since a word like "memory" also turns up in running text.
        whole = _norm(e.title)[:16]
        q = next((q for q in near if len(whole) >= 4 and whole in heads[q - 1]), None)
        if q is None:
            q = next((q for q in near if key in heads[q - 1]), None)
        if q is not None:
            found.append(Entry(max(1, min(3, e.level)), e.title.strip()[:160], q))
    found.sort(key=lambda e: (e.page, e.level))
    if len(found) < MIN_VERIFIED or len(found) * 2 < len(entries):
        return []
    return found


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
                            "required": ["level", "title", "page"],
                            "properties": {
                                "level": {"type": "integer"},
                                "title": {"type": "string"},
                                "page": {"type": "integer"},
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

    @property
    def text_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.pages[: self.ready], ensure_ascii=False).encode()).hexdigest()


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
    heads = [f"  [p. {n}] {' '.join(f.pages[n - 1].split())[:HEAD_CHARS]}" for n in range(1, f.ready + 1)]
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
    stale = [f for f in files if (cache.get(str(f.file_id)) or {}).get("hash") != f.text_hash and f.ready]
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
                    "kind": str(item.get("kind")) if item.get("kind") in KINDS else "",
                    "pace": float(item.get("pace") or 1.0),
                    "entries": [
                        {
                            "level": int(e.get("level") or 1),
                            "title": str(e.get("title") or ""),
                            "page": int(e.get("page") or 0),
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
        if said.get("hash") != f.text_hash:
            said = {}
        kind = said.get("kind") or guess_kind(f.path.suffix.lower(), f.pages)
        pace = float(said.get("pace") or 1.0)
        own = [e for e in marks[f.file_id] if e.page <= f.ready]
        if own:
            out[f.file_id] = Survey(kind, pace, own, "bookmarks")
            continue
        told = [Entry(int(e["level"]), str(e["title"]), int(e["page"])) for e in said.get("entries") or []]
        checked = verify(told, f.pages, f.ready) if told else []
        if checked:
            out[f.file_id] = Survey(kind, pace, checked, "contents")
            continue
        found = [e for e in headings(f.pages[: f.ready])]
        out[f.file_id] = Survey(kind, pace, found, "headings" if found else "none")
    return out
