"""Course library categories and rule-based classification (REQUIREMENTS §4.9,
ARCHITECTURE §6). Rules decide what they clearly can; everything else waits for
Main, which sees names and the first lines of text in one batch per sync.
"""

from __future__ import annotations

import re

from linja.i18n import t

# Order is the display order and also the folder set under <course>/资料/.
CATEGORIES = ("syllabus", "announcements", "lectures", "assignments", "exams", "readings", "other")

# Checked in this order: an "exam review lecture" is exam material, a "lab handout"
# for an assignment is assignment material. Plain "AI" is deliberately absent (it
# matches course codes); short tokens are bounded so "hw" does not match "show".
_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "syllabus",
        re.compile(
            r"syllabus|course[ _-]?(outline|info|guide)|rubric|grading|marking[ _-]?scheme|polic(y|ies)|handbook|"
            r"大纲|评分|课程(介绍|说明|信息)|考核|学术诚信",
            re.IGNORECASE,
        ),
    ),
    (
        "exams",
        re.compile(
            r"exam|mid[ _-]?term|\bfinal\b|quiz|mock|past[ _-]?paper|revision|cheat[ _-]?sheet|"
            r"考试|期中|期末|测验|复习|真题|模拟",
            re.IGNORECASE,
        ),
    ),
    (
        "assignments",
        re.compile(
            r"assignment|homework|\bhw[ _-]?\d|\bps[ _-]?\d|problem[ _-]?set|project|starter|template|"
            r"作业|习题|项目",
            re.IGNORECASE,
        ),
    ),
    (
        "lectures",
        re.compile(
            r"lecture|slides?\b|\blec[ _-]?\d|\bweek[ _-]?\d|\bw\d{1,2}\b|tutorial|\btut[ _-]?\d|"
            r"\blab[ _-]?\d|notes?\b|"
            r"课件|讲义|第.{1,3}[讲周课]|笔记",
            re.IGNORECASE,
        ),
    ),
    (
        "readings",
        re.compile(r"reading|paper|article|textbook|\bbook\b|chapter|阅读|文献|教材|论文", re.IGNORECASE),
    ),
]

_BY_KIND = {"announcement": "announcements", "syllabus": "syllabus", "front_page": "syllabus"}


def folder_name(category: str) -> str:
    """User-facing folder name, from the i18n file (AGENTS.md: user copy in i18n)."""
    return t(f"library.category.{category}")


def classify_by_rule(kind: str, title: str, location: str = "") -> str | None:
    """Category or None when only Main can tell. ``location`` is the Canvas folder
    path or module name, which teachers often name better than the files."""
    if kind in _BY_KIND:
        return _BY_KIND[kind]
    # The file's own name is the strongest signal, then where it sits.
    for hay in (title, location):
        for category, pattern in _RULES:
            if hay and pattern.search(hay):
                return category
    if kind == "assignment_file":
        return "assignments"
    return None
