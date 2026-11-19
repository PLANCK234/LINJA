"""Course library categories and rule-based classification (REQUIREMENTS §4.9,
ARCHITECTURE §6). Rules decide what they clearly can; everything else waits for
Main, which sees names and the first lines of text in one batch per sync.

Four categories (owner, 2026-11-17): the syllabus (announcements in a subfolder),
slides (the only kind read inside LINJA), labs and code (kept in their Canvas
folder structure), and everything else.
"""

from __future__ import annotations

import re
from pathlib import PurePath

from linja.i18n import t
from linja.workspace.paths import safe_filename

CATEGORIES = ("syllabus", "slides", "other")  # owner, 2026-11-19: Main sorts files into these

SLIDE_EXT = {".pdf", ".ppt", ".pptx", ".key", ".odp"}

_BY_KIND = {"announcement": "syllabus", "syllabus": "syllabus", "front_page": "syllabus"}


def folder_name(category: str) -> str:
    """User-facing folder name, from the i18n file (AGENTS.md: user copy in i18n)."""
    return t(f"library.category.{category}")


def classify_by_rule(kind: str, title: str, location: str = "") -> str | None:
    """Only what is certain without judgement: the text LINJA saves itself (syllabus,
    home page, announcements) belongs to the syllabus. Every file is Main's call
    (REQUIREMENTS §4.9, 2026-11-19)."""
    return _BY_KIND.get(kind)


def fallback_category(title: str) -> str:
    """While Main cannot be asked: PDF and PPTX as slides, the rest as other. Marked
    pending, so Main judges it at the next sync."""
    return "slides" if PurePath(title).suffix.lower() in SLIDE_EXT else "other"


def subfolder(category: str, kind: str, location: str) -> PurePath:
    """Where inside the category folder a file goes: announcements get their own
    folder; labs keep the Canvas folder path so code stays runnable."""
    if kind == "announcement":
        return PurePath(t("library.announcements_dir"))
    # Labs keep their folders so code runs; "other" keeps them because when LINJA cannot
    # tell what a file is, the teacher's own arrangement is the best order (owner, 2026-11-17).
    if category == "other" and location and "·" not in location:
        parts = [safe_filename(p) for p in re.split(r"[\\/]+", location) if p.strip() and p not in (".", "..")]
        return PurePath(*parts[:6]) if parts else PurePath()
    return PurePath()


# Categories used before 2026-11-19, for migrating files already in the library.
LEGACY = {"announcements", "lectures", "assignments", "exams", "readings", "labs"}


def legacy_target(old: str, kind: str, title: str, location: str) -> str:
    rule = classify_by_rule(kind, title, location)
    if rule:
        return rule
    if old == "announcements":
        return "syllabus"
    if old == "lectures" and PurePath(title).suffix.lower() in SLIDE_EXT:
        return "slides"
    return "other"
