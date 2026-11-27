"""Background executor lanes (ARCHITECTURE §11 后台执行器, owner 2026-11-19: agents in parallel)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.learning import batches
from linja.scheduler.executor import LEARNING_OFFSET, Executor, parallel_runs
from tests.conftest import H


def _queue(client: TestClient, title: str) -> int:
    aid = int(client.post("/api/assignments", json={"title": title, "text": "x"}, headers=H).json()["id"])
    assert client.post(f"/api/assignments/{aid}/start", json={}, headers=H).status_code == 202
    return aid


def _until(check: Callable[[], bool], timeout_s: float = 30) -> None:
    deadline = time.monotonic() + timeout_s
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def _state(ctx: services.Context, aid: int) -> str:
    conn = ctx.connect()
    try:
        return str(conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0])
    finally:
        conn.close()


def _wrap_solver(ctx: services.Context, before: Callable[[Path], None]) -> None:
    backend = ctx.extra["backend"]
    original = backend.run

    def run(workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Any = None) -> Any:
        before(workdir)
        return original(workdir, prompt, timeout_s, log_dir, on_activity)

    backend.run = run


def test_two_assignments_run_side_by_side(client: TestClient, ctx: services.Context) -> None:
    a, b = _queue(client, "Essay A"), _queue(client, "Essay B")
    both = threading.Barrier(2, timeout=15)  # passes only if both Solvers are working at once
    folders: list[str] = []

    def meet(workdir: Path) -> None:
        folders.append(workdir.name)
        both.wait()

    _wrap_solver(ctx, meet)
    ex = Executor(ctx, interval_s=0.05)
    ex.start()
    try:
        _until(lambda: _state(ctx, a) == "READY" and _state(ctx, b) == "READY")
    finally:
        ex.stop()
    assert sorted(folders) == ["solver", "solver-1"]  # never the same scratch folder


def test_one_at_a_time_when_the_student_says_so(client: TestClient, ctx: services.Context) -> None:
    cfg = ctx.load_config()
    cfg.executor.parallel_runs = 1
    ctx.save_config(cfg)
    a, b = _queue(client, "Essay A"), _queue(client, "Essay B")
    inside, most = [0], [0]
    gate = threading.Lock()

    def count(_: Path) -> None:
        with gate:
            inside[0] += 1
            most[0] = max(most[0], inside[0])
        time.sleep(0.3)
        with gate:
            inside[0] -= 1

    _wrap_solver(ctx, count)
    ex = Executor(ctx, interval_s=0.05)
    ex.start()
    try:
        _until(lambda: _state(ctx, a) == "READY" and _state(ctx, b) == "READY")
    finally:
        ex.stop()
    assert most[0] == 1


def test_learning_does_not_wait_for_assignments(
    client: TestClient, ctx: services.Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    aid = _queue(client, "Essay")
    conn = ctx.connect()
    course_id = int(conn.execute("SELECT course_id FROM assignment WHERE id = ?", (aid,)).fetchone()[0])
    bid = batches.request(conn, course_id, "user", [], "")
    learned = threading.Event()

    def fake_batch(_ctx: services.Context, c: Any, batch_id: int) -> None:
        c.execute("UPDATE learning_batch SET status = 'done' WHERE id = ?", (batch_id,))
        learned.set()

    monkeypatch.setattr(services, "run_learning_batch", fake_batch)
    seen: list[bool] = []
    _wrap_solver(ctx, lambda _: seen.append(learned.wait(15)))  # the Solver is busy until the Coach is done
    ex = Executor(ctx, interval_s=0.05)
    ex.start()
    try:
        _until(lambda: _state(ctx, aid) == "READY")
    finally:
        ex.stop()
    assert seen == [True]
    assert conn.execute("SELECT status FROM learning_batch WHERE id = ?", (bid,)).fetchone()[0] == "done"


def test_leftover_lock_files_do_not_stop_the_executor(
    client: TestClient, ctx: services.Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-11-19: a killed backend left its lock file and nothing ran for two days."""
    aid = _queue(client, "Essay")
    (ctx.data_dir / "run.lock").write_text("51812", encoding="utf-8")  # the old kind
    locks = ctx.data_dir / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    for name in (f"assignment-{aid}", "learning", "solver", "review"):
        (locks / f"{name}.lock").write_text("51812", encoding="utf-8")
    conn = ctx.connect()
    course_id = int(conn.execute("SELECT course_id FROM assignment WHERE id = ?", (aid,)).fetchone()[0])
    bid = batches.request(conn, course_id, "user", [], "")
    conn.execute("UPDATE learning_batch SET status = 'running' WHERE id = ?", (bid,))  # its process died
    monkeypatch.setattr(
        services,
        "run_learning_batch",
        lambda _ctx, c, batch_id: c.execute("UPDATE learning_batch SET status = 'done' WHERE id = ?", (batch_id,)),
    )
    assert Executor(ctx).tick() == aid
    assert Executor(ctx).tick() == -LEARNING_OFFSET - bid


def test_the_setting_is_kept_between_one_and_four() -> None:
    assert [parallel_runs(n) for n in (0, 1, 2, 4, 9)] == [1, 1, 2, 4, 4]


def test_the_chat_shows_the_runs_work_log(client: TestClient, ctx: services.Context) -> None:
    """REQUIREMENTS §4.12 (owner, 2026-11-19): Main's workflow, live, in the chat."""
    aid = _queue(client, "Essay")
    waiting = client.get(f"/api/assignments/{aid}/activity", headers=H).json()
    assert waiting["queue"] == {"ahead": 0, "running": 0, "limit": 2, "blocked": None} and waiting["steps"] == []
    assert Executor(ctx).tick() == aid
    log = client.get(f"/api/assignments/{aid}/activity", headers=H).json()
    assert log["queue"] is None and log["run"]["status"] == "done"
    steps = [(s["role"], s["kind"], s["detail"].get("state")) for s in log["steps"]]
    assert steps[0] == ("main", "run_started", None)
    for expected in (("main", "step", "ANALYZING"), ("solver", "step", "SOLVING"), ("main", "step", "REVIEWING")):
        assert expected in steps
    assert steps[-1] == ("main", "ended", "READY")
    assert any(s["kind"] == "decided" and s["detail"]["action"] for s in log["steps"])
    work = [(s["detail"]["what"], s["text"]) for s in log["steps"] if s["kind"] == "activity"]
    assert work == [("note", "Reading the assignment first."), ("command", "python check.py")]
    assert log["activity_total"] == 2
    assert client.get("/api/assignments/9999/activity", headers=H).status_code == 404


def test_parallel_runs_can_be_set_from_one_to_four(client: TestClient) -> None:
    r = client.patch("/api/settings", json={"executor.parallel_runs": 3}, headers=H)
    assert r.status_code == 200 and r.json()["executor"]["parallel_runs"] == 3
    for bad in (0, 5, True, "2"):
        assert client.patch("/api/settings", json={"executor.parallel_runs": bad}, headers=H).status_code == 422


def test_a_deadline_that_passed_in_the_queue_is_not_started(client: TestClient, ctx: services.Context) -> None:
    """REQUIREMENTS §4.6.1: no work, and no AI quota, on what can no longer be handed in."""
    aid = _queue(client, "Lab 10")
    conn = ctx.connect()
    conn.execute("UPDATE assignment SET due_at = '2020-01-01T00:00:00Z' WHERE id = ?", (aid,))
    assert Executor(ctx).tick() is None
    assert _state(ctx, aid) == "QUEUED"
    conn.execute("UPDATE assignment SET due_at = '2999-01-01T00:00:00Z' WHERE id = ?", (aid,))  # extended
    assert Executor(ctx).tick() == aid
