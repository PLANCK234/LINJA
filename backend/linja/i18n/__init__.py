"""User-facing strings. All Chinese copy lives in the JSON catalogs, never in code
(AGENTS.md code rules, DESIGN.md §8)."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

DEFAULT_LOCALE = "zh-CN"


@cache
def _catalog(locale: str) -> dict[str, str]:
    path = Path(__file__).with_name(f"{locale}.json")
    data: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
    return data


def t(key: str, locale: str = DEFAULT_LOCALE, **params: Any) -> str:
    """Look up ``key`` and format it. A missing key raises: silent fallbacks would
    ship untranslated or empty text to users."""
    template = _catalog(locale)[key]
    return template.format(**params) if params else template
