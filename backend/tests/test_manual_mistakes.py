"""Manual saves must never invent attempts or depend on the Coach being available."""

from __future__ import annotations

import json
import sqlite3
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.backends import BackendError, ChatResult, Usage
from linja.core import db
from linja.learning import mistakes, practice
from linja.roles import coach
from tests.conftest import H, make_course


class FakeExplanation:
    name, model = "fake-explanation", "fake"

    def __init__(self) -> None:
        self.calls = 0
        self.prompt = ""
        self.error = False
        self.data: dict[str, Any] = {
            "summary": "Distinguish a strict inequality from equality.",
            "lesson": "## The rule\nCompare both values.\n\n## Solution\nTwo is greater than one.",
            "variants": [
                {
                    "point": "Comparison",
                    "kind": "true_false",
                    "stem": stem,
                    "options": [],
                    "answer": answer,
                    "accept": [],
                    "explanation": "Compare the two values.",
                    "difficulty": 1,
                    "language": "",
                    "variant": "",
                    "starter": "",
                    "solution": "",
                    "tests": "",
                    "example": "",
                }
                for stem, answer in [("3 > 2", "true"), ("2 > 2", "false")]
            ],
        }

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        assert schema is coach.MISTAKE_SCHEMA
        self.calls += 1
        self.prompt = prompt
        if self.error:
            raise BackendError("fake backend offline")
        return ChatResult(json.dumps(self.data), deepcopy(self.data), Usage())


def seed(conn: sqlite3.Connection, root: Path) -> tuple[int, int, int]:
    course = make_course(conn, root)
    point = conn.execute(
        "INSERT INTO knowledge_point (course_id, chapter, title, body, importance, source_hint, created_at, updated_at) "
        "VALUES (?, 'Unit 1', 'Comparison', 'Compare both sides.', 1, 'Synthetic notes', ?, ?)",
        (course["id"], db.utcnow(), db.utcnow()),
    ).lastrowid
    qid = int(
        conn.execute(
            "INSERT INTO question (course_id, knowledge_point_id, kind, stem, options_json, answer, explanation, "
            "difficulty, source_hint, created_at) VALUES (?, ?, 'true_false', '2 > 1', '[]', 'true', 'Compare.', 1, '', ?)",
            (course["id"], point, db.utcnow()),
        ).lastrowid
        or 0
    )
    pid = practice.create(conn, "daily", int(course["id"]), [qid])
    return int(course["id"]), pid, qid


def test_manual_save_is_idempotent_and_does_not_grade(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, pid, qid = seed(conn, tmp_path)
    mistakes.request(conn, qid, pid)
    conn.execute("UPDATE review_item SET stage = 2, streak = 1 WHERE question_id = ?", (qid,))
    mistakes.request(conn, qid, pid)
    assert conn.execute("SELECT COUNT(*) FROM attempt").fetchone()[0] == 0
    assert tuple(conn.execute("SELECT stage, streak FROM review_item").fetchone()) == (2, 1)
    assert practice.view(conn, pid)["questions"][0]["saved_to_mistakes"]
    chat = FakeExplanation()
    mistakes.generate(conn, qid, chat, "English", None)
    mistakes.request(conn, qid, pid)
    mistakes.generate(conn, qid, chat, "English", None)
    assert chat.calls == 1
    result = practice.mistakes(conn, cid)[0]
    assert result["detail"]["status"] == "done"
    assert len(result["detail"]["variants"]) == 2
    assert "Compare both sides." in chat.prompt
    assert "lesson" not in practice.view(conn, pid)["questions"][0]


@pytest.mark.parametrize("problem", ["offline", "count", "duplicate", "invalid", "empty"])
def test_failed_generation_preserves_save_and_retries(conn: sqlite3.Connection, tmp_path: Path, problem: str) -> None:
    _, pid, qid = seed(conn, tmp_path)
    mistakes.request(conn, qid, pid)
    chat = FakeExplanation()
    if problem == "offline":
        chat.error = True
    elif problem == "count":
        chat.data["variants"].pop()
    elif problem == "duplicate":
        chat.data["variants"][1] = chat.data["variants"][0]
    elif problem == "invalid":
        chat.data["variants"][0]["answer"] = "maybe"
    else:
        chat.data["lesson"] = ""
    mistakes.generate(conn, qid, chat, "English", None)
    assert mistakes.detail(conn, qid)["status"] == "failed"  # type: ignore[index]
    assert practice.mistakes(conn)[0]["id"] == qid
    mistakes.request(conn, qid)
    mistakes.generate(conn, qid, FakeExplanation(), "English", None)
    assert mistakes.detail(conn, qid)["status"] == "done"  # type: ignore[index]


def test_background_check_cannot_change_manual_save_to_slip(conn: sqlite3.Connection, tmp_path: Path) -> None:
    _, pid, qid = seed(conn, tmp_path)
    practice.record(conn, pid, qid, "false")
    mistakes.request(conn, qid, pid)
    aid = conn.execute("SELECT id FROM attempt").fetchone()[0]
    practice.apply_check(conn, aid, {"correct": False, "score": 0, "error_type": "careless"})
    assert practice.mistakes(conn)[0]["cause"] == "misconception"
    assert conn.execute("SELECT error_type FROM attempt").fetchone()[0] == "careless"


def test_automatic_mistake_can_be_manually_saved_for_an_explanation(conn: sqlite3.Connection, tmp_path: Path) -> None:
    _, pid, qid = seed(conn, tmp_path)
    practice.record(conn, pid, qid, "false")
    aid = conn.execute("SELECT id FROM attempt").fetchone()[0]
    practice.fail_check(conn, aid)
    assert not practice.view(conn, pid)["questions"][0]["saved_to_mistakes"]
    mistakes.request(conn, qid, pid)
    mistakes.generate(conn, qid, FakeExplanation(), "English", None)
    assert practice.view(conn, pid)["questions"][0]["saved_to_mistakes"]
    assert conn.execute("SELECT COUNT(*) FROM attempt").fetchone()[0] == 1


def test_save_rolls_back_if_detail_cannot_be_persisted(conn: sqlite3.Connection, tmp_path: Path) -> None:
    _, pid, qid = seed(conn, tmp_path)
    conn.execute(
        "CREATE TRIGGER reject_detail BEFORE INSERT ON mistake_detail "
        "BEGIN SELECT RAISE(ABORT, 'synthetic storage error'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        mistakes.request(conn, qid, pid)
    assert not practice.mistakes(conn)
    assert not conn.execute("SELECT 1 FROM mistake_detail").fetchone()


def test_api_save_validation_retry_and_resume(ctx: services.Context, client: TestClient, tmp_path: Path) -> None:
    conn = ctx.connect()
    _, pid, qid = seed(conn, tmp_path)
    chat = FakeExplanation()
    ctx.backend_factory = lambda cfg, scratch: chat
    route = f"/api/practice/{pid}/mistakes/{qid}"
    assert client.post(route).status_code == 401
    assert client.post(f"/api/practice/{pid}/mistakes/9999", headers=H).status_code == 404
    other = practice.create(conn, "daily", None, [9999])
    assert client.post(f"/api/practice/{other}/mistakes/{qid}", headers=H).status_code == 409
    mock = practice.create(conn, "mock", None, [qid])
    assert client.post(f"/api/practice/{mock}/mistakes/{qid}", headers=H).status_code == 409
    assert client.post(route, headers=H).status_code == 200
    assert client.post(route, headers=H).status_code == 200
    assert chat.calls == 1
    result = client.get("/api/practice/mistakes", headers=H).json()[0]
    assert result["detail"]["summary"] == chat.data["summary"]
    # Simulate a process ending before its worker completed. Reading resumes the work.
    conn.execute("UPDATE mistake_detail SET status = 'pending'")
    assert client.get("/api/practice/mistakes", headers=H).json()[0]["detail"]["status"] == "done"
    assert chat.calls == 2
    conn.execute("UPDATE mistake_detail SET status = 'failed'")
    assert client.post(f"/api/practice/mistakes/{qid}/retry", headers=H).status_code == 200
    assert chat.calls == 3
    conn.close()
