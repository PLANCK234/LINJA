"""Practice (REQUIREMENTS §4.10, ARCHITECTURE §7): daily drills, chapter sets, mock
exams, weekly tests and pre-exam reviews; recording answers; the mistake book with
spaced repetition.

Answers are recorded at once. Objective questions are graded by code (no AI
quota); everything that needs the Coach (grading code and written answers, and
the analysis of wrong objective answers) is marked ``coach_status = 'pending'``
and checked in the background (services.start_check).

Why an answer was wrong decides what happens to it (owner, 2026-11-19): only a
misconception enters the mistake book (intervals 1, 2, 4, 7, 15 days; three
correct in a row at the last step takes it out); a careless slip comes back once,
the next day; an unanswered question (blank, "don't know", too lazy to type) is
not a mistake and does not count as correct.
"""

from __future__ import annotations

import json
import random
import re
import sqlite3
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from linja import params as rules
from linja import pet_growth
from linja.core.db import record_event
from linja.i18n import relocalize
from linja.learning import translate

INTERVAL_DAYS = (1, 2, 4, 7, 15)
GRADUATE_STREAK = 3
DAILY_REVIEW_CAP = 30
OBJECTIVE = {"choice", "true_false", "fill"}
LOW_FRICTION = ("true_false", "fill", "choice")
EXAM_WINDOW_DAYS = 14
EXAM_SET_SIZE = 30
KINDS = ("daily", "chapter", "mock", "weekly", "exam")
# Assignment titles that are exams (REQUIREMENTS §4.10 考前复习). "Final" alone is not
# enough: "Final Project Milestone" is coursework (seen on a real course); nor is a
# midterm project or report.
_NOT_EXAM_WORK = r"(?!\s*(?:project|report|paper|essay|presentation|proposal|assignment|milestone))"
EXAM_TITLE = re.compile(
    rf"\b(?:mid-?terms?{_NOT_EXAM_WORK}|final\s+exam(?:ination)?s?|exams?|examination)\b|期中考|期末考|考试",
    re.IGNORECASE,
)
# Main reads exam dates from the syllabus; a presentation or project it lists there is not
# an exam to revise for (2026-11-20: "期中项目展示" got an exam review). The student's own
# entries are always kept.
_COURSEWORK = re.compile(
    r"project|presentation|report|paper|essay|proposal|demo|poster|portfolio|展示|汇报|报告|项目|论文|答辩|海报",
    re.IGNORECASE,
)
_EXAM_WORD = re.compile(r"\b(?:exams?|examination|tests?|quiz(?:zes)?)\b|考试|测验|小测", re.IGNORECASE)


def counts_as_exam(title: str, source: str) -> bool:
    if source != "main":
        return True
    return not _COURSEWORK.search(title) or bool(_EXAM_WORD.search(title))


_NOT_AN_ANSWER = {
    "", "?", "??", "???", "idk", "i don't know", "i dont know", "dont know", "don't know", "no idea", "dunno",
    "不知道", "不会", "不清楚", "不懂", "没学过", "pass", "skip", "跳过", "-", "...", "…",
}  # fmt: skip


class PracticeError(ValueError):
    """The request does not fit the practice's state (e.g. already handed in)."""


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _norm(text: str) -> str:
    # Full-width and half-width forms compare equal; case and outer spaces do not matter.
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _tight(text: str) -> str:
    return "".join(_norm(text).split())


def is_blank(given: str) -> bool:
    """No real attempt: nothing, or a "don't know" of some kind."""
    return _norm(given).strip(" .。!！?？") in _NOT_AN_ANSWER or _norm(given) in _NOT_AN_ANSWER  # noqa: RUF001 - full-width punctuation


def _candidates(expected: str, accept: list[str]) -> list[str]:
    return [expected, *[a for a in accept if a.strip()]]


def _blank_parts(text: str) -> list[str]:
    return [p for p in re.split(r"\s*[|｜]\s*", text.strip())]  # noqa: RUF001 - full-width bar


def _fill_matches(expected: str, given: str) -> bool:
    want, got = _blank_parts(expected), _blank_parts(given)
    if len(want) != len(got):
        return _tight(expected) == _tight(given)
    return all(_norm(w) == _norm(g) or _tight(w) == _tight(g) for w, g in zip(want, got, strict=True))


def grade_objective(kind: str, expected: str, given: str, accept: list[str] | None = None) -> bool:
    if kind == "true_false":
        truthy = {"true", "t", "yes", "y", "1", "对", "正确", "是", "√", "✓"}
        falsy = {"false", "f", "no", "n", "2", "错", "错误", "否", "×", "✗"}  # noqa: RUF001 - check and cross marks
        g = _norm(given)
        value = True if g in truthy else False if g in falsy else None
        return value is not None and value == (_norm(expected) == "true")
    if kind == "fill":
        return any(_fill_matches(c, given) for c in _candidates(expected, accept or []))
    return _norm(expected) == _norm(given)


def _distance(a: str, b: str) -> int:
    """Edits between two answers, a swap of neighbours counting as one: the usual typo."""
    if abs(len(a) - len(b)) > 3:
        return 99
    d = [[i + j if i * j == 0 else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def first_cause(kind: str, expected: str, given: str, accept: list[str] | None = None) -> str:
    """LINJA's own first guess at why an objective answer is wrong (ARCHITECTURE §7
    错因); the Coach may revise it."""
    if is_blank(given):
        return "unanswered"
    if kind == "fill":
        g = _tight(given)
        for c in _candidates(expected, accept or []):
            want = _tight(c)
            if len(want) >= 3 and _distance(want, g) <= max(1, len(want) // 8):
                return "careless"
    return "misconception"


def _extra(row: sqlite3.Row) -> dict[str, Any]:
    try:
        data = json.loads(row["extra_json"] or "{}")
    except (KeyError, IndexError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def question_view(row: sqlite3.Row, reveal: bool = False) -> dict[str, Any]:
    extra = _extra(row)
    q: dict[str, Any] = {
        "id": row["id"],
        "course_id": row["course_id"],
        "kind": row["kind"],
        "stem": row["stem"],
        "options": json.loads(row["options_json"]),
        "difficulty": row["difficulty"],
        "point": row["source_hint"],
        "point_id": row["knowledge_point_id"],
        "origin": row["origin"],
        # The student skipped its knowledge point (REQUIREMENTS §4.10.2): shown greyed, not counted.
        "skipped": row["retired"] == 2,
    }
    if row["kind"] == "code":
        q["code"] = {
            "language": extra.get("language", ""),
            "variant": extra.get("variant", "write"),
            "starter": extra.get("starter", ""),
            "example": extra.get("example", ""),
            "verified": bool(extra.get("verified")),
        }
        if reveal:
            q["code"]["solution"] = extra.get("solution", "")
    if reveal:
        q |= {"answer": row["answer"], "explanation": row["explanation"], "accept": extra.get("accept", [])}
    return q


# ------------------------------------------------------------------ exams


def upcoming_exams(
    conn: sqlite3.Connection, now: datetime, course_id: int | None = None, days: int = EXAM_WINDOW_DAYS
) -> list[dict[str, Any]]:
    """Exams within ``days``: the ones Main read from the syllabus or the student
    added, and assignments whose title says exam (REQUIREMENTS §4.10)."""
    lo, hi = _iso(now), _iso(now + timedelta(days=days))
    out = [
        {"course_id": r["course_id"], "title": r["title"], "at": r["at"], "source": r["source"], "id": r["id"]}
        for r in conn.execute(
            "SELECT * FROM course_exam WHERE dismissed = 0 AND at >= ? AND at <= ?"
            + (" AND course_id = ?" if course_id is not None else "")
            + " ORDER BY at",
            (lo, hi, course_id) if course_id is not None else (lo, hi),
        )
        if counts_as_exam(r["title"], r["source"])
    ]
    for r in conn.execute(
        "SELECT id, course_id, title, due_at FROM assignment WHERE due_at >= ? AND due_at <= ?"
        + (" AND course_id = ?" if course_id is not None else ""),
        (lo, hi, course_id) if course_id is not None else (lo, hi),
    ):
        if EXAM_TITLE.search(r["title"] or ""):
            out.append(
                {
                    "course_id": r["course_id"],
                    "title": r["title"],
                    "at": r["due_at"],
                    "source": "assignment",
                    "id": None,
                }
            )
    return sorted(out, key=lambda e: e["at"])


# ------------------------------------------------------------------ choosing questions


def _due_reviews(conn: sqlite3.Connection, now: datetime, course_id: int | None) -> list[int]:
    exam_courses = {e["course_id"] for e in upcoming_exams(conn, now)}
    # Before an exam every open mistake of that course comes back now, due or not.
    pulled = (
        f" OR q.course_id IN ({','.join(str(int(c)) for c in exam_courses)})" if exam_courses else ""
    )  # ids are integers from the database
    sql = (
        "SELECT ri.question_id FROM review_item ri JOIN question q ON q.id = ri.question_id "
        f"WHERE ri.graduated = 0 AND q.retired = 0 AND (ri.due_at <= ?{pulled})"
    )
    params: list[Any] = [_iso(now)]
    if course_id is not None:
        sql += " AND q.course_id = ?"
        params.append(course_id)
    return [int(r[0]) for r in conn.execute(sql + " ORDER BY ri.due_at LIMIT ?", (*params, DAILY_REVIEW_CAP))]


def friction_points(conn: sqlite3.Connection, now: datetime | None = None) -> set[int]:
    """Knowledge points whose long questions the student left unanswered lately:
    they are asked in low-effort forms for a while (owner, 2026-11-19)."""
    since = _iso((now or datetime.now(UTC)) - timedelta(days=30))
    return {
        int(r[0])
        for r in conn.execute(
            "SELECT DISTINCT q.knowledge_point_id FROM attempt a JOIN question q ON q.id = a.question_id "
            "WHERE a.error_type = 'unanswered' AND a.created_at >= ? AND q.knowledge_point_id IS NOT NULL",
            (since,),
        )
    }


def _unseen(conn: sqlite3.Connection, now: datetime, course_id: int | None = None) -> list[int]:
    friction = friction_points(conn, now)
    rows = conn.execute(
        "SELECT q.id, q.kind, q.knowledge_point_id AS kp, kp.importance FROM question q "
        "JOIN knowledge_point kp ON kp.id = q.knowledge_point_id WHERE q.retired = 0 "
        "AND NOT EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id)"
        + (" AND q.course_id = ?" if course_id is not None else "")
        + " ORDER BY kp.importance DESC, q.id",
        (course_id,) if course_id is not None else (),
    ).fetchall()

    def key(r: sqlite3.Row) -> tuple[int, int]:
        hard = r["kp"] in friction and r["kind"] not in LOW_FRICTION
        return (-int(r["importance"]), int(hard))

    return [int(r["id"]) for r in sorted(rows, key=key)]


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
    unseen = _unseen(conn, now)
    weak = [
        int(r[0])
        for r in conn.execute(
            "SELECT q.id FROM question q WHERE q.retired = 0 AND q.knowledge_point_id IN ("
            "  SELECT q2.knowledge_point_id FROM attempt a JOIN question q2 ON q2.id = a.question_id "
            "  WHERE a.correct = 0 AND COALESCE(a.error_type, 'misconception') = 'misconception') "
            "AND NOT EXISTS (SELECT 1 FROM review_item ri WHERE ri.question_id = q.id AND ri.graduated = 0)"
        )
    ]
    weak = [q for q in weak if q not in review and q not in unseen]
    rng.shuffle(weak)
    n_new = min(len(unseen), room - min(len(weak), room // 3))
    picked = review + unseen[:n_new]
    picked += [q for q in weak if q not in picked][: room - n_new]
    return picked


def exam_set(conn: sqlite3.Connection, course_id: int, count: int = EXAM_SET_SIZE) -> list[int]:
    """The pre-exam review (REQUIREMENTS §4.10): every question that was ever a real
    mistake in this course, then other questions on those points, then the most
    important points."""
    mistakes = [
        int(r[0])
        for r in conn.execute(
            "SELECT q.id FROM review_item ri JOIN question q ON q.id = ri.question_id WHERE q.course_id = ? "
            "AND q.retired = 0 AND ri.cause = 'misconception' ORDER BY ri.graduated, ri.due_at",
            (course_id,),
        )
    ]
    related = [
        int(r[0])
        for r in conn.execute(
            "SELECT q.id FROM question q WHERE q.course_id = ? AND q.retired = 0 AND q.knowledge_point_id IN ("
            "  SELECT q2.knowledge_point_id FROM review_item ri JOIN question q2 ON q2.id = ri.question_id "
            "  WHERE q2.course_id = ? AND ri.cause = 'misconception') ORDER BY q.id",
            (course_id, course_id),
        )
    ]
    important = [
        int(r[0])
        for r in conn.execute(
            "SELECT q.id FROM question q JOIN knowledge_point kp ON kp.id = q.knowledge_point_id "
            "WHERE q.course_id = ? AND q.retired = 0 ORDER BY kp.importance DESC, q.difficulty DESC, q.id",
            (course_id,),
        )
    ]
    out: list[int] = []
    for qid in mistakes + related + important:
        if qid not in out:
            out.append(qid)
    return out[: max(len(mistakes), count)]


def create(
    conn: sqlite3.Connection,
    kind: str,
    course_id: int | None,
    ids: list[int],
    title: str = "",
    time_limit_min: int = 0,
    now: datetime | None = None,
) -> int:
    if kind not in KINDS:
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
    elif kind == "exam":
        if course_id is None:
            raise PracticeError("a course is required")
        ids = exam_set(conn, course_id, max(1, count))
        title = ""
    else:
        raise PracticeError(f"unknown practice kind {kind!r}")
    return create(conn, kind, course_id, ids, title, time_limit_min, now)


# ------------------------------------------------------------------ viewing


def peek(conn: sqlite3.Connection, pid: int, qid: int, now: datetime | None = None) -> dict[str, Any]:
    """The student looks at the answer without answering (REQUIREMENTS §4.10 直接看答案). Not in a mock
    exam before it is handed in. Returns the question as it is now shown."""
    p = _open_practice(conn, pid, qid)
    if p["kind"] == "mock" and p["finished_at"] is None:
        raise PracticeError("a mock exam shows its answers when it is handed in")
    conn.execute(
        "INSERT OR IGNORE INTO practice_peek (practice_id, question_id, created_at) VALUES (?, ?, ?)",
        (pid, qid, _iso(now or datetime.now(UTC))),
    )
    return next(x for x in view(conn, pid)["questions"] if x["id"] == qid)


def judge(conn: sqlite3.Connection, pid: int, qid: int, knew: bool, now: datetime | None = None) -> dict[str, Any]:
    """After looking at the answer, the student's own verdict: knew it (counts as right) or not yet
    (into the mistake book, back on the usual days)."""
    now = now or datetime.now(UTC)
    p = _open_practice(conn, pid, qid)
    if p["finished_at"] is not None:
        raise PracticeError("practice already handed in")
    if not conn.execute("SELECT 1 FROM practice_peek WHERE practice_id = ? AND question_id = ?", (pid, qid)).fetchone():
        raise PracticeError("look at the answer first")
    if conn.execute("SELECT 1 FROM attempt WHERE practice_id = ? AND question_id = ?", (pid, qid)).fetchone():
        raise PracticeError("question already answered")
    cur = conn.execute(
        "INSERT INTO attempt (question_id, practice_id, answer, seconds, graded_by, score, correct, error_type, "
        "coach_status, revealed, created_at) VALUES (?, ?, '', NULL, 'program', ?, ?, ?, 'none', 1, ?)",
        (qid, pid, 1.0 if knew else 0.0, int(knew), "none" if knew else "misconception", _iso(now)),
    )
    _settle(conn, int(cur.lastrowid or 0), now)
    return next(x for x in view(conn, pid)["questions"] if x["id"] == qid)


def _open_practice(conn: sqlite3.Connection, pid: int, qid: int) -> sqlite3.Row:
    p = conn.execute("SELECT * FROM practice WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise LookupError(f"practice {pid}")
    if qid not in json.loads(p["question_ids_json"]):
        raise PracticeError("question is not part of this practice")
    return p


def _detail(conn: sqlite3.Connection, qid: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM question_explain WHERE question_id = ?", (qid,)).fetchone()
    return None if row is None else {"status": row["status"], "text": row["text"], "asked": row["asked"]}


def _attempt_view(a: sqlite3.Row, reveal: bool) -> dict[str, Any]:
    run = json.loads(a["run_json"]) if a["run_json"] else None
    return {
        "answer": a["answer"],
        "seconds": a["seconds"],
        "graded_by": a["graded_by"],
        "checking": a["coach_status"] == "pending",
        "check_failed": a["coach_status"] == "failed",
        "score": a["score"] if reveal else None,
        "correct": (None if a["correct"] is None else bool(a["correct"])) if reveal else None,
        "error_type": a["error_type"] if reveal else None,
        "feedback": a["feedback"] if reveal else "",
        "analysis": a["analysis"] if reveal else "",
        "revealed": bool(a["revealed"]),
        "run": run if reveal else None,
    }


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
        # Mock exams reveal answers only after hand-in (DESIGN "练习"); elsewhere an answer looked at
        # without answering is shown too (直接看答案).
        peeked = (
            conn.execute("SELECT 1 FROM practice_peek WHERE practice_id = ? AND question_id = ?", (pid, qid)).fetchone()
            is not None
        )
        reveal = (a is not None or peeked) and (p["kind"] != "mock" or finished)
        q = question_view(row, reveal)
        q["peeked"] = peeked
        if reveal:
            q["explained"] = _detail(conn, qid)
        q["saved_to_mistakes"] = bool(
            conn.execute(
                "SELECT 1 FROM review_item ri JOIN mistake_detail d ON d.question_id = ri.question_id "
                "WHERE ri.question_id = ? AND ri.graduated = 0 AND d.manual = 1",
                (qid,),
            ).fetchone()
        )
        if a is not None:
            q["attempt"] = _attempt_view(a, reveal)
        questions.append(q)
    translate.add_question_tr(conn, questions)
    return {
        "id": p["id"],
        "kind": p["kind"],
        "course_id": p["course_id"],
        "title": relocalize(relocalize(p["title"], "pet.say.quizTitle"), "learning.week_"),
        "time_limit_min": p["time_limit_min"],
        "started_at": p["started_at"],
        "finished_at": p["finished_at"],
        "score": p["score"],
        "checking": sum(1 for a in attempts.values() if a["coach_status"] == "pending"),
        "questions": questions,
    }


# ------------------------------------------------------------------ answering


def record(
    conn: sqlite3.Connection,
    pid: int,
    qid: int,
    given: str,
    seconds: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Save one answer. Objective questions are graded at once; whatever needs the
    Coach is left ``pending`` for the background check."""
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
    extra = _extra(q)
    accept = [str(a) for a in extra.get("accept", [])] + translate.accepted_answer(conn, q)
    score: float | None
    correct: int | None
    if q["kind"] in OBJECTIVE:
        ok = grade_objective(q["kind"], q["answer"], given, accept)
        graded_by, score, correct = "program", (1.0 if ok else 0.0), int(ok)
        cause = "none" if ok else first_cause(q["kind"], q["answer"], given, accept)
        # A wrong answer gets the Coach's analysis; a blank one needs none.
        status = "pending" if cause in ("misconception", "careless") else "none"
    elif is_blank(given) or (q["kind"] == "code" and given.strip() == str(extra.get("starter", "")).strip()):
        graded_by, score, correct, cause, status = "program", 0.0, 0, "unanswered", "none"
    else:
        graded_by, score, correct, cause, status = "pending", None, None, None, "pending"
    secs = None if seconds is None else max(0, min(int(seconds), 24 * 3600))
    cur = conn.execute(
        "INSERT INTO attempt (question_id, practice_id, answer, seconds, graded_by, score, correct, error_type, "
        "coach_status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (qid, pid, given, secs, graded_by, score, correct, cause, status, _iso(now)),
    )
    if status == "none":
        _settle(conn, int(cur.lastrowid or 0), now)
    return next(x for x in view(conn, pid)["questions"] if x["id"] == qid)


def pending(conn: sqlite3.Connection, pid: int, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM attempt WHERE practice_id = ? AND coach_status = 'pending' ORDER BY id LIMIT ?", (pid, limit)
    ).fetchall()


def retry_failed(conn: sqlite3.Connection, pid: int) -> int:
    """The student pressed "check" again: Coach checks that failed before are retried."""
    return conn.execute(
        "UPDATE attempt SET coach_status = 'pending' WHERE practice_id = ? AND coach_status = 'failed'", (pid,)
    ).rowcount


def check_item(conn: sqlite3.Connection, attempt: sqlite3.Row) -> dict[str, Any]:
    """What the Coach is shown about one attempt (coach.check, prompts/coach/check.md)."""
    q = conn.execute("SELECT * FROM question WHERE id = ?", (attempt["question_id"],)).fetchone()
    extra = _extra(q)
    return {
        "key": str(attempt["id"]),
        "kind": q["kind"],
        "stem": q["stem"],
        "options": json.loads(q["options_json"]),
        "answer": q["answer"],
        "explanation": q["explanation"],
        "accept": extra.get("accept", []),
        "example": extra.get("example", ""),
        "solution": extra.get("solution", ""),
        "program_verdict": None if q["kind"] not in OBJECTIVE else bool(attempt["correct"]),
        "seconds": attempt["seconds"],
        "given": attempt["answer"],
        "run": None,
    }


def save_run(conn: sqlite3.Connection, attempt_id: int, run: dict[str, Any]) -> None:
    conn.execute("UPDATE attempt SET run_json = ? WHERE id = ?", (json.dumps(run, ensure_ascii=False), attempt_id))


def apply_check(conn: sqlite3.Connection, attempt_id: int, result: dict[str, Any], now: datetime | None = None) -> None:
    """Store the Coach's verdict. The program's verdict on choice and true/false
    stands; a fill-in answer may be accepted as an equivalent form."""
    now = now or datetime.now(UTC)
    a = conn.execute("SELECT * FROM attempt WHERE id = ?", (attempt_id,)).fetchone()
    kind = conn.execute("SELECT kind FROM question WHERE id = ?", (a["question_id"],)).fetchone()[0]
    said = str(result.get("error_type") or "")
    graded_by = a["graded_by"]
    if kind in ("choice", "true_false") or (kind == "fill" and (a["correct"] or not result.get("correct"))):
        correct, score = bool(a["correct"]), float(a["score"] or 0.0)
    elif kind == "fill":
        correct, score, graded_by = True, 1.0, "coach"  # an equivalent way of writing the answer
    else:
        score = max(0.0, min(1.0, float(result.get("score") or 0.0)))
        correct, graded_by = bool(result.get("correct")), "coach"
    if correct:
        cause = "none"
    elif said in ("misconception", "careless", "unanswered"):
        cause = said
    else:
        cause = a["error_type"] if a["error_type"] not in (None, "none") else "misconception"
    analysis = str(result.get("analysis") or "") if cause == "misconception" else ""
    conn.execute(
        "UPDATE attempt SET graded_by = ?, score = ?, correct = ?, error_type = ?, feedback = ?, analysis = ?, "
        "coach_status = 'done' WHERE id = ?",
        (graded_by, score, int(correct), cause, str(result.get("feedback") or ""), analysis, attempt_id),
    )
    _settle(conn, attempt_id, now)
    _refresh_score(conn, int(a["practice_id"]))


def fail_check(conn: sqlite3.Connection, attempt_id: int, now: datetime | None = None) -> None:
    """The Coach could not be reached: program-graded answers keep LINJA's verdict
    and first guess; the rest stays ungraded until the student checks again."""
    conn.execute("UPDATE attempt SET coach_status = 'failed' WHERE id = ?", (attempt_id,))
    a = conn.execute("SELECT * FROM attempt WHERE id = ?", (attempt_id,)).fetchone()
    if a["correct"] is not None:
        _settle(conn, attempt_id, now or datetime.now(UTC))


def _settle(conn: sqlite3.Connection, attempt_id: int, now: datetime) -> None:
    """Move the question in the mistake book according to the outcome and its cause."""
    a = conn.execute("SELECT * FROM attempt WHERE id = ?", (attempt_id,)).fetchone()
    if a is None or a["correct"] is None:
        return
    qid = a["question_id"]
    item = conn.execute("SELECT * FROM review_item WHERE question_id = ?", (qid,)).fetchone()
    if a["error_type"] != "unanswered" and not is_blank(a["answer"]):
        q = conn.execute("SELECT kind, options_json FROM question WHERE id = ?", (qid,)).fetchone()
        kind, given = q["kind"], _norm(a["answer"])
        if kind == "choice":
            valid = given in {_norm(option) for option in json.loads(q["options_json"])}
        elif kind == "true_false":
            valid = grade_objective(kind, "true", given) or grade_objective(kind, "false", given)
        else:
            valid = True
        if valid:
            pet_growth.record_study(conn, a, kind, item, now)
    days = rules.get(conn, "review.days")  # INTERVAL_DAYS unless Main or the student changed them
    last = len(days) - 1
    tomorrow = _iso(now + timedelta(days=days[0]))
    if a["correct"]:
        if item is None or item["graduated"]:
            return  # right the first time: not a mistake
        stage, streak = min(item["stage"] + 1, last), item["streak"] + 1
        graduated = item["cause"] == "careless" or (streak >= GRADUATE_STREAK and stage == last)
        conn.execute(
            "UPDATE review_item SET stage = ?, streak = ?, graduated = ?, due_at = ?, updated_at = ? "
            "WHERE question_id = ?",
            (stage, streak, int(graduated), _iso(now + timedelta(days=days[stage])), _iso(now), qid),
        )
        return
    cause = a["error_type"] or "misconception"
    manual = conn.execute("SELECT manual FROM mistake_detail WHERE question_id = ?", (qid,)).fetchone()
    if manual is not None and manual[0] and cause == "careless":
        cause = "misconception"
    open_item = item is not None and not item["graduated"]
    if cause == "unanswered" or (cause == "careless" and open_item):
        if open_item:  # still not mastered; ask again tomorrow, keep its place otherwise
            conn.execute(
                "UPDATE review_item SET streak = 0, due_at = ?, updated_at = ? WHERE question_id = ?",
                (tomorrow, _iso(now), qid),
            )
        return
    analysis = a["analysis"] or (item["analysis"] if item is not None and cause == "misconception" else "")
    conn.execute(
        "INSERT INTO review_item (question_id, stage, due_at, streak, graduated, cause, analysis, updated_at) "
        "VALUES (?, 0, ?, 0, 0, ?, ?, ?) ON CONFLICT (question_id) DO UPDATE SET stage = 0, due_at = excluded.due_at, "
        "streak = 0, graduated = 0, cause = excluded.cause, analysis = excluded.analysis, "
        "updated_at = excluded.updated_at",
        (qid, tomorrow, cause, analysis, _iso(now)),
    )


def _refresh_score(conn: sqlite3.Connection, pid: int) -> None:
    p = conn.execute("SELECT * FROM practice WHERE id = ?", (pid,)).fetchone()
    if p is None or p["finished_at"] is None:
        return
    ids = json.loads(p["question_ids_json"])
    # Questions on points skipped before they were answered do not count (REQUIREMENTS §4.10.2).
    unanswered_skips = conn.execute(
        f"SELECT COUNT(*) FROM question q WHERE q.id IN ({','.join('?' for _ in ids) or 'NULL'}) AND q.retired = 2 "
        "AND NOT EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id AND a.practice_id = ?)",
        (*ids, pid),
    ).fetchone()[0]
    n = len(ids) - unanswered_skips
    total = conn.execute(
        "SELECT COALESCE(SUM(score), 0) FROM attempt WHERE practice_id = ? AND score IS NOT NULL", (pid,)
    ).fetchone()[0]
    conn.execute("UPDATE practice SET score = ? WHERE id = ?", (round(100 * total / n, 1) if n else 0.0, pid))


def finish(conn: sqlite3.Connection, pid: int, now: datetime | None = None) -> dict[str, Any]:
    p = conn.execute("SELECT * FROM practice WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise LookupError(f"practice {pid}")
    if p["finished_at"] is None:
        conn.execute("UPDATE practice SET finished_at = ? WHERE id = ?", (_iso(now or datetime.now(UTC)), pid))
        _refresh_score(conn, pid)
        score = conn.execute("SELECT score FROM practice WHERE id = ?", (pid,)).fetchone()[0]
        record_event(conn, "practice_finished", "practice", pid, score=score)
    return view(conn, pid)


def mistakes(conn: sqlite3.Connection, course_id: int | None = None) -> list[dict[str, Any]]:
    from linja.learning.mistakes import detail

    sql = (
        "SELECT q.*, ri.due_at AS review_due, ri.stage, ri.streak, ri.cause, ri.analysis AS cause_analysis "
        "FROM review_item ri JOIN question q ON q.id = ri.question_id WHERE ri.graduated = 0"
    )
    params: tuple[Any, ...] = ()
    if course_id is not None:
        sql += " AND q.course_id = ?"
        params = (course_id,)
    out = []
    for r in conn.execute(sql + " ORDER BY ri.cause DESC, q.source_hint, ri.due_at", params):
        q = question_view(r, reveal=True)
        q |= {
            "review_due": r["review_due"],
            "stage": r["stage"],
            "streak": r["streak"],
            "cause": r["cause"],
            "analysis": r["cause_analysis"],
            "detail": detail(conn, int(r["id"])),
        }
        out.append(q)
    return translate.add_question_tr(conn, out)


def summary(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    """For "today" (DESIGN 今日的练习区)."""
    now = now or datetime.now(UTC)
    plan = daily_plan(conn, now)
    due = len(_due_reviews(conn, now, None))
    return {"today": len(plan), "reviews": due, "exams": upcoming_exams(conn, now)}
