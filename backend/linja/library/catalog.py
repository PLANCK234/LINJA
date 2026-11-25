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

from linja.i18n import disk
from linja.workspace.paths import safe_filename

# Bumped when the name rules change, so existing libraries are sorted again once.
RULES_VERSION = 4  # 4: every file in its category's own folder (2026-11-25)
CATEGORIES = ("syllabus", "slides", "other")  # owner, 2026-11-19: Main sorts files into these

SLIDE_EXT = {".pdf", ".ppt", ".pptx", ".key", ".odp"}

_BY_KIND = {"announcement": "syllabus", "syllabus": "syllabus", "front_page": "syllabus"}


def folder_name(category: str) -> str:
    """User-facing folder name, from the i18n file (AGENTS.md: user copy in i18n)."""
    return disk(f"library.category.{category}")


# REQUIREMENTS §4.9 名字说了算 (owner, 2026-11-21): most files say what they are in their
# name or folder. Words are matched on a normalised form ("lab_week10" -> "lab week",
# "Module2Session1" -> "module session"); Chinese is matched on the raw text.
_SYLLABUS = re.compile(r"\b(syllabus|outline)\b|大纲|课程介绍")
_OTHER = re.compile(
    r"\b(labs?|laborator(y|ies)|tutorials?|homeworks?|hw|assignments?|projects?|exams?|midterms?|quiz(zes)?|"
    r"solutions?|answers?|worksheets?|guidelines?|templates?|reviews?|rubrics?|handouts?|videos?|recordings?)\b"
    r"|作业|实验|项目|考试|答案|模板|样题|习题|复习"
)
_SLIDES = re.compile(
    r"\b(lectures?|lec|lect|slides?|week|wk|chapter|ch|sessions?|modules?|topics?|units?|ppt)\b"
    r"|课件|讲义|课堂|第.{1,3}[讲周章课节]"
)
_NUMBERED = re.compile(r"^\d{1,2}[\s_\-.]+[a-z]", re.IGNORECASE)  # "1_intro.pdf", "02-basics.pdf"


def _words(text: str) -> str:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)  # camelCase
    return re.sub(r"[^a-z一-鿿]+", " ", spaced.lower())


_OTHER_PLACE = re.compile(r"\btests?\b")  # a folder of in-class tests; as a title word it is too common


def classify_by_name(kind: str, title: str, location: str = "") -> str | None:
    """The category a file's name and folder make certain, or None for Main to judge.
    Canvas pages are not judged by name: their titles are headings, not file names."""
    by_kind = _BY_KIND.get(kind)
    if by_kind:
        return by_kind
    if kind != "file":
        return None
    stem = PurePath(title).stem
    name, where = _words(stem), _words(location)
    if _SYLLABUS.search(name):
        return "syllabus"
    if PurePath(title).suffix.lower() not in SLIDE_EXT:
        return "other"  # code, archives, notebooks, documents, media
    other_here = bool(_OTHER.search(where) or _OTHER_PLACE.search(where))
    if _OTHER.search(name):
        # "Intro and Lab1.ppt" in a Slides folder could be either: Main decides.
        return "other" if other_here or not _SLIDES.search(where) else None
    if _SLIDES.search(name) or _NUMBERED.match(stem):
        return "slides"
    if other_here:
        return "other"
    if _SLIDES.search(where):
        return "slides"
    return None


def classify_by_rule(kind: str, title: str, location: str = "") -> str | None:
    """What is certain without judgement: the text LINJA saves itself, and what a file's
    name or folder says (REQUIREMENTS §4.9). The rest is Main's call."""
    return classify_by_name(kind, title, location)


def fallback_category(title: str) -> str:
    """While Main cannot be asked: PDF and PPTX as slides, the rest as other. Marked
    pending, so Main judges it at the next sync."""
    return "slides" if PurePath(title).suffix.lower() in SLIDE_EXT else "other"


def subfolder(category: str, kind: str, location: str) -> PurePath:
    """Where inside the category folder a file goes: announcements get their own
    folder; labs keep the Canvas folder path so code stays runnable."""
    if kind == "announcement":
        return PurePath(disk("library.announcements_dir"))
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
