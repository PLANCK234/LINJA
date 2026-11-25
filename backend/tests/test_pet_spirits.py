"""Spirits and challenges (REQUIREMENTS 桌宠养成): an ordinary practice with a score on top."""

import random
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from linja import pet_growth, pet_spirits, services
from tests.conftest import H
from tests.test_learning import _seed_questions

NOW = datetime(2026, 11, 25, 12, 0).astimezone().astimezone(UTC)
RNG = random.Random(3)


@pytest.fixture
def course(conn: sqlite3.Connection, tmp_path: Path) -> int:
    return _seed(conn, tmp_path)


def _seed(conn: sqlite3.Connection, tmp_path: Path) -> int:
    course_id = _seed_questions(conn, tmp_path)
    conn.execute("UPDATE course SET current = 1 WHERE id = ?", (course_id,))
    conn.execute("DELETE FROM question")
    conn.execute("DELETE FROM knowledge_point WHERE id != 1")
    conn.execute("UPDATE knowledge_point SET importance = 2 WHERE id = 1")
    for i in range(8):
        _question(conn, course_id, 1, f"q{i}")
    return course_id


def _question(conn: sqlite3.Connection, course_id: int, point: int | None, stem: str, kind: str = "true_false") -> None:
    conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, explanation, created_at) "
        "VALUES (?, ?, ?, ?, 'true', 'why', 'x')",
        (course_id, point, kind, stem),
    )


def _play(conn: sqlite3.Connection, battle: dict, answers: list[str], now: datetime) -> dict:
    state = battle
    for i, given in enumerate(answers):
        state = pet_spirits.answer(conn, battle["id"], given, now + i * timedelta(seconds=5))
        if state["status"] != "open":
            break
    return state


def test_map_hides_names_until_met(conn: sqlite3.Connection, course: int) -> None:
    (region,) = pet_spirits.regions(conn)
    assert sum(u["total"] for u in region["units"]) == 1 and sum(u["met"] for u in region["units"]) == 0
    (spirit,) = pet_spirits.collection(conn)[0]["spirits"]
    assert spirit["state"] == "unknown" and "title" not in spirit
    pet_spirits.encounter(conn, course, None, NOW, RNG)
    (spirit,) = pet_spirits.collection(conn)[0]["spirits"]
    assert spirit["state"] == "met" and spirit["title"]


def test_win_makes_friends_and_a_run_hits_twice(conn: sqlite3.Connection, course: int) -> None:
    battle = pet_spirits.encounter(conn, course, None, NOW, RNG)
    assert battle["foe"] == 3 and battle["hearts"] == 3 and "answer" not in battle["question"]
    first = pet_spirits.answer(conn, battle["id"], "true", NOW)
    assert first["last"] == {**first["last"], "correct": True, "hit": 1} and first["foe"] == 2
    assert first["last"]["question"]["answer"] == "true"
    done = _play(conn, battle, ["true", "true"], NOW + timedelta(minutes=1))
    assert done["status"] == "won" and done["won"] == {"friend": True, "mastered": False, "counted": True}
    assert done["spirit"]["friend"] and done["question"] is None
    assert conn.execute("SELECT COUNT(*) FROM attempt").fetchone()[0] == 3
    assert conn.execute("SELECT finished_at FROM practice").fetchone()[0]
    state = pet_growth.view(conn, NOW + timedelta(minutes=2))
    assert state["stars"] >= 1 and any(m["kind"] == "friend" for m in state["memories"])
    with pytest.raises(pet_growth.Refused, match="over"):
        pet_spirits.answer(conn, battle["id"], "true", NOW)


def test_a_run_of_three_counts_double(conn: sqlite3.Connection, course: int) -> None:
    conn.execute("UPDATE knowledge_point SET importance = 3")
    battle = pet_spirits.encounter(conn, course, None, NOW, RNG)
    assert battle["foe"] == 4
    done = _play(conn, battle, ["true"] * 3, NOW)
    assert done["status"] == "won" and done["last"]["hit"] == 2


def test_losing_costs_nothing_and_the_mistakes_are_kept(conn: sqlite3.Connection, course: int) -> None:
    battle = pet_spirits.encounter(conn, course, None, NOW, RNG)
    done = _play(conn, battle, ["false"] * 3, NOW)
    assert done["status"] == "lost" and done["hearts"] == 0 and done["won"] == {}
    assert conn.execute("SELECT COUNT(*) FROM attempt WHERE coach_status = 'pending'").fetchone()[0] == 3
    assert conn.execute("SELECT COALESCE(MIN(xp), 0) FROM pet_ledger").fetchone()[0] >= 0
    assert pet_spirits.collection(conn)[0]["spirits"][0]["state"] == "met"


def test_mastered_by_wins_on_three_days(conn: sqlite3.Connection, course: int) -> None:
    for day, (counted, mastered) in enumerate([(True, False), (True, False), (True, True)]):
        now = NOW + timedelta(days=day)
        for again in range(2):  # a second win on the same day does not count
            battle = pet_spirits.encounter(conn, course, None, now + timedelta(hours=again), RNG)
            done = _play(conn, battle, ["true"] * 3, now + timedelta(hours=again))
            if again == 0:
                assert (done["won"]["counted"], done["won"]["mastered"]) == (counted, mastered)
            else:
                assert not done["won"]["counted"] and not done["won"]["mastered"]
    assert pet_spirits.collection(conn)[0]["spirits"][0]["state"] == "mastered"


def test_few_questions_take_their_neighbours_and_can_still_be_won(conn: sqlite3.Connection, course: int) -> None:
    conn.execute("DELETE FROM question")
    _question(conn, course, 1, "only one")
    conn.execute(
        "INSERT INTO knowledge_point (course_id, chapter, title, body, created_at, updated_at) "
        "SELECT course_id, chapter, 'Next door', body, created_at, updated_at FROM knowledge_point WHERE id = 1"
    )
    other = conn.execute("SELECT MAX(id) FROM knowledge_point").fetchone()[0]
    _question(conn, course, other, "neighbour", "fill")
    _question(conn, course, other, "essay", "short_answer")  # never asked here
    ids = pet_spirits._questions(
        conn, conn.execute("SELECT * FROM knowledge_point WHERE id = 1").fetchone(), course, NOW, RNG
    )
    stems = [conn.execute("SELECT stem FROM question WHERE id = ?", (i,)).fetchone()[0] for i in ids]
    assert stems == ["only one", "neighbour"]
    conn.execute("UPDATE pet_spirit SET last_at = ''")
    battle = pet_spirits.encounter(conn, course, None, NOW, RNG)
    assert battle["foe"] == 2
    assert _play(conn, battle, ["true", "true"], NOW)["status"] == "won"


def test_out_of_questions_is_decided_by_more_than_half(conn: sqlite3.Connection, course: int) -> None:
    conn.execute("DELETE FROM question WHERE id NOT IN (SELECT id FROM question ORDER BY id LIMIT 3)")
    battle = pet_spirits.encounter(conn, course, None, NOW, RNG)
    assert _play(conn, battle, ["true", "true", "false"], NOW)["status"] == "won"
    again = pet_spirits.encounter(conn, course, None, NOW + timedelta(hours=9), RNG)
    assert _play(conn, again, ["true", "false", "false"], NOW + timedelta(hours=9))["status"] == "lost"


def test_a_new_challenge_leaves_the_old_one(conn: sqlite3.Connection, course: int) -> None:
    first = pet_spirits.encounter(conn, course, None, NOW, RNG)
    second = pet_spirits.encounter(conn, course, None, NOW, RNG)
    assert pet_spirits.battle(conn, first["id"])["status"] == "left"
    pet_spirits.leave(conn, second["id"], NOW)
    pet_spirits.leave(conn, second["id"], NOW)
    assert pet_spirits.battle(conn, second["id"])["status"] == "left"
    assert conn.execute("SELECT COUNT(*) FROM practice WHERE finished_at IS NULL").fetchone()[0] == 0


def test_nobody_there_and_followers(conn: sqlite3.Connection, course: int) -> None:
    with pytest.raises(pet_spirits.NothingHere):
        pet_spirits.encounter(conn, course, 999, NOW, RNG)
    for what in (pet_spirits.battle, pet_spirits.leave):
        with pytest.raises(LookupError):
            what(conn, 999)
    with pytest.raises(LookupError):
        pet_spirits.answer(conn, 999, "true")
    with pytest.raises(pet_growth.Refused, match="notFriend"):
        pet_spirits.follow(conn, 1)
    _play(conn, pet_spirits.encounter(conn, course, None, NOW, RNG), ["true"] * 3, NOW)
    pet_spirits.follow(conn, 1)
    assert pet_growth.view(conn, NOW)["follow"] == 1
    pet_spirits.follow(conn, None)
    assert pet_growth.view(conn, NOW)["follow"] is None


def test_api(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    with ctx.connect() as conn:
        course = _seed(conn, tmp_path)
    got = client.get("/api/pet/spirits", headers=H).json()
    assert got["regions"][0]["id"] == course and got["courses"][0]["spirits"]
    assert client.post("/api/pet/battles", headers=H, json={"course_id": course, "unit_id": 999}).status_code == 409
    battle = client.post("/api/pet/battles", headers=H, json={"course_id": course}).json()
    url = f"/api/pet/battles/{battle['id']}"
    assert client.get(url, headers=H).json()["question"]["stem"]
    said = client.post(f"{url}/answer", headers=H, json={"answer": "true"}).json()
    assert said["last"]["correct"]
    assert client.post(f"{url}/leave", headers=H).status_code == 200
    assert client.post(f"{url}/answer", headers=H, json={"answer": "true"}).status_code == 409
    assert client.get("/api/pet/battles/999", headers=H).status_code == 404
    assert client.post("/api/pet/spirits/follow", headers=H, json={"spirit": 1}).status_code == 409
    assert client.post("/api/pet/spirits/follow", headers=H, json={"spirit": None}).status_code == 200
    assert client.post("/api/pet/battles", json={"course_id": course}).status_code == 401
