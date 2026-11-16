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
