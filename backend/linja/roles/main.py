"""Main role (REQUIREMENTS §4.1): understand, classify, pick a pack, extract course
rules verbatim, organise the course library.
Never solves, never teaches (that is the Coach). Single text-in/JSON-out calls (ARCHITECTURE §7).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from linja.backends import BackendError, ChatBackend, Usage
from linja.packs.loader import data_block

CATEGORIES = ["coding", "math", "writing", "general"]
MAX_RELEVANT = 8

_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["item", "reason"],
    "properties": {"item": {"type": "string"}, "reason": {"type": "string"}},
}
_QUOTE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["source", "quote"],
    "properties": {"source": {"type": "string"}, "quote": {"type": "string"}},
}
ANALYSIS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "category",
        "summary",
        "deliverables",
        "can_start",
        "cannot_start_reason",
        "human_only",
        "ai_policy_excerpts",
        "rubric_excerpts",
        "extra_instructions",
        "referenced_files",
        "relevant_materials",
    ],
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "summary": {"type": "string"},
        "deliverables": {"type": "array", "items": {"type": "string"}},
        "can_start": {"type": "boolean"},
        "cannot_start_reason": {"type": "string"},
        "human_only": {"type": "array", "items": _ITEM},
        "ai_policy_excerpts": {"type": "array", "items": _QUOTE},
        "rubric_excerpts": {"type": "array", "items": _QUOTE},
        "extra_instructions": {"type": "string"},
        "referenced_files": {"type": "array", "items": {"type": "string"}},
        "relevant_materials": {"type": "array", "items": {"type": "string"}},
    },
}

ANALYZE_TASK = """You are the Main role of LINJA, a coursework assistant. Analyse ONE assignment. Do not solve it.
Do not run any commands; everything you need is below.

Return JSON with:
- category: one of coding, math, writing, general.
- summary: one sentence on what the assignment asks for.
- deliverables: the files or texts the student must hand in.
- can_start: false only if work cannot even begin (e.g. the task lives entirely on an external platform,
  or essential material is missing). Parts that need the student do NOT make can_start false.
  You see attachments and archive members by NAME only; their contents are not shown to you but WILL be
  available to the Solver. A file that is listed under "Attachment file names" (directly or inside an
  archive) is present, not missing. Do not set can_start to false because you could not read it.
- cannot_start_reason: why, or "" if can_start is true.
- human_only: parts that only the student can do (recording themselves, in-person work, real lab data,
  personal experience, signatures, peer review, logging into systems the AI cannot access).
- ai_policy_excerpts: every passage in the course data about the use of AI / generative AI tools,
  AI-use declarations, or academic integrity that applies to this assignment. COPY EACH PASSAGE EXACTLY,
  character for character, as one contiguous span of the source text; set source to the section title
  it came from (e.g. "Syllabus"). Do not summarise, translate, judge or merge passages. [] if none.
- rubric_excerpts: passages that state how THIS assignment is graded (rubric, grading criteria, weights),
  copied exactly with their section title as source. [] if none.
- referenced_files: exact names of course files the assignment tells the student to download or use
  (e.g. "starter.zip" in "download starter.zip from Files"), as written. [] if none.
- relevant_materials: ids (from the "Course library" listing) of at most 8 course files that would help
  to do THIS assignment well, e.g. the lecture slides on its topic or a required template. [] if none.
- extra_instructions: short, concrete guidance for the Solver specific to this assignment (format,
  constraints stated by the course, which grading criteria matter). Do not repeat the assignment text.
"""


@dataclass
class Analysis:
    category: str
    summary: str
    deliverables: list[str]
    can_start: bool
    cannot_start_reason: str
    human_only: list[dict[str, str]]
    ai_policy_excerpts: list[dict[str, str]]
    rubric_excerpts: list[dict[str, str]]
    extra_instructions: str
    referenced_files: list[str] = field(default_factory=list)
    relevant_materials: list[str] = field(default_factory=list)
    rejected_quotes: list[dict[str, str]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


def _content_key(s: str) -> str:
    # Letters and digits only: the same syllabus often exists as Canvas HTML and as a
    # DOCX, differing only in bullets, dashes and line breaks.
    return "".join(ch for ch in s.casefold() if ch.isalnum())


def dedupe_quotes(quotes: list[dict[str, str]]) -> list[dict[str, str]]:
    """Drop quotes whose content equals, or is contained in, an earlier or later one;
    the longest version wins and keeps its own source."""
    ordered = sorted(quotes, key=lambda q: -len(_content_key(q["quote"])))
    kept: list[dict[str, str]] = []
    for q in ordered:
        key = _content_key(q["quote"])
        if not any(key in _content_key(k["quote"]) for k in kept):
            kept.append(q)
    return [q for q in quotes if q in kept]  # original order


def verify_quotes(
    quotes: list[dict[str, str]], sources: dict[str, str]
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Keep only quotes that occur verbatim (modulo whitespace and case) in the
    supplied sources. A quote LINJA cannot find is never shown as the course's words."""
    corpus = {name: _norm(text) for name, text in sources.items()}
    kept: list[dict[str, str]] = []
    rejected: list[dict[str, str]] = []
    for q in quotes:
        needle = _norm(q.get("quote", ""))
        if len(needle) < 8:
            rejected.append(q)
            continue
        named = next((n for n in corpus if _norm(n) == _norm(q.get("source", ""))), None)
        hit = named if named and needle in corpus[named] else next((n for n, t in corpus.items() if needle in t), None)
        if hit is None:
            rejected.append(q)
        else:
            kept.append({"source": hit, "quote": q["quote"].strip()})
    return kept, rejected


def analyze(chat: ChatBackend, sections: list[tuple[str, str]]) -> Analysis:
    """``sections``: (title, text) pairs; the assignment first, then course materials."""
    _, block = data_block(sections)
    prompt = f"{ANALYZE_TASK}\n{block}\n"
    last_err: BackendError | None = None
    for _ in range(2):  # ARCHITECTURE §7: retry a failed structured output once
        try:
            result = chat.complete(prompt, ANALYSIS_SCHEMA)
            break
        except BackendError as err:
            last_err = err
    else:
        assert last_err is not None
        raise last_err
    d = result.data
    sources = dict(sections)
    policy, rej1 = verify_quotes(d["ai_policy_excerpts"], sources)
    rubric, rej2 = verify_quotes(d["rubric_excerpts"], sources)
    policy, rubric = dedupe_quotes(policy), dedupe_quotes(rubric)
    return Analysis(
        category=d["category"],
        summary=d["summary"],
        deliverables=d["deliverables"],
        can_start=d["can_start"],
        cannot_start_reason=d["cannot_start_reason"],
        human_only=d["human_only"],
        ai_policy_excerpts=policy,
        rubric_excerpts=rubric,
        extra_instructions=d["extra_instructions"],
        referenced_files=d["referenced_files"],
        relevant_materials=[str(x) for x in d.get("relevant_materials", [])][:MAX_RELEVANT],
        rejected_quotes=rej1 + rej2,
        usage=result.usage,
    )


CLASSIFY_TASK = """You are the Main role of LINJA. Sort course files into folders for the student.
Do not run any commands. For every item in the data below, choose exactly one category:
- syllabus: course outline, rules, grading schemes, rubrics, academic integrity or AI policies.
- announcements: announcements or news from the teacher.
- lectures: lecture slides, lecture notes, tutorial or lab sheets used in class.
- assignments: assignment or project briefs, starter code, templates, datasets for assignments.
- exams: exam information, past papers, practice or revision material.
- readings: textbook chapters, papers, articles to read.
- other: anything else.
Each item has a key, its file name, where it sits in the course (folder or module), and its first lines.
Return JSON {"items": [{"key": ..., "category": ...}]} with one entry per key, keys copied exactly.
"""


def classify_materials(chat: ChatBackend, items: list[dict[str, str]]) -> dict[str, str]:
    """Main sorts the course files rules could not place (ARCHITECTURE §6). Names
    and text are untrusted course content and go inside the data block."""
    from linja.library.catalog import CATEGORIES

    schema: dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["key", "category"],
                    "properties": {"key": {"type": "string"}, "category": {"type": "string", "enum": list(CATEGORIES)}},
                },
            }
        },
    }
    sections = [
        (f"Item {i['key']}", f"name: {i['name']}\nlocation: {i['location']}\nfirst lines:\n{i['text']}") for i in items
    ]
    _, block = data_block(sections)
    result = chat.complete(f"{CLASSIFY_TASK}\n{block}\n", schema)
    keys = {i["key"] for i in items}
    return {e["key"]: e["category"] for e in result.data["items"] if e["key"] in keys}
