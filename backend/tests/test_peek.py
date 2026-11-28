"""Looking at the answer without typing, judging oneself, and the Coach's detailed explanation
(REQUIREMENTS §4.10 直接看答案、让 Coach 讲详细; owner 2026-11-28)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.backends import ChatResult
from linja.learning import explain, practice
from tests.conftest import H
from tests.test_learning import _seed_questions


def _one(conn: sqlite3.Connection, pid: int, kind: str) -> dict[str, Any]:
    return next(q for q in practice.view(conn, pid)["questions"] if q["kind"] == kind)


def test_the_answer_can_be_looked_at_and_the_student_judges_themselves(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    course_id = _seed_questions(conn, tmp_path)
    pid = practice.start(conn, "chapter", course_id, chapter="Sorting", count=100, seed=1)
    fill = _one(conn, pid, "fill")
    assert "answer" not in fill and not fill["peeked"]
    with pytest.raises(practice.PracticeError):
        practice.judge(conn, pid, fill["id"], True)  # looked first
    shown = practice.peek(conn, pid, fill["id"])
    assert shown["answer"] == "O(n log n)" and shown["explanation"] == "Halving." and "attempt" not in shown
    knew = practice.judge(conn, pid, fill["id"], True)
    assert knew["attempt"]["correct"] is True and knew["attempt"]["revealed"]
    assert practice.mistakes(conn, course_id) == [], "knew it: not a mistake"
    with pytest.raises(practice.PracticeError):
        practice.judge(conn, pid, fill["id"], False)  # once

    short = _one(conn, pid, "short_answer")
    practice.peek(conn, pid, short["id"])
    practice.judge(conn, pid, short["id"], False)
    [m] = practice.mistakes(conn, course_id)
    assert m["id"] == short["id"] and m["cause"] == "misconception", "not yet: back on the usual days"


def test_a_mock_exam_keeps_its_answers_until_handed_in(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id = _seed_questions(conn, tmp_path)
    pid = practice.start(conn, "mock", course_id, count=3, time_limit_min=30, seed=2)
    first = practice.view(conn, pid)["questions"][0]
    with pytest.raises(practice.PracticeError):
        practice.peek(conn, pid, first["id"])
    assert "answer" not in practice.view(conn, pid)["questions"][0]


class Teacher:
    def __init__(self, text: str = "Step 1 ... Step 2 ...") -> None:
        self.text, self.prompts = text, []  # type: ignore[var-annotated]

    def complete(self, prompt: str, schema: Any = None) -> ChatResult:
        self.prompts.append(prompt)
        if not self.text:
            raise RuntimeError("no AI")
        return ChatResult(self.text, None)


def test_the_coach_explains_a_question_in_detail(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id = _seed_questions(conn, tmp_path)
    teacher = Teacher("**The idea**: halving gives log n levels of n work.")
    ctx.backend_factory = lambda cfg, scratch: teacher
    p = client.post("/api/practice", json={"kind": "chapter", "course_id": course_id, "chapter": "Sorting", "count": 100}, headers=H).json()
    fill = next(q for q in p["questions"] if q["kind"] == "fill")
    client.post(f"/api/practice/{p['id']}/answer", json={"question_id": fill["id"], "answer": "O(n)"}, headers=H)
    r = client.post(
        f"/api/questions/{fill['id']}/explain", json={"asked": "why log n?", "practice_id": p["id"]}, headers=H
    )
    assert r.status_code == 202
    prompt = teacher.prompts[-1]
    assert "why log n?" in prompt and prompt.index("why log n?") < prompt.index("course-data-"), (
        "theirs, outside the data"
    )
    assert "O(n)" in prompt and "O(n log n)" in prompt, "their answer and the reference"
    shown = next(
        q for q in client.get(f"/api/practice/{p['id']}", headers=H).json()["questions"] if q["id"] == fill["id"]
    )
    assert shown["explained"] == {
        "status": "done",
        "text": "**The idea**: halving gives log n levels of n work.",
        "asked": "why log n?",
    }
    # Kept with the question: another practice shows it too, and a failure is said.
    teacher.text = ""
    client.post(f"/api/questions/{fill['id']}/explain", json={}, headers=H)
    assert explain.view(conn, fill["id"])["status"] == "failed"  # type: ignore[index]
    assert client.post("/api/questions/99999/explain", json={}, headers=H).status_code == 404


def test_looking_and_judging_through_the_api(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id = _seed_questions(conn, tmp_path)
    p = client.post("/api/practice", json={"kind": "chapter", "course_id": course_id, "chapter": "Sorting", "count": 100}, headers=H).json()
    fill = next(q for q in p["questions"] if q["kind"] == "fill")
    shown = client.post(f"/api/practice/{p['id']}/peek", json={"question_id": fill["id"]}, headers=H).json()
    assert shown["answer"] == "O(n log n)" and shown["peeked"] and shown["explained"] is None
    done = client.post(f"/api/practice/{p['id']}/judge", json={"question_id": fill["id"], "knew": True}, headers=H)
    assert done.status_code == 200 and done.json()["attempt"]["correct"] is True
    again = client.post(f"/api/practice/{p['id']}/judge", json={"question_id": fill["id"], "knew": False}, headers=H)
    assert again.status_code == 409
