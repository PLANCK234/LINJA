"""Coach role (REQUIREMENTS §4.1, §4.6, §4.10): teaches the student. Writes the study
material of each assignment, and (``learning/``) the course knowledge base,
questions, checks of the student's answers and the weekly study packs. Never
touches deliverables, never submits. Single text-in calls.

The instructions live in ``linja/prompts/coach/`` (owner, 2026-11-19): users plug in
very different models, so distillation and question writing follow fixed,
reviewable prompts, and the code below only fills in data and checks the output.
"""

from __future__ import annotations

from typing import Any

from linja import prompts
from linja.backends import BackendError, ChatBackend, Usage
from linja.packs.loader import data_block


def distill(chat: ChatBackend, prompt: str) -> tuple[str, Usage]:
    """The prompt comes from the prompt compiler (packs/compiler.py)."""
    result = chat.complete(prompt)
    if not result.text.strip():
        raise BackendError("distillation returned empty text")
    return result.text, result.usage


def distill_task(language: str, pack_guidance: str) -> str:
    guidance = f"\nPack guidance:\n{pack_guidance.strip()}\n" if pack_guidance.strip() else ""
    return prompts.coach("distill", language=language, pack_guidance=guidance)


# ---------------------------------------------------------------- knowledge base
# REQUIREMENTS §4.10, ARCHITECTURE §7 "学习循环". Course text is untrusted data and
# always sits inside the data block.

_POINT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["chapter", "title", "body", "importance", "source"],
    "properties": {
        "chapter": {"type": "string"},
        "title": {"type": "string"},
        "body": {"type": "string"},
        "importance": {"type": "integer", "enum": [1, 2, 3]},
        "source": {"type": "string"},
    },
}
POINTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["points"],
    "properties": {"points": {"type": "array", "items": _POINT}},
}
QUESTION_KINDS = ["true_false", "fill", "code", "short_answer", "choice", "calculation"]
CODE_LANGUAGES = ["", "python", "javascript", "c", "cpp", "java"]
_TEXT = {"type": "string"}
_QUESTION = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "point", "kind", "stem", "options", "answer", "accept", "explanation", "difficulty",
        "language", "variant", "starter", "solution", "tests", "example",
    ],
    "properties": {
        "point": _TEXT,
        "kind": {"type": "string", "enum": QUESTION_KINDS},
        "stem": _TEXT,
        "options": {"type": "array", "items": _TEXT},
        "answer": _TEXT,
        "accept": {"type": "array", "items": _TEXT},
        "explanation": _TEXT,
        "difficulty": {"type": "integer", "enum": [1, 2, 3]},
        "language": {"type": "string", "enum": CODE_LANGUAGES},
        "variant": {"type": "string", "enum": ["", "write", "read_then_write"]},
        "starter": _TEXT,
        "solution": _TEXT,
        "tests": _TEXT,
        "example": _TEXT,
    },
}  # fmt: skip
QUESTIONS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["questions"],
    "properties": {"questions": {"type": "array", "items": _QUESTION}},
}
ERROR_TYPES = ["none", "misconception", "careless", "unanswered"]
CHECK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["key", "score", "correct", "error_type", "feedback", "analysis"],
                "properties": {
                    "key": _TEXT,
                    "score": {"type": "number", "minimum": 0, "maximum": 1},
                    "correct": {"type": "boolean"},
                    "error_type": {"type": "string", "enum": ERROR_TYPES},
                    "feedback": _TEXT,
                    "analysis": _TEXT,
                },
            },
        }
    },
}


def _structured(chat: ChatBackend, prompt: str, schema: dict[str, Any]) -> tuple[Any, Usage]:
    last: BackendError | None = None
    for _ in range(2):  # ARCHITECTURE §7: retry a failed structured output once
        try:
            r = chat.complete(prompt, schema)
            return r.data, r.usage
        except BackendError as err:
            last = err
    assert last is not None
    raise last


def extract_points(
    chat: ChatBackend,
    material: list[tuple[str, str]],
    existing_titles: list[str],
    language: str,
    focus: str = "",
    subject: str = "",
) -> tuple[list[dict[str, Any]], Usage]:
    """``focus``: what Main's learning plan or the student asked to stress. ``subject``:
    the prompt compiler's guidance for the course's subject (ARCHITECTURE 9.1)."""
    sections = list(material)
    if existing_titles:
        sections.append(("Existing knowledge points", "\n".join(existing_titles[:300])))
    _, block = data_block(sections)
    note = f"\nFocus for this material (from the learning plan; follow it): {focus.strip()}\n" if focus.strip() else ""
    task = prompts.coach("points", subject=subject, language=language, focus=note)
    data, usage = _structured(chat, f"{task}\n\n{block}\n", POINTS_SCHEMA)
    return list(data["points"]), usage


def make_questions(
    chat: ChatBackend,
    points: list[dict[str, Any]],
    existing: list[str],
    language: str,
    low_friction: list[str] | None = None,
    subject: str = "",
) -> tuple[list[dict[str, Any]], Usage]:
    """``points``: dicts with title, body and count (the adaptive target).
    ``low_friction``: titles of points the student skipped long answers on; asked
    mostly as true/false and fill-in (REQUIREMENTS §4.10, owner 2026-11-19)."""
    sections = [(f"Knowledge point: {p['title']} (count: {p['count']})", p["body"]) for p in points]
    if existing:
        sections.append(("Existing questions", "\n".join(existing[:200])))
    _, block = data_block(sections)
    note = ""
    if low_friction:
        names = "; ".join(low_friction[:20])
        note = (
            f"\nThe student skipped or barely answered long questions on these points: {names}. For these "
            "points write mostly true_false and fill questions.\n"
        )
    task = prompts.coach("questions", subject=subject, language=language, friction=note)
    data, usage = _structured(chat, f"{task}\n\n{block}\n", QUESTIONS_SCHEMA)
    return list(data["questions"]), usage


def lab_brief(chat: ChatBackend, sections: list[tuple[str, str]], language: str) -> tuple[str, Usage]:
    """A detailed description of a lab that has only code and a README (ARCHITECTURE 9.1)."""
    _, block = data_block(sections)
    result = chat.complete(f"{prompts.coach('lab', language=language)}\n\n{block}\n")
    if not result.text.strip():
        raise BackendError("the lab description came back empty")
    return result.text.strip(), result.usage


def check(chat: ChatBackend, items: list[dict[str, Any]], language: str) -> tuple[dict[str, dict[str, Any]], Usage]:
    """Grade a group of answers and say why wrong ones went wrong. ``items``: dicts
    with key and the facts listed in check.md. Returns results by key; items the
    model left out are missing (the caller keeps LINJA's own verdict for them)."""
    sections = []
    for it in items:
        lines = [f"key: {it['key']}", f"kind: {it['kind']}", f"stem:\n{it['stem']}"]
        if it.get("options"):
            lines.append("options:\n" + "\n".join(f"- {o}" for o in it["options"]))
        if it.get("example"):
            lines.append(f"example code shown to the student:\n{it['example']}")
        lines += [f"model answer:\n{it['answer']}", f"explanation:\n{it.get('explanation') or ''}"]
        if it.get("accept"):
            lines.append("accepted forms: " + "; ".join(it["accept"]))
        if it.get("solution"):
            lines.append(f"reference solution:\n{it['solution']}")
        if it.get("program_verdict") is not None:
            lines.append(f"LINJA's program verdict: {'correct' if it['program_verdict'] else 'wrong'}")
        if it.get("run") is not None:
            lines.append(f"test run: {it['run']}")
        lines.append(f"seconds spent: {it.get('seconds') if it.get('seconds') is not None else 'unknown'}")
        lines.append(f"student's answer:\n{it['given']}")
        sections.append((f"Item {it['key']}", "\n".join(lines)))
    _, block = data_block(sections)
    data, usage = _structured(chat, f"{prompts.coach('check', language=language)}\n\n{block}\n", CHECK_SCHEMA)
    known = {str(it["key"]) for it in items}
    return {str(r["key"]): r for r in data["items"] if str(r["key"]) in known}, usage


def weekly(
    chat: ChatBackend, course: str, week: str, sections: list[tuple[str, str]], language: str
) -> tuple[str, Usage]:
    """This week's study material, as Markdown (REQUIREMENTS §4.10 每周学习包)."""
    _, block = data_block(sections)
    task = prompts.coach("weekly", language=language, course=course, week=week)
    result = chat.complete(f"{task}\n\n{block}\n")
    if not result.text.strip():
        raise BackendError("weekly pack returned empty text")
    return result.text, result.usage


TRANSLATE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["text_zh", "key_en", "key_zh"],
    "properties": {
        "text_zh": {"type": "string"},
        "key_en": {"type": "array", "items": {"type": "string"}},
        "key_zh": {"type": "array", "items": {"type": "string"}},
    },
}


def translate(chat: ChatBackend, title: str, text: str) -> tuple[dict[str, Any], Usage]:
    _, block = data_block([("Title", title), ("Assignment", text)])
    task = prompts.coach("translate", language="Simplified Chinese")
    data, usage = _structured(chat, f"{task}\n\n{block}\n", TRANSLATE_SCHEMA)
    if not str(data.get("text_zh", "")).strip():
        raise BackendError("translation returned empty text")
    return data, usage


# ---------------------------------------------------------------- course chat
# REQUIREMENTS §4.10.0: the course window. The student's messages are their own
# requests (trusted); course text sits in the data block.

COURSE_CHAT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reply", "open_slides", "learn"],
    "properties": {
        "reply": _TEXT,
        "open_slides": {"type": "array", "items": {"type": "integer"}},
        "learn": {
            "type": "object",
            "additionalProperties": False,
            "required": ["wanted", "focus"],
            "properties": {"wanted": {"type": "boolean"}, "focus": _TEXT},
        },
    },
}


def course_chat(
    chat: ChatBackend,
    course: str,
    sections: list[tuple[str, str]],
    history: list[tuple[str, str]],
    language: str,
) -> tuple[dict[str, Any], Usage]:
    _, block = data_block(sections)
    names = {"user": "Student", "coach": "Coach", "main": "Main"}
    talk = "\n\n".join(f"{names.get(who, who)}: {text}" for who, text in history[-20:])
    task = prompts.coach("chat", language=language, course=course)
    result = chat.complete(f"{task}\n\n{block}\n\n## Conversation\n\n{talk}\n", COURSE_CHAT_SCHEMA)
    data = result.data if isinstance(result.data, dict) else None
    if data is None:  # a backend without structured output: keep the text, do nothing else
        data = {"reply": str(result.text), "open_slides": [], "learn": {"wanted": False, "focus": ""}}
    if not str(data.get("reply", "")).strip():
        raise BackendError("empty reply")
    return data, result.usage
