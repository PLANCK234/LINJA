"""Practice (REQUIREMENTS §4.10, ARCHITECTURE §7): daily drills, chapter sets, mock
exams, grading and the mistake book with spaced repetition.

Objective questions are graded by code (no AI quota); calculation and short answers
go to the Coach. Intervals: 1, 2, 4, 7, 15 days; a wrong answer goes back to the
first step; three correct answers in a row at the last step take a question out of
the mistake book.
"""

from __future__ import annotations

import json
import random
import sqlite3
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from linja.core.db import record_event, utcnow

INTERVAL_DAYS = (1, 2, 4, 7, 15)
GRADUATE_STREAK = 3
DAILY_REVIEW_CAP = 30
OBJECTIVE = {"choice", "true_false", "fill"}

# (question dict, student answer) -> {"score": 0..1, "correct": bool, "feedback": str}
Grader = Callable[[dict[str, Any], str], dict[str, Any]]


class PracticeError(ValueError):
    """The request does not fit the practice's state (e.g. already handed in)."""


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm(text: str) -> str:
    # Full-width and half-width forms compare equal; case and outer spaces do not matter.
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def grade_objective(kind: str, expected: str, given: str) -> bool:
    if kind == "true_false":
        truthy = {"true", "t", "yes", "对", "正确", "是", "√"}
        falsy = {"false", "f", "no", "错", "错误", "否", "00d7"}  # multiplication sign: "wrong"
        g = _norm(given)
        value = True if g in truthy else False if g in falsy else None
        return value is not None and value == (_norm(expected) == "true")
    return _norm(expected) == _norm(given)


def question_view(row: sqlite3.Row, reveal: bool = False) -> dict[str, Any]:
    q = {
        "id": row["id"],
        "course_id": row["course_id"],
        "kind": row["kind"],
        "stem": row["stem"],
        "options": json.loads(row["options_json"]),
        "difficulty": row["difficulty"],
        "point": row["source_hint"],
    }
    if reveal:
        q |= {"answer": row["answer"], "explanation": row["explanation"]}
    return q


def _due_reviews(conn: sqlite3.Connection, now: datetime, course_id: int | None) -> list[int]:
    sql = (
        "SELECT ri.question_id FROM review_item ri JOIN question q ON q.id = ri.question_id "
        "WHERE ri.graduated = 0 AND ri.due_at <= ? AND q.retired = 0"
    )
    params: list[Any] = [_iso(now)]
    if course_id is not None:
        sql += " AND q.course_id = ?"
        params.append(course_id)
    return [int(r[0]) for r in conn.execute(sql + " ORDER BY ri.due_at LIMIT ?", (*params, DAILY_REVIEW_CAP))]


def daily_plan(
    conn: sqlite3.Connection, now: datetime | None = None, low: int = 10, high: int = 40, seed: int | None = None
) -> list[int]:
    """Today's drill (ARCHITECTURE §7): every due review (up to 30), then new and
    weak-point questions 2:1, adapting the total to the review load (10-40)."""
    now = now or datetime.now(UTC)
    rng = random.Random(seed)
    review = _due_reviews(conn, now, None)
    total = max(low, min(high, len(review) + max(low, len(review) // 2)))
    room = max(0, total - len(review))
    unseen = [
        int(r[0])
        for r in conn.execute(
            "SELECT q.id FROM question q JOIN knowledge_point kp ON kp.id = q.knowledge_point_id WHERE q.retired = 0 "
            "AND NOT EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id) ORDER BY kp.importance DESC, q.id"
        )
    ]
    weak = [
        int(r[0])
        for r in conn.execute(
            "SELECT q.id FROM question q WHERE q.retired = 0 AND q.knowledge_point_id IN ("
            "  SELECT q2.knowledge_point_id FROM attempt a JOIN question q2 ON q2.id = a.question_id "
            "  WHERE a.correct = 0) "
            "AND NOT EXISTS (SELECT 1 FROM review_item ri WHERE ri.question_id = q.id AND ri.graduated = 0)"
        )
    ]
    weak = [q for q in weak if q not in review and q not in unseen]
    rng.shuffle(weak)
    n_new = min(len(unseen), room - min(len(weak), room // 3))
    picked = review + unseen[:n_new]
    picked += [q for q in weak if q not in picked][: room - n_new]
    return picked


def start(
    conn: sqlite3.Connection,
    kind: str,
    course_id: int | None = None,
    chapter: str | None = None,
    count: int = 20,
    time_limit_min: int = 0,
    now: datetime | None = None,
    daily_range: tuple[int, int] = (10, 40),
    seed: int | None = None,
) -> int:
    """Create a practice. ``daily`` spans all courses unless one is given."""
    rng = random.Random(seed)
    if kind == "daily":
        ids = daily_plan(conn, now, *daily_range, seed=seed)
        if course_id is not None:
            ids = [
                i
                for i in ids
                if conn.execute("SELECT course_id FROM question WHERE id = ?", (i,)).fetchone()[0] == course_id
            ]
        title = ""
    elif kind in ("chapter", "mock"):
        if course_id is None:
            raise PracticeError("a course is required")
        sql = (
            "SELECT q.id FROM question q JOIN knowledge_point kp ON kp.id = q.knowledge_point_id "
            "WHERE q.course_id = ? AND q.retired = 0"
        )
        params: list[Any] = [course_id]
        if kind == "chapter":
            if not chapter:
                raise PracticeError("a chapter is required")
            sql += " AND kp.chapter = ?"
            params.append(chapter)
        ids = [int(r[0]) for r in conn.execute(sql, params)]
        rng.shuffle(ids)
        ids = ids[: max(1, count)]
        title = chapter or ""
    else:
        raise PracticeError(f"unknown practice kind {kind!r}")
    if not ids:
        raise PracticeError("no questions yet")
    cur = conn.execute(
        "INSERT INTO practice (course_id, kind, title, question_ids_json, time_limit_min, started_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            course_id,
            kind,
            title,
            json.dumps(ids),
            time_limit_min if kind == "mock" else 0,
            _iso(now or datetime.now(UTC)),
        ),
    )
    pid = int(cur.lastrowid or 0)
    record_event(conn, "practice_started", "practice", pid, kind=kind, questions=len(ids))
    return pid


def view(conn: sqlite3.Connection, pid: int) -> dict[str, Any]:
    p = conn.execute("SELECT * FROM practice WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise LookupError(f"practice {pid}")
    ids = json.loads(p["question_ids_json"])
    finished = p["finished_at"] is not None
    attempts = {
        r["question_id"]: r for r in conn.execute("SELECT * FROM attempt WHERE practice_id = ?", (pid,)).fetchall()
    }
    questions = []
    for qid in ids:
        row = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
        a = attempts.get(qid)
        # Mock exams reveal answers only after hand-in (DESIGN "练习").
        reveal = a is not None and (p["kind"] != "mock" or finished)
        q = question_view(row, reveal)
        if a is not None:
            q["attempt"] = {
                "answer": a["answer"],
                "graded_by": a["graded_by"],
                "score": a["score"] if reveal else None,
                "correct": (None if a["correct"] is None else bool(a["correct"])) if reveal else None,
                "feedback": a["feedback"] if reveal else "",
            }
        questions.append(q)
    return {
        "id": p["id"],
        "kind": p["kind"],
        "course_id": p["course_id"],
        "title": p["title"],
        "time_limit_min": p["time_limit_min"],
        "started_at": p["started_at"],
        "finished_at": p["finished_at"],
        "score": p["score"],
        "questions": questions,
    }


def _schedule(conn: sqlite3.Connection, qid: int, correct: bool, now: datetime) -> None:
    item = conn.execute("SELECT * FROM review_item WHERE question_id = ?", (qid,)).fetchone()
    if item is None:
        if correct:
            return  # right the first time: not a mistake
        stage, streak = 0, 0
    elif correct:
        stage, streak = min(item["stage"] + 1, len(INTERVAL_DAYS) - 1), item["streak"] + 1
    else:
        stage, streak = 0, 0
    graduated = int(item is not None and correct and streak >= GRADUATE_STREAK and stage == len(INTERVAL_DAYS) - 1)
    due = _iso(now + timedelta(days=INTERVAL_DAYS[stage]))
    conn.execute(
        "INSERT INTO review_item (question_id, stage, due_at, streak, graduated, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (question_id) DO UPDATE SET stage = excluded.stage, due_at = excluded.due_at, "
        "streak = excluded.streak, graduated = excluded.graduated, updated_at = excluded.updated_at",
        (qid, stage, due, streak, graduated, _iso(now)),
    )


def answer(
    conn: sqlite3.Connection,
    pid: int,
    qid: int,
    given: str,
    grader: Grader | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    p = conn.execute("SELECT * FROM practice WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise LookupError(f"practice {pid}")
    if p["finished_at"] is not None:
        raise PracticeError("practice already handed in")
    if qid not in json.loads(p["question_ids_json"]):
        raise PracticeError("question is not part of this practice")
    if conn.execute("SELECT 1 FROM attempt WHERE practice_id = ? AND question_id = ?", (pid, qid)).fetchone():
        raise PracticeError("question already answered")
    q = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
    score: float | None
    correct: bool | None
    feedback = ""
    if q["kind"] in OBJECTIVE:
        correct = grade_objective(q["kind"], q["answer"], given)
        score, graded_by = (1.0 if correct else 0.0), "program"
    elif grader is not None:
        result = grader(question_view(q, reveal=True), given)
        score = max(0.0, min(1.0, float(result["score"])))
        correct, feedback, graded_by = bool(result["correct"]), str(result["feedback"]), "coach"
    else:
        score, correct, graded_by = None, None, "pending"
    conn.execute(
        "INSERT INTO attempt (question_id, practice_id, answer, graded_by, score, correct, feedback, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (qid, pid, given, graded_by, score, None if correct is None else int(correct), feedback, utcnow()),
    )
    if correct is not None:
        _schedule(conn, qid, correct, now)
    return next(x for x in view(conn, pid)["questions"] if x["id"] == qid)


def finish(conn: sqlite3.Connection, pid: int, now: datetime | None = None) -> dict[str, Any]:
    p = conn.execute("SELECT * FROM practice WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise LookupError(f"practice {pid}")
    if p["finished_at"] is None:
        n = len(json.loads(p["question_ids_json"]))
        total = conn.execute(
            "SELECT COALESCE(SUM(score), 0) FROM attempt WHERE practice_id = ? AND score IS NOT NULL", (pid,)
        ).fetchone()[0]
        score = round(100 * total / n, 1) if n else 0.0
        conn.execute(
            "UPDATE practice SET finished_at = ?, score = ? WHERE id = ?", (_iso(now or datetime.now(UTC)), score, pid)
        )
        record_event(conn, "practice_finished", "practice", pid, score=score)
    return view(conn, pid)


def mistakes(conn: sqlite3.Connection, course_id: int | None = None) -> list[dict[str, Any]]:
    sql = (
        "SELECT q.*, ri.due_at AS review_due, ri.stage, ri.streak FROM review_item ri "
        "JOIN question q ON q.id = ri.question_id WHERE ri.graduated = 0"
    )
    params: tuple[Any, ...] = ()
    if course_id is not None:
        sql += " AND q.course_id = ?"
        params = (course_id,)
    out = []
    for r in conn.execute(sql + " ORDER BY q.source_hint, ri.due_at", params):
        q = question_view(r, reveal=True)
        q |= {"review_due": r["review_due"], "stage": r["stage"], "streak": r["streak"]}
        out.append(q)
    return out


def summary(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, int]:
    """For "today" (DESIGN 今日的练习区)."""
    plan = daily_plan(conn, now)
    due = len(_due_reviews(conn, now or datetime.now(UTC), None))
    return {"today": len(plan), "reviews": due}
