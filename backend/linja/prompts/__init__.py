"""Built-in prompts shipped with LINJA (REQUIREMENTS §4.10, ARCHITECTURE §7).

Users plug in very different models, and distillation and question writing decide
the student's learning experience, so the Coach works from fixed, reviewable
prompt files instead of free-form instructions in code. ``coach/common.md`` is
put in front of every Coach task.

Placeholders are ``{name}``; only the names a caller passes are replaced, so the
JSON examples and LaTeX inside the prompts need no escaping.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent


@cache
def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").strip()


def fill(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def coach(task: str, subject: str = "", **values: str) -> str:
    """The full instruction for one Coach task: the shared rules, the subject's guidance
    for this task (ARCHITECTURE 9.1; empty when the course has no subject), the task."""
    guidance = f"\n\n{subject.strip()}" if subject.strip() else ""
    return fill(f"{_read('coach/common.md')}{guidance}\n\n{_read(f'coach/{task}.md')}", values)


def translator(task: str, **values: str) -> str:
    """One of the Translator's prompts (``translator/<task>.md``)."""
    return fill(_read(f"translator/{task}.md"), values)


def main(task: str, **values: str) -> str:
    """One of Main's prompts (``main/<task>.md``)."""
    return fill(_read(f"main/{task}.md"), values)


def searcher(task: str, **values: str) -> str:
    """One of the Searcher's prompts (``searcher/<task>.md``, REQUIREMENTS §4.1)."""
    return fill(_read(f"searcher/{task}.md"), values)


# ---------------------------------------------------------------- the subject library


@cache
def _library() -> dict[str, Any]:
    import json

    data: dict[str, Any] = json.loads((ROOT / "subjects.json").read_text(encoding="utf-8"))
    return data


def subjects() -> list[dict[str, str]]:
    return list(_library()["subjects"])


def areas() -> dict[str, dict[str, str]]:
    """The groups the subjects are listed in."""
    return dict(_library()["areas"])


def subject(subject_id: str) -> dict[str, str] | None:
    return next((s for s in subjects() if s["id"] == subject_id), None)


@cache
def _index() -> Any:
    from linja.prompts.similarity import Index

    return Index((s["id"], f"{s['en']} {s['zh']} {s['keywords']}") for s in subjects())


def subject_candidates(text: str, k: int = 5) -> list[tuple[str, float]]:
    """Soft retrieval: the subjects whose profiles are most like this course's text. None
    that share nothing with it: the first of a list of zeros would only look like an answer."""
    return [(sid, score) for sid, score in _index().search(text, k) if score > 0]


def subject_guidance(task: str, primary: str | None, secondary: list[str] | None = None) -> str:
    """The block the compiler puts into a Coach task: the "distill" guidance for knowledge
    points, the "questions" guidance for question writing, and the subject's pitfalls."""
    first = subject(primary) if primary else None
    if first is None:
        return ""
    field = "distill" if task == "points" else "questions"
    doing = "summarise knowledge" if field == "distill" else "write questions"
    lines = [
        f"Subject of this course: {first['en']}.",
        f"How to {doing} in this subject: {first[field]}",
        f"Typical mistakes students make here: {first['pitfalls']}",
    ]
    for sid in secondary or []:
        other = subject(sid)
        if other is not None:
            lines.append(f"The course also touches {other['en']}: {other[field]}")
    return "\n".join(lines)
