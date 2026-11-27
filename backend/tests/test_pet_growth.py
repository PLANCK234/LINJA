"""Raising the pet (REQUIREMENTS 桌宠养成): real study moves it, clicking does not, nothing is lost."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from linja import pet_growth, services
from linja.core import db
from linja.learning import practice
from tests.conftest import H
from tests.test_learning import _seed_questions

# Noon of the machine's own day, so that "today" does not end in the middle of a test.
NOW = datetime(2026, 11, 25, 12, 0).astimezone().astimezone(UTC)
MINUTE = timedelta(minutes=1)


def _ask(conn: sqlite3.Connection, course: int, n: int, kind: str = "true_false") -> list[int]:
    out = []
    for i in range(n):
        cur = conn.execute(
            "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, explanation, created_at) "
            "VALUES (?, 1, ?, ?, 'true', '', 'x')",
            (course, kind, f"{kind} {i}"),
        )
        out.append(int(cur.lastrowid or 0))
    return out


def _answer(conn: sqlite3.Connection, course: int, qid: int, given: str, now: datetime) -> None:
    pid = practice.create(conn, "daily", course, [qid])
    practice.record(conn, pid, qid, given, now=now)
    for a in practice.pending(conn, pid, 5):
        verdict = {"score": 0, "correct": False, "error_type": "misconception", "feedback": "", "analysis": "why"}
        practice.apply_check(conn, int(a["id"]), verdict, now=now)


def _moments(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT payload FROM event WHERE type = 'pet_moment' ORDER BY id")
    return [db.json.loads(r[0])["moment"] for r in rows]


def test_levels() -> None:
    assert pet_growth.level_of(0) == (1, 0, 40)
    assert pet_growth.level_of(39) == (1, 39, 40)
    assert pet_growth.level_of(40) == (2, 0, 54)
    assert pet_growth.level_of(10**6)[0] == pet_growth.MAX_LEVEL


def test_study_moves_it_and_the_same_question_counts_once(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course = _seed_questions(conn, tmp_path)
    qids = _ask(conn, course, 4)
    _answer(conn, course, qids[0], "true", NOW)
    state = pet_growth.view(conn, NOW)
    assert state["xp"] == 10 and state["bond"] == 2 and state["days"] == 1 and state["attrs"]["insight"] == 10
    _answer(conn, course, qids[0], "true", NOW + MINUTE)
    assert pet_growth.view(conn, NOW + MINUTE)["xp"] == 10
    _answer(conn, course, qids[1], "false", NOW + 2 * MINUTE)  # wrong: still an effort
    assert pet_growth.view(conn, NOW + 2 * MINUTE)["xp"] == 14
    for i in (2, 3):
        _answer(conn, course, qids[i], "true", NOW + (3 + i) * MINUTE)
    # Nothing typed, and something that is not an answer, do not count.
    fill = conn.execute("SELECT id FROM question WHERE kind = 'fill' LIMIT 1").fetchone()[0]
    _answer(conn, course, fill, "", NOW + 9 * MINUTE)
    assert pet_growth.view(conn, NOW + 9 * MINUTE)["xp"] == 34

    # The mistake comes back the next day: that is grit, and it counts again.
    tomorrow = NOW + timedelta(days=1, minutes=10)
    _answer(conn, course, qids[1], "true", tomorrow)
    state = pet_growth.view(conn, tomorrow)
    assert state["attrs"]["grit"] == 16 and state["days"] == 2 and state["run"] == 2
    assert state["level"] == 2 and "bunny" in state["learned"] and "level_up" in _moments(conn)
    assert state["stars"] >= 1


def test_a_day_has_a_limit(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course = _seed_questions(conn, tmp_path)
    for i, q in enumerate(_ask(conn, course, pet_growth.DAILY_STUDY + 5)):
        _answer(conn, course, q, "true", NOW + i * timedelta(seconds=20))
    xp = conn.execute("SELECT SUM(xp) FROM pet_ledger WHERE kind = 'study'").fetchone()[0]
    assert xp == 20 * 10 + 20 * 5


def test_code_and_attributes(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course = _seed_questions(conn, tmp_path)
    q = _ask(conn, course, 1, "calculation")[0]
    pid = practice.create(conn, "daily", course, [q])
    practice.record(conn, pid, q, "42", now=NOW)
    a = practice.pending(conn, pid, 5)[0]
    practice.apply_check(conn, int(a["id"]), {"score": 1, "correct": True, "error_type": "none"}, now=NOW)
    assert pet_growth.view(conn, NOW)["attrs"]["logic"] == 10


def test_clicking_does_not_add_up(conn: sqlite3.Connection) -> None:
    for i in range(50):
        pet_growth.interact(conn, "pat", NOW + i * timedelta(minutes=21) / 10)
    state = pet_growth.view(conn, NOW + timedelta(hours=2))
    assert state["bond"] == 5 and state["xp"] == 0 and state["stars"] == 0  # 3, and 2 of the task
    with pytest.raises(LookupError):
        pet_growth.interact(conn, "invalid", NOW)


def test_needs_sink_to_a_floor_and_no_further(conn: sqlite3.Connection) -> None:
    pet_growth._store(conn, "needs", {"fullness": 70, "energy": 70, "joy": 90, "at": pet_growth._iso(NOW)})
    later = pet_growth.needs(conn, NOW + timedelta(hours=5))
    assert later["fullness"] == pytest.approx(50) and later["energy"] < 70 and later["joy"] == pytest.approx(70)
    ages = pet_growth.needs(conn, NOW + timedelta(days=60))
    for k, floor in pet_growth.NEED_FLOOR.items():
        assert ages[k] >= floor
    assert ages["joy"] == pytest.approx(pet_growth.JOY_MIDDLE)  # she does not grow sad of waiting
    # A night's sleep brings energy back.
    midnight = NOW.astimezone().replace(hour=23, minute=30).astimezone(UTC)
    pet_growth._store(conn, "needs", {"fullness": 70, "energy": 30, "joy": 60, "at": pet_growth._iso(midnight)})
    assert pet_growth.needs(conn, midnight + timedelta(hours=7))["energy"] > 85


def test_snacks_and_things_to_wear(conn: sqlite3.Connection) -> None:
    with pytest.raises(pet_growth.Refused, match="none"):
        pet_growth.feed(conn, "milk", NOW)
    with pytest.raises(LookupError):
        pet_growth.feed(conn, "cake", NOW)
    pet_growth.interact(conn, "meet", NOW)  # the first meeting brings two
    before = pet_growth.needs(conn, NOW)["fullness"]
    state = pet_growth.feed(conn, "milk", NOW)
    assert state["needs"]["fullness"] == round(before + 25) and state["bond"] == 4
    pet_growth._store(conn, "needs", {"fullness": 99, "energy": 50, "joy": 60, "at": pet_growth._iso(NOW)})
    with pytest.raises(pet_growth.Refused, match="full"):
        pet_growth.feed(conn, "milk", NOW)

    with pytest.raises(pet_growth.Refused, match="stars"):
        pet_growth.buy(conn, "sprout", NOW)
    pet_growth.add(conn, "gift", "quest", NOW, stars=9)
    with pytest.raises(pet_growth.Refused, match="level"):
        pet_growth.buy(conn, "crown", NOW)
    with pytest.raises(LookupError):
        pet_growth.buy(conn, "sword", NOW)
    with pytest.raises(LookupError):
        pet_growth.wear(conn, "sword", NOW)
    with pytest.raises(pet_growth.Refused, match="none"):
        pet_growth.wear(conn, "sprout", NOW)
    assert pet_growth.buy(conn, "sprout", NOW)["stars"] == 7
    with pytest.raises(pet_growth.Refused, match="owned"):
        pet_growth.buy(conn, "sprout", NOW)
    assert pet_growth.wear(conn, "sprout", NOW)["wearing"] == {"head": "sprout"}
    assert pet_growth.wear(conn, "sprout", NOW)["wearing"] == {}


def test_two_windows_buy_once(ctx: services.Context) -> None:
    with ctx.connect() as conn:
        pet_growth.add(conn, "gift", "quest", NOW, stars=2)

    def buy(_: int) -> bool:
        with ctx.connect() as conn:
            try:
                pet_growth.buy(conn, "sprout", NOW)
            except pet_growth.Refused:
                return False
            return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(buy, range(2))) == [False, True]
    with ctx.connect() as conn:
        assert pet_growth.stars(conn) == 0


def test_daily_tasks_are_paid_once(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course = _seed_questions(conn, tmp_path)
    first = pet_growth.quests(conn, NOW)
    assert (first[0]["id"], first[2]["id"]) == ("answer", "care")
    for i, q in enumerate(_ask(conn, course, 9)):
        _answer(conn, course, q, "true", NOW + i * MINUTE)
    paid = conn.execute("SELECT COUNT(*) FROM pet_ledger WHERE kind = 'quest'").fetchone()[0]
    done = [q for q in pet_growth.quests(conn, NOW + 20 * MINUTE) if q["paid"]]
    assert paid == len(done) >= 1 and "quest_done" in _moments(conn)
    pet_growth.interact(conn, "pat", NOW + 30 * MINUTE)
    pet_growth.interact(conn, "highfive", NOW + 31 * MINUTE)
    care = next(q for q in pet_growth.quests(conn, NOW + 32 * MINUTE) if q["id"] == "care")
    assert care["paid"]
    # The tasks of a day stay the same; tomorrow brings others.
    assert [q["id"] for q in pet_growth.quests(conn, NOW + 60 * MINUTE)] == [q["id"] for q in first]
    assert not any(q["done"] for q in pet_growth.quests(conn, NOW + timedelta(days=1)))


# ------------------------------------------------------------------------- how she feels


def _feels(conn: sqlite3.Connection, now: datetime) -> tuple[str, str]:
    e = pet_growth.emotion(conn, now)
    return e["id"], e["why"]


def test_feelings_follow_what_happened(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course = _seed_questions(conn, tmp_path)
    assert _feels(conn, NOW) == ("calm", "calm")
    qids = _ask(conn, course, 12)
    _answer(conn, course, qids[0], "true", NOW)
    assert _feels(conn, NOW + MINUTE) == ("focused", "together")
    for i in (1, 2):
        _answer(conn, course, qids[i], "true", NOW + i * MINUTE)
    assert pet_growth.emotion(conn, NOW + 3 * MINUTE)["params"] == {"n": 3}
    assert _feels(conn, NOW + 3 * MINUTE) == ("excited", "streak") and "streak" in _moments(conn)
    # Three wrong in a row: she stands by the student.
    for i in (3, 4, 5):
        _answer(conn, course, qids[i], "false", NOW + i * MINUTE)
    assert _feels(conn, NOW + 6 * MINUTE) == ("caring", "comfort")
    _answer(conn, course, qids[6], "true", NOW + 7 * MINUTE)
    pet_growth.add(conn, "level:9", "level", NOW + 8 * MINUTE, item="9")
    assert _feels(conn, NOW + 8 * MINUTE) == ("proud", "level")
    assert _feels(conn, NOW + timedelta(hours=2))[0] in ("calm", "happy")  # it passes


def test_poked_over_and_over_then_made_up(conn: sqlite3.Connection) -> None:
    for i in range(8):
        pet_growth.interact(conn, "poke", NOW + timedelta(seconds=i))
    soon = NOW + timedelta(seconds=20)
    assert _feels(conn, soon) == ("grumpy", "poked")
    pet_growth.interact(conn, "pat", soon)
    assert _feels(conn, soon + MINUTE) == ("playful", "company")
    assert _feels(conn, NOW + timedelta(minutes=40))[0] == "calm"


def test_hungry_tired_late_and_back_again(conn: sqlite3.Connection) -> None:
    def state(now: datetime, **v: float) -> None:
        values = {"fullness": 70, "energy": 70, "joy": 60} | v
        pet_growth._store(conn, "needs", {**values, "at": pet_growth._iso(now)})

    state(NOW, fullness=25)
    assert _feels(conn, NOW) == ("hungry", "hungry")
    state(NOW, energy=25)
    assert _feels(conn, NOW) == ("sleepy", "tired")
    state(NOW, joy=90)
    assert _feels(conn, NOW) == ("happy", "good")
    late = NOW.astimezone().replace(hour=23, minute=40).astimezone(UTC)
    state(late)
    assert _feels(conn, late) == ("sleepy", "late")
    morning = NOW.astimezone().replace(hour=8).astimezone(UTC)
    state(morning)
    assert _feels(conn, morning) == ("fresh", "morning")

    pet_growth.interact(conn, "meet", NOW - timedelta(days=9))
    state(NOW, joy=40)
    assert _feels(conn, NOW) == ("lonely", "quiet")
    pet_growth.interact(conn, "meet", NOW)
    feeling = pet_growth.emotion(conn, NOW + MINUTE)
    assert feeling["id"] == "touched" and feeling["params"] == {"n": 9}
    assert _moments(conn) == ["hello", "reunion"]
    pet_growth.interact(conn, "meet", NOW + timedelta(days=1))
    assert _moments(conn)[-1] == "new_day"


# -------------------------------------------------------------------- moments, motions, API


def test_moments_since_an_event(conn: sqlite3.Connection) -> None:
    now = datetime.now(UTC)
    start = pet_growth.moments(conn, -1, now)
    assert start["moments"] == []
    db.record_event(conn, "library_changed")
    db.record_event(conn, "library_changed")
    db.record_event(conn, "run_finished", status="partial")
    db.record_event(conn, "run_finished", status="strange")
    db.record_event(conn, "update_changed", state="downloading")
    db.record_event(conn, "chat_message")
    pet_growth.moment(conn, "level_up", level=3)
    got = pet_growth.moments(conn, start["last"], now)
    whats = [m["moment"] for m in got["moments"]]
    assert whats[-3:] == ["run_partial", "run_failed", "level_up"] and whats.count("new_material") == 1
    assert pet_growth.moments(conn, got["last"], now)["moments"] == []
    # An event number from another database: where things stand, nothing to react to.
    assert pet_growth.moments(conn, 10**9, now)["moments"] == []
    assert pet_growth.moments(conn, 0, now + timedelta(hours=1))["moments"] == []  # too long ago


def test_motions_seen(conn: sqlite3.Connection) -> None:
    assert pet_growth.saw_motions(conn, ["wave", "wave", "hop"], NOW) == ["wave", "hop"]
    assert pet_growth.saw_motions(conn, ["wave"], NOW) == []
    assert pet_growth.view(conn, NOW)["motions"] == ["hop", "wave"]
    with pytest.raises(ValueError):
        pet_growth.saw_motions(conn, ["../x"], NOW)


def test_relation_needs_days_not_only_points(conn: sqlite3.Connection) -> None:
    pet_growth.add(conn, "x", "quest", NOW, bond=500)
    assert pet_growth.view(conn, NOW)["stage"] == "new"
    for d in range(5):
        pet_growth.add(conn, f"s{d}", "study", NOW - timedelta(days=d))
    assert pet_growth.view(conn, NOW)["stage"] == "close"


def test_v16_records_move_over(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path, isolation_level=None)
    for statement in ";".join(db.MIGRATIONS[:16]).split(";"):
        if statement.strip():
            conn.execute(statement)
    conn.execute("PRAGMA user_version = 16")
    rows = [("study:1", "study", 3, 7), ("interaction:pat:1", "interaction", 1, None), ("skill:x", "skill", 0, None)]
    for key, kind, affinity, attempt in rows:
        conn.execute(
            "INSERT INTO pet_growth (key, kind, at, item, affinity, attempt_id) VALUES (?, ?, 't', '1', ?, ?)",
            (key, kind, affinity, attempt),
        )
    conn.close()
    with db.connect(path) as new:
        got = [tuple(r) for r in new.execute("SELECT key, xp, bond, attempt_id FROM pet_ledger ORDER BY key")]
    assert got == [("interaction:pat:1", 0, 1, None), ("study:1", 12, 3, 7)]


def test_api(client: TestClient, ctx: services.Context) -> None:
    assert client.get("/api/pet/growth").status_code == 401
    growth = client.get("/api/pet/growth", headers=H).json()
    assert growth["level"] == 1 and growth["emotion"]["why"]
    pet = client.get("/api/pet", headers=H).json()
    assert pet["growth"]["level"] == 1 and pet["moments"] == [] and pet["last"] >= 0
    assert client.post("/api/pet/growth/interactions/invalid", headers=H).status_code == 404
    assert client.post("/api/pet/growth/interactions/meet", headers=H).status_code == 200
    assert client.post("/api/pet/growth/feed/milk", headers=H).status_code == 200
    refused = client.post("/api/pet/growth/feed/bento", headers=H)
    assert refused.status_code == 409 and "pet." not in refused.json()["detail"]
    assert client.post("/api/pet/growth/buy/sprout", headers=H).status_code == 409
    assert client.post("/api/pet/growth/wear/sprout", headers=H).status_code == 409
    assert client.post("/api/pet/growth/motions", headers=H, json={"ids": ["wave"]}).json() == {"fresh": ["wave"]}
    assert client.post("/api/pet/growth/motions", headers=H, json={"ids": ["a b"]}).status_code == 422
    since = client.get("/api/pet?after=0", headers=H).json()
    assert {"hello", "fed"} <= {m["moment"] for m in since["moments"]}
