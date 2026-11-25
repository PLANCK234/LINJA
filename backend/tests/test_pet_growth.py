"""Growth uses scored practice and stays consistent across windows and restarts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from linja import pet_growth, services
from linja.learning import practice
from tests.conftest import H
from tests.test_learning import _seed_questions

NOW = datetime(2026, 11, 25, 23, 55, tzinfo=UTC)


def test_answers_and_due_review(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    with ctx.connect() as conn:
        course = _seed_questions(conn, tmp_path)
        questions = conn.execute("SELECT id, answer FROM question WHERE kind = 'choice' ORDER BY id LIMIT 3").fetchall()
        for q in questions:
            pid = practice.create(conn, "daily", course, [q["id"]])
            practice.record(conn, pid, q["id"], q["answer"], now=NOW)
        q = questions[0]
        pid = practice.create(conn, "daily", course, [q["id"]])
        practice.record(conn, pid, q["id"], q["answer"], now=NOW)
        assert pet_growth.view(conn, NOW)["affinity"] == 9
        assert pet_growth.view(conn, NOW)["stars"] == 1
        conn.execute(
            "INSERT INTO review_item (question_id, stage, due_at, streak, graduated, cause, analysis, updated_at) "
            "VALUES (?, 0, '2026-11-26T00:00:00Z', 0, 0, 'misconception', '', '2026-11-25T22:00:00Z')",
            (q["id"],),
        )
        before_due = practice.create(conn, "daily", course, [q["id"]])
        practice.record(conn, before_due, q["id"], "garbage", now=NOW)
        invalid = practice.pending(conn, before_due, 1)[0]
        practice.apply_check(conn, invalid["id"], {"correct": False, "error_type": "unanswered"}, NOW)
        fresh = conn.execute("SELECT id FROM question WHERE kind = 'fill' LIMIT 1").fetchone()[0]
        blank = practice.create(conn, "daily", course, [fresh])
        practice.record(conn, blank, fresh, "", now=NOW)
        assert pet_growth.view(conn, NOW)["affinity"] == 9
        tomorrow = NOW + timedelta(days=1, minutes=5)
        due = practice.create(conn, "daily", course, [q["id"]])
        practice.record(conn, due, q["id"], q["answer"], now=tomorrow)
        state = pet_growth.view(conn, tomorrow)
        assert state["learning_days"] == 2 and state["stars"] == 2
        assert state["today_reviewed"] and state["memories"][0]["kind"] == "review"

    growth = client.get("/api/pet/growth", headers=H)
    assert growth.status_code == 200
    assert client.get("/api/pet", headers=H).json()["growth"]["learning_days"] == 2
    assert client.get("/api/pet/growth").status_code == 401
    assert client.post("/api/pet/growth/interactions/invalid", headers=H).status_code == 404


def test_two_windows_unlock_once_and_time_changes_do_not_reset_credits(ctx: services.Context, tmp_path: Path) -> None:
    with ctx.connect() as conn:
        assert not pet_growth.unlock(conn, "study_bow", NOW)["skills"][0]["unlocked"]
        assert pet_growth.interact(conn, "pat", NOW)["affinity"] == 1
        assert pet_growth.interact(conn, "pat", NOW + timedelta(minutes=6))["affinity"] == 1
        assert pet_growth.interact(conn, "rps", NOW - timedelta(hours=23))["affinity"] == 1
        course = _seed_questions(conn, tmp_path)
        for question in conn.execute("SELECT id, answer FROM question WHERE kind = 'choice' LIMIT 3").fetchall():
            pid = practice.create(conn, "daily", course, [question["id"]])
            practice.record(conn, pid, question["id"], question["answer"], now=NOW)

    def unlock(_: int) -> int:
        with ctx.connect() as conn:
            return pet_growth.unlock(conn, "study_bow", NOW)["stars"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(unlock, range(2))) == [0, 0]
    with ctx.connect() as conn:
        state = pet_growth.view(conn, NOW + timedelta(days=6))
        assert state["skills"][0]["unlocked"] and not state["skills"][1]["unlocked"]
        assert state["mood"] == "calm"
        assert [entry["kind"] for entry in state["memories"]] == ["skill", "study"]
