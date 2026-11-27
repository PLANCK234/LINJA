"""Inactive assignments (REQUIREMENTS §4.6.1), per-role AI choice (§7) and the relay
flow shown on the assignment page (DESIGN §5)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.backends.cli_codex import CodexBackend
from linja.core import activity
from linja.scheduler.executor import Executor
from linja.settings import config as cfgmod
from tests.conftest import H

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("due", "lock", "types", "expected"),
    [
        (None, None, [], True),  # locally added: always active
        ("2026-11-17T00:00:00Z", None, ["online_upload"], True),
        ("2026-11-15T00:00:00Z", None, ["online_upload"], True),  # past due, within a week: missing
        ("2026-11-08T00:00:00Z", None, ["online_upload"], False),  # more than a week past due
        (None, "2026-11-15T00:00:00Z", ["online_upload"], False),  # closed: cannot be handed in
        ("2026-11-17T00:00:00Z", "2026-11-15T00:00:00Z", ["online_upload"], False),  # closed early
        ("2026-11-17T00:00:00Z", None, ["on_paper"], False),
        ("2026-11-17T00:00:00Z", None, ["none"], False),
        ("2026-11-17T00:00:00Z", None, ["none", "online_text_entry"], True),
        (None, None, '["on_paper"]', False),  # JSON text as stored in the database
    ],
)
def test_is_active(due: str | None, lock: str | None, types: list[str] | str, expected: bool) -> None:
    assert activity.is_active(due, lock, types, NOW) is expected


def test_sql_condition_matches_python(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TEMP TABLE t (due_at TEXT, lock_at TEXT, submission_types TEXT, submission_state TEXT, "
        "submitted_at TEXT, excused INTEGER, hidden INTEGER, sort_json TEXT)"
    )
    cases = [
        (d, lk, json.dumps(ty), st, at, ex, hi, sj)
        for d in (None, "2026-11-08T00:00:00Z", "2026-11-10T00:00:00Z", "2026-11-15T00:00:00Z", "2026-11-17T00:00:00Z")
        for lk in (None, "2026-11-15T00:00:00Z", "2026-11-17T00:00:00Z")
        for ty in ([], ["on_paper"], ["none", "on_paper"], ["online_upload"], ["on_paper", "online_url"])
        for st, at in ((None, None), ("unsubmitted", None), ("submitted", "2026-11-14T00:00:00Z"), ("graded", None))
        for ex in (0, 1)
        for hi in (0, 1)
        for sj in (None, '{"work": true}', '{"work": false}')
    ]
    conn.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?, ?)", cases)
    rows = conn.execute(
        f"SELECT *, {activity.active_sql('t')} AS ok FROM t t WHERE 1 = ?",
        (activity.now_iso(NOW), 1),
    ).fetchall()
    assert len(rows) == len(cases)
    for r in rows:
        assert bool(r["ok"]) is activity.is_active(r[0], r[1], r[2], NOW, row=r), tuple(r)


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ({"submission_state": "submitted", "submitted_at": "2026-11-14T00:00:00Z"}, "submitted"),
        ({"submission_state": "pending_review"}, "submitted"),
        ({"submission_state": "graded"}, "graded"),
        ({"submission_state": "unsubmitted", "submitted_at": "2026-11-14T00:00:00Z"}, "submitted"),
        ({"excused": 1}, "excused"),
        ({"hidden": 1, "submission_state": "submitted"}, "hidden"),
        ({"due_at": "2026-11-15T00:00:00Z"}, "missing"),
        ({"due_at": "2026-11-01T00:00:00Z"}, "old_missing"),
        ({"due_at": "2026-11-17T00:00:00Z"}, "open"),
        ({"lock_at": "2026-11-15T00:00:00Z"}, "closed"),
        ({"submission_types": '["on_paper"]'}, "offline"),
        ({"sort_json": '{"work": false, "group": "通知"}', "due_at": "2026-11-17T00:00:00Z"}, "not_work"),
        ({"sort_json": '{"work": true}', "due_at": "2026-11-17T00:00:00Z"}, "open"),
    ],
)
def test_the_students_own_submission_decides_first(record: dict[str, object], expected: str) -> None:
    """REQUIREMENTS §4.6.1 (2026-11-27): handed in on Canvas means LINJA leaves it alone."""
    assert activity.status({"submission_types": '["online_upload"]'} | record, NOW) == expected


def _add(client: TestClient, title: str, due_at: str | None = None) -> int:
    body = {"title": title, "text": "x"} | ({"due_at": due_at} if due_at else {})
    r = client.post("/api/assignments", json=body, headers=H)
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def test_past_assignments_are_hidden_and_cannot_start(client: TestClient) -> None:
    live = _add(client, "Live", "2099-01-01T00:00:00Z")
    past = _add(client, "Past", "2020-01-01T00:00:00Z")
    assert [a["id"] for a in client.get("/api/assignments", headers=H).json()] == [live]
    everything = client.get("/api/assignments?all=true", headers=H).json()
    assert {a["id"]: a["active"] for a in everything} == {live: True, past: False}

    detail = client.get(f"/api/assignments/{past}", headers=H).json()
    assert detail["active"] is False and detail["can_start"] is False
    assert client.post(f"/api/assignments/{past}/start", json={}, headers=H).status_code == 409

    # Its TODOs leave the global list and "today", but stay on its own page.
    assert all(t["assignment_id"] != past for t in client.get("/api/todos", headers=H).json())
    assert detail["todos"], "the assignment page still shows its own TODOs"


def test_scratch_lives_next_to_the_course_files(ctx: services.Context, tmp_path: Path) -> None:
    assert ctx.scratch == tmp_path / "ws" / ".linja-scratch"


def test_role_choices_fall_back_and_round_trip(client: TestClient, ctx: services.Context) -> None:
    roles = client.get("/api/settings", headers=H).json()["backend"]["roles"]
    assert set(roles) == {"main", "solver", "coach", "translator", "searcher"}
    assert roles["solver"] == {
        "kind": "",
        "model": "",
        "effort": "",
        "effective_kind": "codex",
        "effective_model": None,
        "auto": False,
    }

    r = client.patch(
        "/api/settings",
        json={"backend.model": "base-model", "backend.roles.solver.model": "strong-model"},
        headers=H,
    )
    assert r.status_code == 200, r.text
    roles = r.json()["backend"]["roles"]
    assert roles["solver"]["effective_model"] == "strong-model"
    assert roles["coach"]["effective_model"] == "base-model"

    assert client.patch("/api/settings", json={"backend.roles.coach.kind": "nope"}, headers=H).status_code == 422
    assert client.patch("/api/settings", json={"backend.roles.judge.model": "m"}, headers=H).status_code == 422

    # Each role gets its own adapter with its own model (no fake factory here).
    cfg = ctx.load_config()
    real = services.Context(data_dir=ctx.data_dir)
    solver, coach = real._raw_backend(cfg, "solver"), real._raw_backend(cfg, "coach")
    assert isinstance(solver, CodexBackend) and solver.model == "strong-model"
    assert isinstance(coach, CodexBackend) and coach.model == "base-model"


def test_old_config_with_plain_role_models_still_loads(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(
        json.dumps({"backend": {"model": "m", "roles": {"solver": "s", "teacher": "old", "ghost": "x"}}}),
        encoding="utf-8",
    )
    cfg = cfgmod.load()
    assert cfg.backend.for_role("solver") == ("codex", "s")
    assert cfg.backend.for_role("translator") == ("codex", "m")
    # The Teacher of an older config (removed 2026-11-23) is ignored, not an error.
    assert "ghost" not in cfg.backend.roles and "teacher" not in cfg.backend.roles


def test_relay_flow_before_and_after_a_run(client: TestClient, ctx: services.Context) -> None:
    aid = _add(client, "Essay")
    flow = client.get(f"/api/assignments/{aid}/flow", headers=H).json()
    assert flow["run_id"] is None
    assert [(s["role"], s["status"]) for s in flow["steps"]] == [
        ("main", "pending"),
        ("solver", "pending"),
        ("coach", "pending"),
    ]

    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    assert Executor(ctx).tick() == aid
    flow = client.get(f"/api/assignments/{aid}/flow", headers=H).json()
    assert flow["run_status"] == "done"
    assert [s["status"] for s in flow["steps"]] == ["done"] * 3
    assert flow["steps"][1]["rounds"] == 1
    assert all(s["backend"] == "fake" for s in flow["steps"])
    assert client.get("/api/assignments/9999/flow", headers=H).status_code == 404


def test_relay_flow_marks_where_a_run_stopped(client: TestClient, ctx: services.Context) -> None:
    aid = _add(client, "Essay")
    db = ctx.connect()
    db.execute(
        "INSERT INTO run (assignment_id, status, step, started_at) VALUES (?, 'failed', 'REVIEWING', 'x')", (aid,)
    )
    assert [s["status"] for s in services.flow(db, aid)["steps"]] == ["done", "failed", "pending"]
    db.execute(
        "INSERT INTO run (assignment_id, status, step, pack_id, started_at) "
        "VALUES (?, 'blocked', 'BLOCKED', 'general', 'x')",
        (aid,),
    )
    assert [s["status"] for s in services.flow(db, aid)["steps"]] == ["done", "blocked", "pending"]
