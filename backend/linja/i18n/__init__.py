"""User-facing strings. All copy lives in the JSON catalogs, never in code
(AGENTS.md code rules, DESIGN.md §8). English is the default, Chinese is complete
(owner, 2026-11-23); both catalogs have the same keys (tests/test_i18n.py).

What ends up on disk or in the database under a name must not change with the
language the student happens to look at, so folder and file names use ``disk()``."""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

LOCALES = {"en": "en", "zh": "zh-CN"}
DISK_LOCALE = "zh-CN"  # folder and file names; existing workspaces already use these

_current = "en"  # one student, one language at a time (ui.language)
_default = "en"  # what new content is written in (ui.default_language)


def set_language(lang: str) -> None:
    global _current
    if lang not in LOCALES:
        raise ValueError(f"unknown language {lang!r}")
    _current = lang


def language() -> str:
    """The language the student reads the interface in: ``en`` or ``zh``."""
    return _current


def set_default_language(lang: str) -> None:
    global _default
    if lang not in LOCALES:
        raise ValueError(f"unknown language {lang!r}")
    _default = lang


def default_language() -> str:
    """The language the Coach writes content in, whatever is shown right now; the
    Translator adds the other one (REQUIREMENTS §4.10.01, owner 2026-11-24)."""
    return _default


def locale_of(lang: str) -> str:
    return LOCALES[lang]


def language_name(lang: str) -> str:
    """How a prompt names the language ("English", "简体中文")."""
    return t("ai.output_language", LOCALES[lang])


@cache
def _catalog(locale: str) -> dict[str, str]:
    path = Path(__file__).with_name(f"{locale}.json")
    data: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
    return data


def t(key: str, locale: str | None = None, **params: Any) -> str:
    """Look up ``key`` and format it. A missing key raises: silent fallbacks would
    ship untranslated or empty text to users."""
    template = _catalog(locale or LOCALES[_current])[key]
    return template.format(**params) if params else template


def disk(key: str, **params: Any) -> str:
    """Copy used as a name on disk or kept in the database: the same whatever
    language is shown."""
    return t(key, DISK_LOCALE, **params)


@cache
def _patterns(prefix: str) -> list[tuple[str, re.Pattern[str]]]:
    out = []
    for locale in LOCALES.values():
        for key, template in _catalog(locale).items():
            if key.startswith(prefix):
                parts = re.split(r"\{(\w+)\}", template)
                regex = "".join(f"(?P<{p}>.+?)" if i % 2 else re.escape(p) for i, p in enumerate(parts))
                out.append((key, re.compile(regex, re.DOTALL)))
    return out


def relocalize(text: str, prefix: str, locale: str | None = None) -> str:
    """``text`` was rendered earlier from a catalog entry under ``prefix``, in either
    language; render it again in the wanted one. Anything else is returned unchanged."""
    for key, pattern in _patterns(prefix):
        m = pattern.fullmatch(text)
        if m:
            return t(key, locale, **m.groupdict())
    return text
