"""Where the student is in the term (REQUIREMENTS §4.10 按学期阶段整理, owner 2026-11-27).

Someone who installs LINJA in week 12 does not need lecture 1 first; someone two weeks before the
final needs the final's material. Code reads the dates Canvas gives (the course's start, the
exams LINJA knows, the spread of due dates) and the day the student began with LINJA, and says
which stage it seems to be. It is a guess from dates only: Main reads it beside the announcements,
the syllabus and the assignments and decides the stage itself (roles/main.py PLAN_TASK, "stage")."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

ISO = "%Y-%m-%dT%H:%M:%SZ"
EXAM_SOON = timedelta(days=21)  # the last three weeks before an exam are for that exam
EARLY_WEEKS = 3

STAGES = ("before_term", "early", "middle", "late", "exam_soon", "after_exams", "own_pace")


@dataclass
class Phase:
    stage: str
    week: int | None = None  # week of the term, 1-based
    weeks: int | None = None  # how many weeks the term seems to have
    exam: tuple[str, str, int] | None = None  # the next exam: title, date, days left
    began: str | None = None  # the day the student began with LINJA

    def facts(self) -> str:
        """The stage as data for Main's prompt."""
        lines = [f"Stage: {self.stage}"]
        if self.week is not None:
            lines.append(f"Week of the term: {self.week}" + (f" of about {self.weeks}" if self.weeks else ""))
        if self.exam is not None:
            lines.append(f"Next exam: {self.exam[0]} on {self.exam[1]}, in {self.exam[2]} days")
        if self.began:
            lines.append(f"The student began with LINJA on {self.began}")
        return "\n".join(lines)


def _parse(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s[:19] + "Z", ISO).replace(tzinfo=UTC)
    except ValueError:
        return None


def judge(conn: sqlite3.Connection, course_id: int, now: datetime | None = None) -> Phase:
    now = now or datetime.now(UTC)
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        return Phase("own_pace")
    began_row = conn.execute("SELECT MIN(at) FROM event").fetchone()
    began = str(began_row[0])[:10] if began_row and began_row[0] else None
    from linja.learning.practice import upcoming_exams

    exams = [
        (str(r["title"]), _parse(r["at"]))
        for r in conn.execute(
            "SELECT title, at FROM course_exam WHERE course_id = ? AND dismissed = 0 ORDER BY at", (course_id,)
        )
    ]
    # Exams Main or the student added, and assignments whose title says exam (practice.py).
    soon = upcoming_exams(conn, now - timedelta(hours=12), course_id, days=366)
    upcoming = sorted(((str(e["title"]), at) for e in soon if (at := _parse(e["at"])) is not None), key=lambda x: x[1])
    exams += upcoming
    nxt = upcoming[0] if upcoming else None
    exam = (nxt[0], nxt[1].strftime("%Y-%m-%d"), max(0, (nxt[1] - now).days)) if nxt else None
    start = _parse(course["start_at"])
    if course["source"] == "self" and start is None:
        return Phase("own_pace", exam=exam, began=began)
    dues = [
        d
        for d in (
            _parse(r[0])
            for r in conn.execute(
                "SELECT due_at FROM assignment WHERE course_id = ? AND due_at IS NOT NULL", (course_id,)
            )
        )
        if d is not None
    ]
    # The term ends around its last exam, or else its last due date.
    ends = [at for _, at in exams if at is not None] or dues
    end = max(ends) if ends else None
    week = (now - start).days // 7 + 1 if start is not None else None
    weeks = (end - start).days // 7 + 1 if start is not None and end is not None and end > start else None
    if start is not None and now < start:
        stage = "before_term"
    elif nxt is not None and nxt[1] - now <= EXAM_SOON:
        stage = "exam_soon"
    elif end is not None and now > end + timedelta(days=1) and not upcoming:
        stage = "after_exams"
    elif week is not None and week <= EARLY_WEEKS:
        stage = "early"
    elif week is not None and weeks and week > weeks * 2 / 3:
        stage = "late"
    elif week is not None:
        stage = "middle"
    else:
        stage = "middle" if dues and min(dues) < now else "early"
    return Phase(stage, week, weeks, exam, began)
