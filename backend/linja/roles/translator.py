"""Translator role (REQUIREMENTS §4.1, owner 2026-11-23): puts what the student reads into
the other language ahead of time. Translates only: it never adds, drops or judges
content, and never touches deliverables. Single text-in calls."""

from __future__ import annotations

from typing import Any

from linja import prompts
from linja.backends import BackendError, ChatBackend, Usage
from linja.packs.loader import data_block
from linja.roles.coach import _structured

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
    task = prompts.translator("assignment", language="Simplified Chinese")
    data, usage = _structured(chat, f"{task}\n\n{block}\n", TRANSLATE_SCHEMA)
    if not str(data.get("text_zh", "")).strip():
        raise BackendError("translation returned empty text")
    return data, usage
