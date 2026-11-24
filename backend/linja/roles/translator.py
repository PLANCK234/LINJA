"""Translator role (REQUIREMENTS §4.1, owner 2026-11-23): puts what the student reads into
the other language ahead of time. Translates only: it never adds, drops or judges
content, and never touches deliverables. Single text-in calls."""

from __future__ import annotations

import json
from typing import Any

from linja import prompts
from linja.backends import BackendError, ChatBackend, Usage
from linja.i18n import language_name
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


def _item_schema(fields: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {"key": {"type": "string"}}
    for name, value in fields.items():
        props[name] = {"type": "array", "items": {"type": "string"}} if isinstance(value, list) else {"type": "string"}
    item = {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {"items": {"type": "array", "items": item}},
    }


def content(
    chat: ChatBackend, kind: str, items: list[tuple[int, dict[str, Any]]], target: str
) -> tuple[dict[int, dict[str, Any]], Usage]:
    """Several knowledge points or questions in one call: id -> translated fields. Items
    the model left out are simply missing; the caller checks every field."""
    keys = {f"k{n}": ident for n, (ident, _) in enumerate(items, 1)}
    sections = [(f"k{n}", json.dumps(src, ensure_ascii=False)) for n, (_, src) in enumerate(items, 1)]
    _, block = data_block(sections)
    task = prompts.translator("content", language=language_name(target))
    data, usage = _structured(chat, f"{task}\n\nItems: {kind}.\n\n{block}\n", _item_schema(items[0][1]))
    got = {keys[str(x.get("key"))]: x for x in data.get("items", []) if str(x.get("key")) in keys}
    return got, usage


def document(chat: ChatBackend, text: str, target: str) -> tuple[str, Usage]:
    _, block = data_block([("Document", text)])
    result = chat.complete(f"{prompts.translator('document', language=language_name(target))}\n\n{block}\n")
    if not result.text.strip():
        raise BackendError("the translated document came back empty")
    return result.text.strip(), result.usage
