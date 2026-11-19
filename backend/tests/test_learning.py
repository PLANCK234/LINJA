"""Learning loop (REQUIREMENTS §4.10, ARCHITECTURE §7): Coach batches, adaptive
question counts, grading and spaced repetition, over a fake Coach backend."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.backends import BackendError, ChatResult, Usage
from linja.learning import batches, practice
from linja.roles import coach
from linja.roles import main as main_role
from linja.scheduler.executor import LEARNING_OFFSET, Executor
from linja.scheduler.sync import LibraryOptions, sync_all
from tests.conftest import H
from tests.test_sync import FakeClient

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


class FakeCoach:
    """Answers by schema: knowledge points, questions (honouring "count"), grades."""

    name, model = "fake-coach", "coach-model"

    def __init__(self, points: list[dict[str, Any]] | None = None, tokens: int = 10) -> None:
        self.points = points or [
            {"chapter": "Sorting", "title": "Merge sort", "body": "Divide and conquer.", "importance": 3,
             "source": "Week 1 overview"},
            {"chapter": "Sorting", "title": "Stability", "body": "Equal keys keep order.", "importance": 1,
             "source": "Week 1 overview"},
        ]  # fmt: skip
        self.tokens = tokens
        self.calls: list[str] = []
        self.bad_questions = False
        # The Coach's check (prompts/coach/check.md): this for answers LINJA could not
        # grade itself; ``wrong_cause`` for answers LINJA's program found wrong.
        self.grade_reply: dict[str, Any] = {
            "score": 0.8, "correct": True, "error_type": "none", "feedback": "Good.", "analysis": "",
        }  # fmt: skip
        self.wrong_cause = "misconception"
        self.plan_reply: dict[str, Any] | None = None  # Main's learning plan; None: Main unavailable
        self.questions_extra: list[dict[str, Any]] = []  # added to every questions reply
        self.course_reply: dict[str, Any] = {  # the Coach in the course window
            "reply": "Merge sort splits, sorts and merges (Week 1 overview).",
            "open_slides": [],
            "learn": {"wanted": False, "focus": ""},
        }

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        usage = Usage(input_tokens=self.tokens, output_tokens=self.tokens)
        if schema is coach.POINTS_SCHEMA:
            self.calls.append("points")
            data: dict[str, Any] = {"points": self.points}
        elif schema is coach.QUESTIONS_SCHEMA:
            self.calls.append("questions")
            qs = []
            for title, count in _counts(prompt):
                for n in range(count + 1):  # one too many: LINJA must cap at the target
                    qs.append(
                        {"point": title, "kind": "choice", "stem": f"{title} Q{n}?", "options": ["A", "B", "C", "D"],
                         "answer": "Z" if self.bad_questions else "A", "explanation": "Because.", "difficulty": 2}
                    )  # fmt: skip
            data = {"questions": self.questions_extra + qs}
        elif schema is coach.CHECK_SCHEMA:
            self.calls.append("check")
            data = {"items": [self._checked(sec) for sec in prompt.split("### Item ")[1:]]}
        elif schema is coach.COURSE_CHAT_SCHEMA:
            self.calls.append("course_chat")
            data = self.course_reply
        elif schema is main_role.PLAN_SCHEMA:
            self.calls.append("plan")
            if self.plan_reply is None:
                raise BackendError("Main is offline")
            data = self.plan_reply
        elif schema is None:
            self.calls.append("weekly")
            return ChatResult("## This week\n\nMerge sort, again.", None, usage)
        else:
            raise AssertionError("unexpected call")
        return ChatResult(json.dumps(data), data, usage)

    def _checked(self, section: str) -> dict[str, Any]:
        key = section.split()[0]
        if "LINJA's program verdict: wrong" in section:
            return {"key": key, "score": 0, "correct": False, "error_type": self.wrong_cause,
                    "feedback": "Not quite.", "analysis": "You mixed up the cases."}  # fmt: skip
        return self.grade_reply | {"key": key}


def _counts(prompt: str) -> list[tuple[str, int]]:
    import re

    return [(m.group(1), int(m.group(2))) for m in re.finditer(r"### Knowledge point: (.+?) \(count: (\d+)\)", prompt)]


def _course_with_library(conn: sqlite3.Connection, tmp_path: Path) -> tuple[int, list[int]]:
    client = FakeClient()
    client.pages_list = [{"url": "week-1", "title": "Week 1 overview", "body": "<p>Merge sort and stability.</p>"}]
    rep = sync_all(conn, client, tmp_path / "ws", "ask", library=LibraryOptions())  # type: ignore[arg-type]
    (course_id, changed), *_ = rep.library_changed.items()
    return course_id, changed


def test_question_targets_adapt() -> None:
    assert batches.question_target(1, 0.0, False) == 2
    assert batches.question_target(3, 0.0, False) == 4
    assert batches.question_target(3, 0.5, False) == 5
    assert batches.question_target(2, 0.0, True) == 4


def test_batch_builds_points_and_adaptive_questions(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, changed = _course_with_library(conn, tmp_path)
    bid = batches.request(conn, course_id, "materials_changed", changed)
    assert batches.request(conn, course_id, "materials_changed", [changed[0]]) == bid  # merged, not duplicated
    chat = FakeCoach()
    row = batches.run_batch(conn, bid, chat)
    assert row["status"] == "done" and row["points_added"] == 2
    counts = dict(
        conn.execute(
            "SELECT kp.title, COUNT(q.id) FROM knowledge_point kp LEFT JOIN question q ON q.knowledge_point_id = kp.id "
            "GROUP BY kp.id"
        ).fetchall()
    )
    assert counts == {"Merge sort": 4, "Stability": 2}  # importance 3 -> 4, importance 1 -> 2
    page = conn.execute("SELECT learned_hash, content_hash FROM course_file WHERE title = 'Week 1 overview'").fetchone()
    assert page["learned_hash"] == page["content_hash"]
    kdir = Path(conn.execute("SELECT dir FROM course").fetchone()[0]) / "知识库"
    assert "## Merge sort" in (kdir / "Sorting.md").read_text("utf-8")

    # A second batch over the same material updates points instead of duplicating them.
    batches.run_batch(conn, batches.request(conn, course_id, "user", changed), chat)
    assert conn.execute("SELECT COUNT(*) FROM knowledge_point").fetchone()[0] == 2


def test_invalid_questions_are_dropped(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, changed = _course_with_library(conn, tmp_path)
    chat = FakeCoach()
    chat.bad_questions = True  # the answer is not one of the options
    batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), chat)
    assert conn.execute("SELECT COUNT(*) FROM question").fetchone()[0] == 0


def test_budget_stops_a_batch_as_partial(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, changed = _course_with_library(conn, tmp_path)
    chat = FakeCoach(tokens=1000)
    row = batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), chat, max_tokens=500)
    assert row["status"] == "partial"
    assert "questions" not in chat.calls  # points were extracted, then the budget was spent


def test_failed_batch_is_recorded_and_files_stay_unlearned(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, changed = _course_with_library(conn, tmp_path)

    class Broken(FakeCoach):
        def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
            raise BackendError("quota")

    row = batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), Broken())
    assert row["status"] == "failed" and "quota" in row["error"]
    assert conn.execute("SELECT COUNT(*) FROM course_file WHERE learned_hash IS NOT NULL").fetchone()[0] == 0


def _seed_questions(conn: sqlite3.Connection, tmp_path: Path) -> int:
    course_id, changed = _course_with_library(conn, tmp_path)
    batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), FakeCoach())
    conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, explanation, created_at) "
        "VALUES (?, 1, 'fill', 'Merge sort runs in ____ time.', 'O(n log n)', 'Halving.', 'x')",
        (course_id,),
    )
    conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, explanation, created_at) "
        "VALUES (?, 1, 'short_answer', 'Explain stability.', 'Equal keys keep order.', '', 'x')",
        (course_id,),
    )
    return course_id


@pytest.mark.parametrize(
    ("kind", "expected", "given", "ok"),
    [
        ("fill", "O(n log n)", "  o(N LOG N) ", True),
        ("fill", "O(n log n)", "Ｏ(n log n)", True),  # full-width letter
        ("fill", "O(n log n)", "O(n)", False),
        ("true_false", "true", "对", True),
        ("true_false", "false", "true", False),
        ("true_false", "true", "maybe", False),
        ("choice", "A", "A", True),
    ],
)
def test_objective_grading(kind: str, expected: str, given: str, ok: bool) -> None:
    assert practice.grade_objective(kind, expected, given) is ok


def _answer(
    conn: sqlite3.Connection, pid: int, qid: int, given: str, now: datetime, cause: str = "misconception"
) -> dict[str, Any]:
    """Record an answer and let a fake Coach judge whatever is waiting for it."""
    view = practice.record(conn, pid, qid, given, now=now)
    for a in practice.pending(conn, pid, 50):
        verdict = {"score": 0, "correct": False, "error_type": cause, "feedback": "", "analysis": "why"}
        practice.apply_check(conn, int(a["id"]), verdict, now=now)
    return view


def test_spaced_repetition_cycle(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id = _seed_questions(conn, tmp_path)
    qid = conn.execute("SELECT id FROM question WHERE kind = 'choice' ORDER BY id LIMIT 1").fetchone()[0]

    def drill(day: int, answer: str) -> None:
        pid = practice.start(conn, "chapter", course_id, "Sorting", count=100, now=NOW + timedelta(days=day))
        _answer(conn, pid, qid, answer, NOW + timedelta(days=day))

    drill(0, "A")  # right first time: not a mistake
    assert conn.execute("SELECT COUNT(*) FROM review_item").fetchone()[0] == 0
    drill(0, "B")  # wrong: into the mistake book, back tomorrow
    item = conn.execute("SELECT * FROM review_item WHERE question_id = ?", (qid,)).fetchone()
    assert (item["stage"], item["due_at"]) == (0, "2026-11-17T12:00:00Z")
    assert qid in practice.daily_plan(conn, NOW + timedelta(days=1))
    assert qid not in practice.daily_plan(conn, NOW)  # not due yet

    for day in range(1, 6):
        drill(day, "A")
    item = conn.execute("SELECT * FROM review_item WHERE question_id = ?", (qid,)).fetchone()
    assert item["stage"] == 4 and item["graduated"] == 1  # three right at the last step
    drill(6, "B")  # wrong again: back to step 0
    item = conn.execute("SELECT * FROM review_item WHERE question_id = ?", (qid,)).fetchone()
    assert (item["stage"], item["graduated"], item["streak"]) == (0, 0, 0)


def test_daily_plan_adapts_to_the_review_load(conn: sqlite3.Connection, tmp_path: Path) -> None:
    _seed_questions(conn, tmp_path)
    total = conn.execute("SELECT COUNT(*) FROM question").fetchone()[0]
    plan = practice.daily_plan(conn, NOW, low=3, high=40, seed=1)
    assert len(plan) == min(total, 3)
    assert len(set(plan)) == len(plan)


def test_mock_exam_hides_answers_until_handed_in(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id = _seed_questions(conn, tmp_path)
    pid = practice.start(conn, "mock", course_id, count=3, time_limit_min=30, seed=2)
    first = practice.view(conn, pid)["questions"][0]
    assert "answer" not in first
    after = practice.record(conn, pid, first["id"], "A")
    assert "answer" not in after and after["attempt"]["correct"] is None
    with pytest.raises(practice.PracticeError):
        practice.record(conn, pid, first["id"], "A")  # once per question
    done = practice.finish(conn, pid)
    assert done["score"] is not None and "answer" in done["questions"][0]
    with pytest.raises(practice.PracticeError):
        practice.record(conn, pid, done["questions"][1]["id"], "A")


def test_practice_api_with_coach_grading(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id = _seed_questions(conn, tmp_path)
    fake = FakeCoach()
    ctx.backend_factory = lambda cfg, scratch: fake

    assert client.post("/api/practice", json={"kind": "chapter"}, headers=H).status_code == 409  # no course
    r = client.post("/api/practice", json={"kind": "chapter", "course_id": course_id, "chapter": "Sorting",
                                           "count": 100}, headers=H)  # fmt: skip
    assert r.status_code == 201, r.text
    p = r.json()
    short = next(q for q in p["questions"] if q["kind"] == "short_answer")
    res = client.post(f"/api/practice/{p['id']}/answer", json={"question_id": short["id"], "answer": "x"}, headers=H)
    assert res.json()["attempt"]["checking"] is True  # answered at once; the Coach checks in the background
    graded = next(
        q for q in client.get(f"/api/practice/{p['id']}", headers=H).json()["questions"] if q["id"] == short["id"]
    )
    assert graded["attempt"]["graded_by"] == "coach" and graded["attempt"]["feedback"] == "Good."

    fill = next(q for q in p["questions"] if q["kind"] == "fill")
    res = client.post(f"/api/practice/{p['id']}/answer", json={"question_id": fill["id"], "answer": "O(n)"}, headers=H)
    assert res.json()["attempt"]["correct"] is False  # graded by code, at once
    [mistake] = client.get("/api/practice/mistakes", headers=H).json()
    assert mistake["id"] == fill["id"] and mistake["cause"] == "misconception"
    assert mistake["analysis"] == "You mixed up the cases."  # the Coach said why
    assert client.post(f"/api/practice/{p['id']}/finish", headers=H).json()["finished_at"]
    cards = client.get("/api/courses", headers=H).json()
    assert cards[0]["points"] == 2 and cards[0]["questions"] >= 6
    assert client.get(f"/api/courses/{course_id}/knowledge", headers=H).json()["chapters"][0]["name"] == "Sorting"
    lib = client.get(f"/api/courses/{course_id}/library", headers=H).json()
    page = next(f for f in lib["files"] if f["title"] == "Week 1 overview")
    assert "Merge sort" in client.get(f"/api/library/{page['id']}", headers=H).json()["text"]
    assert client.get("/api/library/9999", headers=H).status_code == 404


def test_coach_failure_keeps_the_answer_ungraded(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id = _seed_questions(conn, tmp_path)

    class Broken(FakeCoach):
        def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
            raise BackendError("offline")

    ctx.backend_factory = lambda cfg, scratch: Broken()
    p = client.post("/api/practice", json={"kind": "chapter", "course_id": course_id, "chapter": "Sorting",
                                           "count": 100}, headers=H).json()  # fmt: skip
    short = next(q for q in p["questions"] if q["kind"] == "short_answer")
    res = client.post(f"/api/practice/{p['id']}/answer", json={"question_id": short["id"], "answer": "x"}, headers=H)
    assert res.status_code == 200 and res.json()["attempt"]["graded_by"] == "pending"
    after = next(
        q for q in client.get(f"/api/practice/{p['id']}", headers=H).json()["questions"] if q["id"] == short["id"]
    )
    assert after["attempt"]["check_failed"] is True and after["attempt"]["graded_by"] == "pending"


def test_executor_runs_learning_after_runs_and_reviews(
    client: TestClient, ctx: services.Context, tmp_path: Path
) -> None:
    conn = ctx.connect()
    course_id, changed = _course_with_library(conn, tmp_path)
    bid = batches.request(conn, course_id, "materials_changed", changed)
    ctx.backend_factory = lambda cfg, scratch: FakeCoach()
    assert Executor(ctx).tick() == -LEARNING_OFFSET - bid
    assert conn.execute("SELECT status FROM learning_batch WHERE id = ?", (bid,)).fetchone()[0] == "done"
    assert Executor(ctx).tick() is None
    assert client.post(f"/api/courses/{course_id}/learn", headers=H).status_code == 202


def test_a_finished_run_feeds_the_knowledge_base(client: TestClient, ctx: services.Context) -> None:
    cfg = ctx.load_config()
    cfg.learning.auto = True
    ctx.save_config(cfg)
    aid = client.post("/api/assignments", json={"title": "Essay", "text": "x"}, headers=H).json()["id"]
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    assert Executor(ctx).tick() == aid
    batch = ctx.connect().execute("SELECT * FROM learning_batch").fetchone()
    assert batch["reason"] == "assignment_distilled" and json.loads(batch["files_json"])[0].endswith(".md")


def test_a_batch_gives_way_to_the_student_and_resumes(conn: sqlite3.Connection, tmp_path: Path) -> None:
    client = FakeClient()
    client.pages_list = [
        {"url": f"p{i}", "title": f"Week {i} notes", "body": f"<p>{'Topic text. ' * 1200}</p>"} for i in range(1, 4)
    ]
    rep = sync_all(conn, client, tmp_path / "ws", "ask", library=LibraryOptions())  # type: ignore[arg-type]
    (course_id, changed), *_ = rep.library_changed.items()
    bid = batches.request(conn, course_id, "materials_changed", changed)
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    total = len(batches._chunks(batches._material(conn, course, changed)))
    assert total > 2
    chat = FakeCoach()
    waiting = iter([True])  # the student queues something after the first chunk
    row = batches.run_batch(conn, bid, chat, should_yield=lambda: next(waiting, False))
    assert row["status"] == "pending"
    # A file counts as learned only once all its pieces are done (none yet after one chunk).
    assert conn.execute("SELECT COUNT(*) FROM course_file WHERE learned_hash IS NOT NULL").fetchone()[0] == 0
    assert chat.calls.count("points") == 1  # paused after the first chunk
    row = batches.run_batch(conn, bid, chat)
    assert row["status"] == "done"
    # Finished files are never redone; at most the one interrupted file starts over.
    assert total <= chat.calls.count("points") <= total + 1
    assert row["points_added"] >= 2
