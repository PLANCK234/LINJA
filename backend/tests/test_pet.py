"""Desktop pet state derivation (DESIGN.md §6, ARCHITECTURE §14)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from linja.core import todos
from linja.pet import pet_state
from tests.conftest import H, make_assignment, make_course

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_idle_when_nothing_happens(conn, tmp_path) -> None:
    assert pet_state(conn, now=NOW).state == "idle"
    assert pet_state(conn, now=NOW).bubble is None


def test_priority_order(conn, tmp_path) -> None:
    course = make_course(conn, tmp_path)
    a = make_assignment(conn, course, state="AWAITING_GO")
    conn.execute("UPDATE assignment SET discovered_at = ? WHERE id = ?", (iso(NOW), a))
    s = pet_state(conn, now=NOW)
    assert s.state == "new_assignment" and "要开始做吗" in s.bubble.text and len(s.bubble.actions) <= 2

    conn.execute("UPDATE assignment SET due_at = ? WHERE id = ?", (iso(NOW + timedelta(hours=2)), a))
    s = pet_state(conn, now=NOW)
    assert (s.state, s.urgent) == ("deadline", True)

    todos.add(conn, todos.NewTodo(todos.Kind.NEEDS_USER, "blocking", "record video"), a)
    s = pet_state(conn, now=NOW)
    assert s.state == "needs_you" and s.bubble.sticky and s.target == f"#/assignments/{a}"

    conn.execute(
        "INSERT INTO artifact (assignment_id, origin, version, path, manifest_json, created_at) "
        "VALUES (?, 'ai', 1, 'x', '[]', 'x')",
        (a,),
    )
    conn.execute(
        "INSERT INTO submission (assignment_id, artifact_id, trigger, idempotency_key, status, created_at, updated_at)"
        " VALUES (?, 1, 'manual', 'k', 'UNCONFIRMED', ?, ?)",
        (a, iso(NOW), iso(NOW)),
    )
    s = pet_state(conn, now=NOW)
    assert s.state == "submission" and "未确认" in s.bubble.text


def test_working_has_no_bubble_and_done_says_one_sentence(conn, tmp_path) -> None:
    course = make_course(conn, tmp_path)
    a = make_assignment(conn, course, state="SOLVING")
    assert pet_state(conn, now=NOW).state == "working" and pet_state(conn, now=NOW).bubble is None
    conn.execute("UPDATE assignment SET state = 'READY' WHERE id = ?", (a,))
    conn.execute(
        "INSERT INTO run (assignment_id, status, started_at, finished_at) VALUES (?, 'done', ?, ?)",
        (a, iso(NOW), iso(NOW - timedelta(minutes=2))),
    )
    s = pet_state(conn, now=NOW)
    assert s.state == "done" and s.bubble.text.endswith("做完了。")
    assert pet_state(conn, now=NOW + timedelta(minutes=30)).state == "idle"  # only briefly


def test_focus_mode_keeps_only_urgent_bubbles(conn, tmp_path) -> None:
    course = make_course(conn, tmp_path)
    a = make_assignment(conn, course, state="AWAITING_GO")
    conn.execute("UPDATE assignment SET discovered_at = ? WHERE id = ?", (iso(NOW), a))
    assert pet_state(conn, focus=True, now=NOW).bubble is None
    todos.add(conn, todos.NewTodo(todos.Kind.NEEDS_USER, "blocking", "x"), a)
    assert pet_state(conn, focus=True, now=NOW).bubble is not None


def test_pet_copy_follows_design_rules() -> None:
    from linja.i18n import _catalog

    for key, text in _catalog("zh-CN").items():
        if key.startswith("pet."):
            assert "!" not in text and "！" not in text and "太棒" not in text and "加油" not in text, key


def test_pet_and_wake_endpoints(client: TestClient) -> None:
    r = client.get("/api/pet", headers=H)
    assert r.status_code == 200 and r.json()["state"] == "idle"
    assert client.get("/api/pet").status_code == 401
    r = client.post("/api/system/wake", headers=H)
    assert r.status_code == 200 and isinstance(r.json()["done"], list)


# ------------------------------------------------------------------ talking (DESIGN §6 说话)


def _calm_course(conn, tmp_path) -> int:
    """A course with knowledge points and questions, and nothing waiting for the student."""
    from tests.test_learning import _seed_questions

    course_id = _seed_questions(conn, tmp_path)
    conn.execute("UPDATE todo SET status = 'done'")
    return course_id


def test_gist_is_the_first_plain_sentence() -> None:
    from linja.pet import gist

    assert gist("**要点**：归并排序是稳定的。合并时先取左边。") == "归并排序是稳定的。"
    assert gist(r"**Key idea**: $O(n \log n)$ time. Then more.") == r"O(n \log n) time."
    assert len(gist("x" * 300)) == 90


def test_the_pet_talks_at_the_chosen_pace(conn, tmp_path) -> None:
    import random

    from linja.pet import next_line

    _calm_course(conn, tmp_path)
    rng = random.Random(3)
    assert next_line(conn, "off", True, now=NOW, rng=rng) is None
    assert next_line(conn, "often", True, focus=True, now=NOW, rng=rng) is None
    first = next_line(conn, "often", True, now=NOW, rng=rng)
    assert first is not None and first["kind"] in ("tip", "quiz")
    if first["kind"] == "quiz":
        assert first["quiz"]["kind"] in ("true_false", "choice") and first["quiz"]["options"]
    else:
        assert first["text"].startswith("小知识")
    assert next_line(conn, "often", True, now=NOW + timedelta(minutes=5), rng=rng) is None  # too soon
    assert next_line(conn, "often", False, now=NOW + timedelta(minutes=16), rng=rng)["kind"] == "tip"


def test_reminders_come_first_and_once_a_day(conn, tmp_path) -> None:
    from linja.learning import batches
    from linja.pet import be_quiet, next_line

    course_id = _calm_course(conn, tmp_path)
    batches.add_exam(conn, course_id, "Midterm", (NOW + timedelta(days=6)).date().isoformat(), "user")
    line = next_line(conn, "often", True, now=NOW)
    assert (
        line["kind"] == "nudge" and "Midterm" in line["text"] and line["actions"][0]["href"] == f"#/courses/{course_id}"
    )
    again = next_line(conn, "often", True, now=NOW + timedelta(minutes=20))
    assert again is not None and again["kind"] != "nudge"  # the exam reminder was today's
    be_quiet(conn, NOW + timedelta(minutes=20))
    assert next_line(conn, "often", True, now=NOW + timedelta(minutes=60)) is None  # "安静一会儿"
    assert next_line(conn, "often", True, now=NOW + timedelta(hours=3)) is not None


def test_no_talking_over_a_state_bubble(conn, tmp_path) -> None:
    from linja.pet import next_line

    _calm_course(conn, tmp_path)
    todos.add(conn, todos.NewTodo(todos.Kind.NEEDS_USER, "blocking", "Pick a topic"), None)
    assert next_line(conn, "often", True, now=NOW) is None


def test_quiz_in_the_bubble_counts_as_practice(client: TestClient, ctx, tmp_path) -> None:
    from tests.test_learning import _seed_questions

    conn = ctx.connect()
    _seed_questions(conn, tmp_path)
    qid = conn.execute("SELECT id FROM question WHERE kind = 'choice' ORDER BY id LIMIT 1").fetchone()[0]
    r = client.post("/api/pet/quiz", json={"question_id": qid, "answer": "A"}, headers=H)
    assert r.status_code == 200 and r.json()["correct"] is True and r.json()["answer"] == "A"
    wrong = client.post("/api/pet/quiz", json={"question_id": qid, "answer": "B"}, headers=H).json()
    assert wrong["correct"] is False
    assert conn.execute("SELECT COUNT(*) FROM attempt WHERE question_id = ?", (qid,)).fetchone()[0] == 2
    assert conn.execute("SELECT cause FROM review_item WHERE question_id = ?", (qid,)).fetchone()[0] == "misconception"
    short = conn.execute("SELECT id FROM question WHERE kind = 'short_answer'").fetchone()[0]
    assert client.post("/api/pet/quiz", json={"question_id": short, "answer": "x"}, headers=H).status_code == 409
    assert client.post("/api/pet/quiet", headers=H).json() == {"quiet": True}


def test_the_quiz_window_reads_one_question(client: TestClient, ctx, tmp_path) -> None:
    """DESIGN §6: a question too long for the bubble opens in a window of its own."""
    from tests.test_learning import _seed_questions

    conn = ctx.connect()
    _seed_questions(conn, tmp_path)
    qid = conn.execute("SELECT id FROM question WHERE kind = 'choice' ORDER BY id LIMIT 1").fetchone()[0]
    q = client.get(f"/api/pet/quiz/{qid}", headers=H).json()
    assert q["question_id"] == qid and q["kind"] == "choice" and q["stem"] and 2 <= len(q["options"]) <= 4
    short = conn.execute("SELECT id FROM question WHERE kind = 'short_answer'").fetchone()[0]
    assert client.get(f"/api/pet/quiz/{short}", headers=H).status_code == 409
    assert client.get("/api/pet/quiz/999999", headers=H).status_code == 404


def test_talk_pace_is_a_setting(client: TestClient) -> None:
    assert client.get("/api/pet", headers=H).json()["talk_every_s"] == 45 * 60
    client.patch("/api/settings", json={"pet.talk": "off"}, headers=H)
    assert client.get("/api/pet", headers=H).json()["talk_every_s"] == 0
    assert client.get("/api/pet/line", headers=H).json() is None
    assert client.patch("/api/settings", json={"pet.talk": "always"}, headers=H).status_code == 422


def test_the_pet_character_is_a_setting(client: TestClient) -> None:
    """DESIGN §6 (owner, 2026-11-22): 莓莓 or 汐汐; the page draws whichever the backend says."""
    assert client.get("/api/pet", headers=H).json()["character"] == "berry"
    r = client.patch("/api/settings", json={"pet.character": "tide"}, headers=H)
    assert r.status_code == 200 and r.json()["pet"]["character"] == "tide"
    assert client.get("/api/pet", headers=H).json()["character"] == "tide"
    assert client.patch("/api/settings", json={"pet.character": "coco"}, headers=H).status_code == 422


def test_the_pet_sound_is_a_setting_and_quiet_in_focus_mode(client: TestClient) -> None:
    """DESIGN §6 声音: on by default at a middle volume; off in focus mode."""
    pet = client.get("/api/pet", headers=H).json()
    assert pet["sound"] is True and pet["volume"] == 60
    assert client.get("/api/pet?focus=true", headers=H).json()["sound"] is False
    client.post("/api/pet/quiet", headers=H)
    assert client.get("/api/pet", headers=H).json()["sound"] is False
    r = client.patch("/api/settings", json={"pet.sound": False, "pet.volume": 40}, headers=H)
    assert r.status_code == 200 and r.json()["pet"]["sound"] is False and r.json()["pet"]["volume"] == 40
    assert client.get("/api/pet", headers=H).json()["sound"] is False
    assert client.patch("/api/settings", json={"pet.volume": 55}, headers=H).status_code == 422


def test_a_config_naming_a_retired_pet_gets_the_default_one() -> None:
    """墨团 and 可可 were removed on 2026-11-22; an old config must still load."""
    from linja.settings import config as cfgmod

    assert cfgmod._pet_settings({"character": "mochi"}).character == "berry"
    assert cfgmod._pet_settings({"character": "tide"}).character == "tide"
