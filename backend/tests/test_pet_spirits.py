"""Spirits and challenges (REQUIREMENTS 知灵): the same collection for everyone, found anywhere."""

import random
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import pet_growth, pet_spirits, services
from linja.core import db
from tests.conftest import H
from tests.test_learning import _seed_questions

NOW = datetime(2026, 11, 25, 12, 0).astimezone().astimezone(UTC)


def _rng(seed: int = 3) -> random.Random:
    return random.Random(seed)


@pytest.fixture
def course(conn: sqlite3.Connection, tmp_path: Path) -> int:
    return _seed(conn, tmp_path)


def _seed(conn: sqlite3.Connection, tmp_path: Path) -> int:
    course_id = _seed_questions(conn, tmp_path)
    conn.execute("UPDATE course SET current = 1 WHERE id = ?", (course_id,))
    conn.execute("DELETE FROM question")
    conn.execute("DELETE FROM knowledge_point WHERE id != 1")
    for i in range(8):
        _question(conn, course_id, 1, f"q{i}")
    return course_id


def _question(conn: sqlite3.Connection, course_id: int, point: int, stem: str, kind: str = "true_false") -> None:
    conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, explanation, created_at) "
        "VALUES (?, ?, ?, ?, 'true', 'why', 'x')",
        (course_id, point, kind, stem),
    )


def _only(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, *species: int) -> None:
    monkeypatch.setattr(pet_spirits, "habitat", lambda *a: list(species))


def _play(conn: sqlite3.Connection, battle: dict[str, Any], answers: list[str], now: datetime) -> dict[str, Any]:
    state = battle
    for i, given in enumerate(answers):
        state = pet_spirits.answer(conn, battle["id"], given, now + i * timedelta(seconds=5))
        if state["status"] != "open":
            break
    return state


# ------------------------------------------------------------------- where they turn up


def test_every_kind_exists_and_rare_ones_are_fewer() -> None:
    counts = {r: sum(pet_spirits.rarity(s) == r for s in range(1, 65)) for r in (1, 2, 3)}
    assert counts[1] > counts[2] > counts[3] > 0


def test_places_are_drawn_per_computer_and_change_every_week(conn: sqlite3.Connection, tmp_path: Path) -> None:
    here = pet_spirits.habitat(conn, 1, 2, NOW)
    assert len(set(here)) == pet_spirits.AROUND and here == pet_spirits.habitat(conn, 1, 2, NOW)
    assert here != pet_spirits.habitat(conn, 1, 3, NOW)
    assert here != pet_spirits.habitat(conn, 1, 2, NOW + timedelta(days=7))
    other = db.connect(tmp_path / "someone-else.db")
    assert other.execute("SELECT 1").fetchone() and here != pet_spirits.habitat(other, 1, 2, NOW)
    other.close()


def test_any_single_course_leads_to_all_of_them(conn: sqlite3.Connection) -> None:
    found: set[int] = set()
    for week in range(60):
        for unit in range(6):
            found |= set(pet_spirits.habitat(conn, 77, unit, NOW + timedelta(days=7 * week)))
    assert found == set(range(1, 65))


def test_overview_with_and_without_courses(conn: sqlite3.Connection, tmp_path: Path) -> None:
    fresh = pet_spirits.overview(conn, NOW)
    assert fresh["courses"] == [] and fresh["meadow"]["open"] and len(fresh["spirits"]) == 64
    assert {s["state"] for s in fresh["spirits"]} == {"unknown"}
    course = _seed(conn, tmp_path)
    (place,) = pet_spirits.overview(conn, NOW)["courses"]
    assert place["id"] == course and sum(u["points"] for u in place["units"]) == 1
    assert all(len(u["around"]) == pet_spirits.AROUND for u in place["units"])


# -------------------------------------------------------------------------- challenges


def test_win_makes_friends(conn: sqlite3.Connection, course: int, monkeypatch: pytest.MonkeyPatch) -> None:
    _only(conn, monkeypatch, 5)
    battle = pet_spirits.start(conn, course, None, NOW, _rng())
    full = battle["foe"]
    assert battle["spirit"]["id"] == 5 and battle["hearts"] == 3 and "answer" not in battle["question"]
    first = pet_spirits.answer(conn, battle["id"], "true", NOW)
    assert first["last"]["correct"] and first["last"]["hit"] == 1 and first["foe"] == full - 1
    assert first["last"]["question"]["answer"] == "true"
    done = _play(conn, battle, ["true"] * 4, NOW + timedelta(minutes=1))
    assert done["status"] == "won" and done["won"] == {"friend": True, "mastered": False, "counted": True}
    assert done["spirit"]["state"] == "friend" and done["question"] is None
    assert conn.execute("SELECT finished_at FROM practice").fetchone()[0]
    state = pet_growth.view(conn, NOW + timedelta(minutes=2))
    assert state["stars"] >= 1
    assert any(m["kind"] == "friend" and m["item"] == "5" for m in state["memories"])
    with pytest.raises(pet_growth.Refused, match="over"):
        pet_spirits.answer(conn, battle["id"], "true", NOW)
    # The same one keeps its looks.
    look = done["spirit"]["look"]
    again = pet_spirits.start(conn, course, None, NOW + timedelta(hours=1), _rng(9))
    assert again["spirit"]["look"] == look


def test_a_run_of_three_counts_double(conn: sqlite3.Connection, course: int, monkeypatch: pytest.MonkeyPatch) -> None:
    rare = next(s for s in range(1, 65) if pet_spirits.rarity(s) == 3)
    _only(conn, monkeypatch, rare)
    battle = pet_spirits.start(conn, course, None, NOW, _rng())
    assert battle["foe"] == 5
    done = _play(conn, battle, ["true"] * 4, NOW)
    assert done["status"] == "won" and done["last"]["hit"] == 2


def test_losing_costs_nothing_and_the_mistakes_are_kept(conn: sqlite3.Connection, course: int) -> None:
    battle = pet_spirits.start(conn, course, None, NOW, _rng())
    done = _play(conn, battle, ["false"] * 3, NOW)
    assert done["status"] == "lost" and done["hearts"] == 0 and done["won"] == {}
    assert conn.execute("SELECT COUNT(*) FROM attempt WHERE coach_status = 'pending'").fetchone()[0] == 3
    assert conn.execute("SELECT COALESCE(MIN(xp), 0) FROM pet_ledger").fetchone()[0] >= 0
    assert pet_spirits.view_of(conn, battle["spirit"]["id"])["state"] == "met"


def test_best_friends_after_wins_on_three_days(
    conn: sqlite3.Connection, course: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only(conn, monkeypatch, 1)
    for day, mastered in enumerate([False, False, True]):
        now = NOW + timedelta(days=day)
        for again in range(2):  # a second win on the same day does not count
            at = now + timedelta(hours=again)
            done = _play(conn, pet_spirits.start(conn, course, None, at, _rng()), ["true"] * 7, at)
            assert (done["won"]["counted"], done["won"]["mastered"]) == (again == 0, mastered and again == 0)
    assert pet_spirits.view_of(conn, 1)["state"] == "mastered"


def test_questions_open_mistakes_first_then_new_ones_spread_over_the_points(
    conn: sqlite3.Connection, course: int
) -> None:
    conn.execute(
        "INSERT INTO knowledge_point (course_id, chapter, title, body, created_at, updated_at) "
        "SELECT course_id, chapter, 'Next door', body, created_at, updated_at FROM knowledge_point WHERE id = 1"
    )
    other = conn.execute("SELECT MAX(id) FROM knowledge_point").fetchone()[0]
    _question(conn, course, other, "neighbour", "fill")
    _question(conn, course, other, "essay", "short_answer")  # never asked here
    mistake = conn.execute("SELECT id FROM question WHERE stem = 'q6'").fetchone()[0]
    conn.execute(
        "INSERT INTO review_item (question_id, stage, due_at, streak, graduated, cause, analysis, updated_at) "
        "VALUES (?, 0, '2026-11-26T00:00:00Z', 0, 0, 'misconception', '', '2026-11-25T22:00:00Z')",
        (mistake,),
    )
    ids = pet_spirits._questions(conn, pet_spirits._points(conn, course), _rng())
    stems = [conn.execute("SELECT stem FROM question WHERE id = ?", (i,)).fetchone()[0] for i in ids]
    assert stems[0] == "q6" and "neighbour" in stems[1:3] and "essay" not in stems and len(stems) == 7


def test_out_of_questions_is_decided_by_more_than_half(
    conn: sqlite3.Connection, course: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn.execute("DELETE FROM question WHERE id NOT IN (SELECT id FROM question ORDER BY id LIMIT 3)")
    _only(conn, monkeypatch, 1)
    assert _play(conn, pet_spirits.start(conn, course, None, NOW, _rng()), ["true", "true", "false"], NOW)[
        "status"
    ] == ("won")
    later = NOW + timedelta(hours=9)
    again = pet_spirits.start(conn, course, None, later, _rng())
    assert _play(conn, again, ["true", "false", "false"], later)["status"] == "lost"


def test_a_new_challenge_leaves_the_old_one(conn: sqlite3.Connection, course: int) -> None:
    first = pet_spirits.start(conn, course, None, NOW, _rng())
    second = pet_spirits.start(conn, course, None, NOW, _rng())
    assert pet_spirits.battle(conn, first["id"])["status"] == "left"
    pet_spirits.leave(conn, second["id"], NOW)
    pet_spirits.leave(conn, second["id"], NOW)
    assert pet_spirits.battle(conn, second["id"])["status"] == "left"
    assert conn.execute("SELECT COUNT(*) FROM practice WHERE finished_at IS NULL").fetchone()[0] == 0


def test_strangers_come_first_and_nobody_twice_running(
    conn: sqlite3.Connection, course: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only(conn, monkeypatch, 1, 2)
    before = None
    repeats = 0
    for i in range(40):
        who = pet_spirits.start(conn, course, None, NOW + timedelta(minutes=i), _rng(i))["spirit"]["id"]
        repeats += who == before
        before = who
    assert repeats <= 6


# -------------------------------------------------------------------------- the meadow


class Fixed(random.Random):
    """Throws what it is told to."""

    def __init__(self, *throws: str) -> None:
        super().__init__(1)
        self.throws = list(throws)

    def choice(self, seq: Any) -> Any:
        return self.throws.pop(0)


def test_the_meadow_needs_no_course_and_is_no_study(conn: sqlite3.Connection) -> None:
    battle = pet_spirits.start(conn, None, None, NOW, _rng())
    assert battle["game"] == "meadow" and battle["question"] is None and battle["foe"] == 2
    with pytest.raises(pet_growth.Refused, match="throw"):
        pet_spirits.answer(conn, battle["id"], "true", NOW)
    rng = Fixed("rock", "scissors", "rock", "paper")
    draw = pet_spirits.answer(conn, battle["id"], "rock", NOW, rng=rng)
    assert draw["last"]["correct"] is None and draw["hearts"] == 3 and draw["foe"] == 2
    assert pet_spirits.answer(conn, battle["id"], "rock", NOW, rng=rng)["foe"] == 1
    lost_one = pet_spirits.answer(conn, battle["id"], "scissors", NOW, rng=rng)
    assert lost_one["hearts"] == 2 and lost_one["last"]["theirs"] == "rock"
    done = pet_spirits.answer(conn, battle["id"], "scissors", NOW, rng=rng)
    assert done["status"] == "won" and done["won"]["friend"]
    assert pet_growth.view(conn, NOW)["xp"] == 0
    with pytest.raises(pet_growth.Refused, match="meadow"):
        pet_spirits.start(conn, None, None, NOW + timedelta(hours=1))
    assert not pet_spirits.overview(conn, NOW)["meadow"]["open"]
    assert pet_spirits.overview(conn, NOW + timedelta(days=1))["meadow"]["open"]


def test_walking_away_from_the_meadow_does_not_use_it_up(conn: sqlite3.Connection) -> None:
    pet_spirits.leave(conn, pet_spirits.start(conn, None, None, NOW, _rng())["id"], NOW)
    assert pet_spirits.overview(conn, NOW)["meadow"]["open"]


def test_a_new_student_gets_tasks_that_can_be_done(conn: sqlite3.Connection, tmp_path: Path) -> None:
    assert [q["id"] for q in pet_growth.quests(conn, NOW)] == ["care", "show", "meadow"]
    pet_growth.saw_motions(conn, ["wave", "hop", "look"], NOW)
    assert next(q for q in pet_growth.quests(conn, NOW) if q["id"] == "show")["paid"]
    assert pet_growth.view(conn, NOW)["xp"] == 0 and pet_growth.items(conn) == {"milk": 1}
    # The first questions bring the study tasks the same day.
    _seed(conn, tmp_path)
    assert pet_growth.quests(conn, NOW)[0]["id"] == "answer"


# -------------------------------------------------------------------- the rest, and the API


def test_nobody_there_and_followers(conn: sqlite3.Connection, course: int, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(pet_spirits.NothingHere):
        pet_spirits.start(conn, course, 999, NOW, _rng())
    for what in (pet_spirits.battle, pet_spirits.leave):
        with pytest.raises(LookupError):
            what(conn, 999)
    with pytest.raises(LookupError):
        pet_spirits.answer(conn, 999, "true")
    with pytest.raises(pet_growth.Refused, match="notFriend"):
        pet_spirits.follow(conn, 1)
    _only(conn, monkeypatch, 1)
    _play(conn, pet_spirits.start(conn, course, None, NOW, _rng()), ["true"] * 7, NOW)
    pet_spirits.follow(conn, 1)
    assert pet_growth.view(conn, NOW)["follow"]["id"] == 1
    pet_spirits.follow(conn, None)
    assert pet_growth.view(conn, NOW)["follow"] is None


def test_friends_of_v17_stay_friends(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path, isolation_level=None)
    for version in db.MIGRATIONS[:17]:
        for statement in version.split(";"):
            if statement.strip():
                conn.execute(statement)
    conn.execute("PRAGMA user_version = 17")
    for point, friend in ((3, None), (67, "f"), (70, None)):
        conn.execute("INSERT INTO pet_spirit VALUES (?, 'm', 'l', 1, ?, NULL)", (point, friend))
    conn.execute("INSERT INTO pet_ledger (key, at, kind, item) VALUES ('friend:67', 't', 'friend', '67')")
    conn.close()
    with db.connect(path) as new:
        got = [tuple(r) for r in new.execute("SELECT species, befriended_at FROM pet_spirit ORDER BY species")]
        assert got == [(4, "f"), (7, None)]
        assert new.execute("SELECT item FROM pet_ledger").fetchone()[0] == "4"


def test_api(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    got = client.get("/api/pet/spirits", headers=H).json()
    assert got["courses"] == [] and len(got["spirits"]) == 64
    meadow = client.post("/api/pet/battles", headers=H, json={}).json()
    assert meadow["game"] == "meadow"
    said = client.post(f"/api/pet/battles/{meadow['id']}/answer", headers=H, json={"answer": "rock"})
    assert said.status_code == 200 and said.json()["last"]["theirs"] in pet_spirits.THROWS
    bad = client.post(f"/api/pet/battles/{meadow['id']}/answer", headers=H, json={"answer": "x"})
    assert bad.status_code == 409 and "pet." not in bad.json()["detail"]
    with ctx.connect() as conn:
        course = _seed(conn, tmp_path)
    assert client.post("/api/pet/battles", headers=H, json={"course_id": course, "unit_id": 999}).status_code == 409
    battle = client.post("/api/pet/battles", headers=H, json={"course_id": course}).json()
    url = f"/api/pet/battles/{battle['id']}"
    assert client.get(url, headers=H).json()["question"]["stem"]
    assert client.post(f"{url}/answer", headers=H, json={"answer": "true"}).json()["last"]["correct"]
    assert client.post(f"{url}/leave", headers=H).status_code == 200
    assert client.post(f"{url}/answer", headers=H, json={"answer": "true"}).status_code == 409
    assert client.get("/api/pet/battles/999", headers=H).status_code == 404
    assert client.post("/api/pet/spirits/follow", headers=H, json={"spirit": 1}).status_code == 409
    assert client.post("/api/pet/spirits/follow", headers=H, json={"spirit": None}).status_code == 200
    assert client.post("/api/pet/battles", json={"course_id": course}).status_code == 401
