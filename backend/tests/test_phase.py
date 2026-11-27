"""Where the student is in the term decides what is organised first, and the instructor's stressed
topics get most of the questions (REQUIREMENTS §4.10, owner 2026-11-27)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from linja.core.db import utcnow
from linja.learning import batches, phase
from linja.roles import main as main_role

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _course(conn: sqlite3.Connection, start: datetime | None, source: str = "canvas") -> int:
    cur = conn.execute(
        "INSERT INTO course (source, external_id, name, code, term, dir, start_at) VALUES (?, ?, 'PDE', 'MATH3', "
        "'Fall', ?, ?)",
        (source, f"x{start}", str(Path("c")), _iso(start) if start else None),
    )
    return int(cur.lastrowid or 0)


def _exam(conn: sqlite3.Connection, cid: int, at: datetime, title: str = "Final exam") -> None:
    conn.execute(
        "INSERT INTO course_exam (course_id, title, at, source, created_at) VALUES (?, ?, ?, 'main', ?)",
        (cid, title, _iso(at), utcnow()),
    )


@pytest.mark.parametrize(
    ("start_days_ago", "exam_in_days", "stage"),
    [
        (-5, None, "before_term"),
        (10, 90, "early"),
        (40, 70, "middle"),
        (75, 30, "late"),
        (80, 14, "exam_soon"),
        (120, -10, "after_exams"),
    ],
)
def test_the_stage_follows_the_term(
    conn: sqlite3.Connection, start_days_ago: int, exam_in_days: int | None, stage: str
) -> None:
    cid = _course(conn, NOW - timedelta(days=start_days_ago))
    if exam_in_days is not None:
        _exam(conn, cid, NOW + timedelta(days=exam_in_days))
    p = phase.judge(conn, cid, NOW)
    assert p.stage == stage
    if stage == "exam_soon":
        assert p.exam is not None and p.exam[2] == 14 and "in 14 days" in p.facts()


def test_a_course_of_ones_own_goes_at_its_own_pace(conn: sqlite3.Connection) -> None:
    cid = _course(conn, None, source="self")
    assert phase.judge(conn, cid, NOW).stage == "own_pace"


def test_the_plan_is_told_the_stage_and_returns_the_stressed_topics() -> None:
    seen: list[str] = []

    class Main:
        def complete(self, prompt: str, schema: Any = None) -> Any:
            from linja.backends import ChatResult

            seen.append(prompt)
            data = {"order": [], "skip": [], "focus": [], "question_scale": 1, "supplements": [], "exams": [],
                    "report": "", "emphasis": [{"topic": "Separation of variables", "evidence": "sample exam Q1-Q3"}],
                    "stage": {"stage": "exam_soon", "why": "the announcement says the final is in two weeks"}}  # fmt: skip
            return ChatResult("", data)

    ctx = [("Where the student is in the term", "Stage: exam_soon\nNext exam: Final on 2026-12-11, in 14 days")]
    got, _ = main_role.plan_learning(Main(), "PDE", [{"key": "f1", "title": "Lecture 9", "category": "slides",
                                                      "chars": 900, "new": True, "lecture": 9}], ctx, False, "English")  # fmt: skip
    assert "exam_soon" in seen[0] and "lecture 9" in seen[0] and "Never skip sample exams" in seen[0]
    assert "can be wrong" in seen[0] and "decide yourself" in seen[0], "the dates are only a guess for Main"
    note = batches.emphasis_note(got["emphasis"])
    assert "Separation of variables" in note and "importance 3" in note
    assert batches.emphasis_note([]) == ""
