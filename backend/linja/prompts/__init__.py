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

ROOT = Path(__file__).parent


@cache
def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").strip()


def fill(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def coach(task: str, **values: str) -> str:
    """The full instruction for one Coach task: the shared rules, then the task."""
    return fill(f"{_read('coach/common.md')}\n\n{_read(f'coach/{task}.md')}", values)
