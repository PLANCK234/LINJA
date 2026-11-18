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

CATEGORIES = ("syllabus", "slides", "labs", "other")

SLIDE_EXT = {".pdf", ".ppt", ".pptx", ".key", ".odp"}
CODE_EXT = {
    ".py", ".ipynb", ".m", ".r", ".jl", ".c", ".cc", ".cpp", ".h", ".hpp", ".java", ".js", ".ts", ".go", ".rs",
    ".sql", ".sh", ".ps1", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".npy", ".mat", ".h5", ".parquet",
}  # fmt: skip
CODE_COMPANIONS = {"readme.md", "requirements.txt", "environment.yml", "makefile", "setup.md"}

_SYLLABUS = re.compile(
    r"syllabus|course[ _-]?(outline|info|guide)|rubric|grading|marking[ _-]?scheme|polic(y|ies)|handbook|"
    r"大纲|评分|课程(介绍|说明|信息)|考核|学术诚信",
    re.IGNORECASE,
)
_LAB_PLACE = re.compile(
    r"\blabs?\b|lab[ _-]?\d|code|example|notebook|starter|tutorial|workshop|实验|代码|上机", re.IGNORECASE
)
_SLIDE_WORDS = re.compile(
    r"lecture|slides?\b|\blec[ _-]?\d|\bweek[ _-]?\d|\bw\d{1,2}\b|chapter|\bch[ _-]?\d|课件|讲义|第.{1,3}[讲周章]",
    re.IGNORECASE,
)

_BY_KIND = {"announcement": "syllabus", "syllabus": "syllabus", "front_page": "syllabus"}


def folder_name(category: str) -> str:
    """User-facing folder name, from the i18n file (AGENTS.md: user copy in i18n)."""
    return t(f"library.category.{category}")


def classify_by_rule(kind: str, title: str, location: str = "") -> str | None:
    """Category or None when only Main can tell. ``location`` is the Canvas folder
    path or module name, which teachers often name better than the files."""
    if kind in _BY_KIND:
        return _BY_KIND[kind]
    name = PurePath(title).name
    ext = PurePath(name).suffix.lower()
    if _SYLLABUS.search(name):
        return "syllabus"
    if ext in CODE_EXT or (name.lower() in CODE_COMPANIONS and _LAB_PLACE.search(location)):
        return "labs"
    if _LAB_PLACE.search(location) or _LAB_PLACE.search(name):
        return "labs" if ext not in SLIDE_EXT or _LAB_PLACE.search(name) else "slides"
    if ext in SLIDE_EXT and (_SLIDE_WORDS.search(name) or _SLIDE_WORDS.search(location)):
        return "slides"
    if _SYLLABUS.search(location):
        return "syllabus"
    if kind == "page" and _SLIDE_WORDS.search(f"{name} {location}"):
        return "other"
    if kind == "assignment_file":
        return "other"
    return None


def subfolder(category: str, kind: str, location: str) -> PurePath:
    """Where inside the category folder a file goes: announcements get their own
    folder; labs keep the Canvas folder path so code stays runnable."""
    if kind == "announcement":
        return PurePath(t("library.announcements_dir"))
    # Labs keep their folders so code runs; "other" keeps them because when LINJA cannot
    # tell what a file is, the teacher's own arrangement is the best order (owner, 2026-11-17).
    if category in ("labs", "other") and location and "·" not in location:
        parts = [safe_filename(p) for p in re.split(r"[\\/]+", location) if p.strip() and p not in (".", "..")]
        return PurePath(*parts[:6]) if parts else PurePath()
    return PurePath()


# Categories used before 2026-11-17, for migrating files already in the library.
LEGACY = {"announcements", "lectures", "assignments", "exams", "readings"}


def legacy_target(old: str, kind: str, title: str, location: str) -> str:
    rule = classify_by_rule(kind, title, location)
    if rule:
        return rule
    if old == "announcements":
        return "syllabus"
    if old == "lectures" and PurePath(title).suffix.lower() in SLIDE_EXT:
        return "slides"
    return "other"
