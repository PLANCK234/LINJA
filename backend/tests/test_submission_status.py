"""Work already handed in is known and left alone; missing work within a week is shown; the rest
waits under "More assignments"; the student can hide any (REQUIREMENTS §4.6.1, 2026-11-27)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from linja import services
from tests.conftest import H
from tests.test_sync import FakeClient, run_sync


def _iso(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def _client() -> FakeClient:
    c = FakeClient()
    base = {"description": "", "submission_types": ["online_upload"]}
    c.assignments = [
        base | {"id": 601, "name": "Handed in", "due_at": _iso(timedelta(days=3)),
                "submission": {"workflow_state": "submitted", "submitted_at": _iso(-timedelta(hours=2))}},
        base | {"id": 602, "name": "Graded", "due_at": _iso(-timedelta(days=2)),
                "submission": {"workflow_state": "graded", "submitted_at": None}},
        base | {"id": 603, "name": "Late", "due_at": _iso(-timedelta(days=2)),
                "submission": {"workflow_state": "unsubmitted", "missing": True}},
        base | {"id": 604, "name": "Long gone", "due_at": _iso(-timedelta(days=20)),
                "submission": {"workflow_state": "unsubmitted", "missing": True}},
        base | {"id": 605, "name": "Coming", "due_at": _iso(timedelta(days=5)),
                "submission": {"workflow_state": "unsubmitted"}},
        base | {"id": 606, "name": "Excused", "due_at": _iso(timedelta(days=5)),
                "submission": {"workflow_state": "unsubmitted", "excused": True}},
    ]  # fmt: skip
    return c


def test_the_students_own_submission_comes_with_the_sync(conn: sqlite3.Connection, tmp_path: Path) -> None:
    client = _client()
    run_sync(conn, tmp_path, client)
    shown = {a["title"]: a for a in services.list_assignments(conn)}
    assert set(shown) == {"Late", "Coming"}
    assert shown["Late"]["status"] == "missing" and shown["Late"]["missing"] is True
    everything = {a["title"]: a["status"] for a in services.list_assignments(conn, include_inactive=True)}
    assert everything == {
        "Handed in": "submitted", "Graded": "graded", "Late": "missing", "Long gone": "old_missing",
        "Coming": "open", "Excused": "excused",
    }  # fmt: skip
    # Handed in on Canvas later: the next sync knows, though the assignment itself did not change.
    client.assignments[4]["submission"] = {"workflow_state": "submitted", "submitted_at": _iso(timedelta(0))}
    rep = run_sync(conn, tmp_path, client)
    assert rep.changed == 0
    assert {a["title"] for a in services.list_assignments(conn)} == {"Late"}


def test_handed_in_work_cannot_be_started_and_says_why(client: TestClient, ctx: services.Context) -> None:
    conn = ctx.connect()
    run_sync(conn, ctx.load_config().workspace_path.parent, _client())
    aid = conn.execute("SELECT id FROM assignment WHERE external_id = '601'").fetchone()[0]
    conn.close()
    r = client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    assert r.status_code == 409 and "Canvas" in r.text
    detail = client.get(f"/api/assignments/{aid}", headers=H).json()
    assert detail["status"] == "submitted" and detail["can_start"] is False


def test_the_student_hides_one_and_shows_it_again(client: TestClient, ctx: services.Context) -> None:
    conn = ctx.connect()
    run_sync(conn, ctx.load_config().workspace_path.parent, _client())
    aid = conn.execute("SELECT id FROM assignment WHERE external_id = '605'").fetchone()[0]
    conn.close()
    assert client.put(f"/api/assignments/{aid}/hidden", json={"hidden": True}, headers=H).status_code == 200
    assert aid not in [a["id"] for a in client.get("/api/assignments", headers=H).json()]
    more = {a["id"]: a for a in client.get("/api/assignments?all=true", headers=H).json()}
    assert more[aid]["status"] == "hidden" and more[aid]["hidden"] is True
    client.put(f"/api/assignments/{aid}/hidden", json={"hidden": False}, headers=H)
    assert aid in [a["id"] for a in client.get("/api/assignments", headers=H).json()]
