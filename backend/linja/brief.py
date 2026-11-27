"""Assignment brief (REQUIREMENTS §4.9.1, DESIGN "作业说明卡片"): the text to show,
highlighter spans, a cached Chinese translation by the Coach, and the files.

Highlights are hints only: rules mark what they can recognise (deadlines, file
names, marks, hard requirements, AI-use rules); the Coach adds phrases it judges
important when it translates. A phrase the Coach names is used only if it occurs
verbatim in the text, so a highlight never shows words the course did not write.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from linja.backends import ChatBackend
from linja.sources import html_text

Span = tuple[int, int]

_EN = [
    r"\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day\b(?:,?\s+(?:[A-Z][a-z]+\.?\s+\d{1,2}(?:st|nd|rd|th)?))?",
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,\s*\d{4})?",
    r"\b\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm|a\.m\.|p\.m\.)",
    r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?Z?)?",
    r"\b[\w\-]+\.(?:zip|pdf|py|ipynb|tex|md|docx?|txt|csv|pptx?|xlsx?|json|ya?ml)\b",
    r"\b\d+(?:\.\d+)?\s*(?:marks?|points?|pts)\b|\b\d+(?:\.\d+)?\s*%",
    r"\b(?:must(?: not)?|required|mandatory|individually|do not|don't|no late|late penalt\w*|deadline)\b",
    r"[^.\n]*\b(?:[Gg]enerative AI|ChatGPT|LLMs?|AI[- ]use|use of AI|AI tools?)\b[^.\n]*\.?",
]
_ZH = [
    r"\d+(?:\.\d+)?\s*分",
    r"\d{1,2}\s*月\s*\d{1,2}\s*日",
    r"\d{1,2}[:：]\d{2}",  # noqa: RUF001 - ASCII or full-width colon, both used in Chinese text
    r"\b[\w\-]+\.(?:zip|pdf|py|ipynb|tex|md|docx?|txt|csv|pptx?|xlsx?)\b",
    r"截止|必须|不得|禁止|独立完成|不接受迟交",
    r"[^。\n]*(?:生成式\s*AI|人工智能|AI\s*使用|ChatGPT)[^。\n]*。?",
]
_COMPILED = {"en": [re.compile(p) for p in _EN], "zh": [re.compile(p) for p in _ZH]}


def merge(spans: list[Span]) -> list[Span]:
    out: list[Span] = []
    for s, e in sorted(x for x in spans if x[1] > x[0]):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def rule_spans(text: str, lang: str) -> list[Span]:
    spans = [(m.start(), m.end()) for p in _COMPILED[lang] for m in p.finditer(text)]
    # Trim leading whitespace a sentence pattern may have picked up.
    trimmed = []
    for s, e in spans:
        while s < e and text[s].isspace():
            s += 1
        trimmed.append((s, e))
    return merge(trimmed)


def phrase_spans(text: str, phrases: list[str]) -> list[Span]:
    """Spans of phrases that occur verbatim; anything else is dropped."""
    spans = []
    for ph in phrases:
        ph = ph.strip()
        if len(ph) < 2:
            continue
        start = text.find(ph)
        while start != -1:
            spans.append((start, start + len(ph)))
            start = text.find(ph, start + len(ph))
    return spans


def source_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _translation_file(adir: Path) -> Path:
    return adir / ".linja" / "translation.zh.json"


def cached_translation(adir: Path, text: str) -> dict[str, Any] | None:
    p = _translation_file(adir)
    if not p.is_file():
        return None
    data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
    return data if data.get("source_hash") == source_hash(text) else None  # stale after a change


def build(conn: sqlite3.Connection, aid: int, origin: str | None) -> dict[str, Any]:
    a = conn.execute(
        "SELECT a.*, c.code AS course_code, c.name AS course_name FROM assignment a "
        "JOIN course c ON c.id = a.course_id WHERE a.id = ?",
        (aid,),
    ).fetchone()
    if a is None:
        raise LookupError(f"assignment {aid}")
    adir = Path(a["dir"])
    text = english_text(a, adir, origin)
    extra = cached_translation(adir, text)
    en_spans = rule_spans(text, "en") + (phrase_spans(text, extra["key_en"]) if extra else [])
    zh = None
    if extra:
        zh = {
            "text": extra["text"],
            "highlights": merge(rule_spans(extra["text"], "zh") + phrase_spans(extra["text"], extra["key_zh"])),
        }
    att = adir / "source" / "attachments"
    attachments = (
        [{"name": p.name, "size": p.stat().st_size} for p in sorted(att.iterdir()) if p.is_file()]
        if att.is_dir()
        else []
    )
    versions = [
        {
            "id": r["id"],
            "version": r["version"],
            "files": len(json.loads(r["manifest_json"] or "[]")),
            "created_at": r["created_at"],
        }
        for r in conn.execute(
            "SELECT * FROM artifact WHERE assignment_id = ? AND origin = 'ai' ORDER BY version", (aid,)
        )
    ]
    return {
        "id": a["id"],
        "title": a["title"],
        "course_code": a["course_code"],
        "course_name": a["course_name"],
        "due_at": a["due_at"],
        "lock_at": a["lock_at"],
        "submission_types": json.loads(a["submission_types"] or "[]"),
        "allowed_attempts": a["allowed_attempts"],
        "html_url": a["html_url"],
        "en": {"text": text, "highlights": merge(en_spans)},
        "zh": zh,
        "attachments": attachments,
        "ai_versions": versions,
    }


DOC_SUFFIXES = {".pdf", ".docx", ".md", ".txt"}
DOC_CHARS = 15_000  # per instruction document
DOCS_TOTAL = 30_000  # all instruction documents together (translation is one call)


def english_text(a: sqlite3.Row, adir: Path, origin: str | None) -> str:
    """The assignment as the student needs to read it: the Canvas description, then
    the instruction documents attached to it (owner, 2026-11-17: often the real task
    is in a PDF, and the Canvas text only says "see the PDF")."""
    if a["description_html"]:
        body = html_text.read_html(a["description_html"], origin).text.strip()
    else:
        md = adir / "source" / "assignment.md"
        body = md.read_text(encoding="utf-8").strip() if md.is_file() else ""
    parts, used = [body] if body else [], 0
    for name, text in attachment_documents(adir):
        piece = text[: max(0, min(DOC_CHARS, DOCS_TOTAL - used))]
        if not piece:
            break
        used += len(piece)
        parts.append(f"## {name}\n\n{piece}" + ("\n\n[...]" if len(piece) < len(text) else ""))
    return "\n\n".join(parts)


def attachment_documents(adir: Path) -> list[tuple[str, str]]:
    """Text of the readable attachments, cached under .linja (PDF parsing is slow)."""
    from linja.workspace.extract import extract_text

    att = adir / "source" / "attachments"
    if not att.is_dir():
        return []
    cache = adir / ".linja" / "attachment-text"
    out = []
    for p in sorted(att.iterdir()):
        if not p.is_file() or p.suffix.lower() not in DOC_SUFFIXES:
            continue
        stamp = f"{p.stat().st_size}-{int(p.stat().st_mtime)}"
        cached = cache / f"{p.name}.{stamp}.txt"
        if cached.is_file():
            text = cached.read_text(encoding="utf-8")
        else:
            text = extract_text(p).text.strip()
            cache.mkdir(parents=True, exist_ok=True)
            cached.write_text(text, encoding="utf-8")
        if text:
            out.append((p.name, text))
    return out


def translate(conn: sqlite3.Connection, aid: int, chat: ChatBackend, origin: str | None) -> dict[str, Any]:
    """The Translator translates once; the result is cached next to the run records."""
    from linja.roles import translator

    a = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid,)).fetchone()
    if a is None:
        raise LookupError(f"assignment {aid}")
    adir = Path(a["dir"])
    text = english_text(a, adir, origin)
    if cached_translation(adir, text) is None and text:
        data, _ = translator.translate(chat, a["title"], text)
        out = {
            "source_hash": source_hash(text),
            "text": data["text_zh"],
            "key_en": data["key_en"],
            "key_zh": data["key_zh"],
        }
        f = _translation_file(adir)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return build(conn, aid, origin)
