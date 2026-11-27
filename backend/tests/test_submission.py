"""Submission service (ARCHITECTURE §12) and scheduler (§11) with a fake target and clock."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from linja import services
from linja.core import todos
from linja.scheduler.scheduler import Scheduler, effective_policy
from linja.settings import config as cfgmod
from linja.submission import service as sub
from linja.submission.service import NetworkError, Outcome, TargetState, UncertainError
from tests.conftest import make_assignment, make_course

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class FakeTarget:
    name = "fake"

    def __init__(
        self,
        state: TargetState | None = None,
        network_failures: int = 0,
        uncertain: bool = False,
        confirms: bool = True,
    ) -> None:
        self._state = state or TargetState(False, None)
        self.network_failures = network_failures
        self.uncertain = uncertain
        self.confirms = confirms
        self.submits: list[list[str]] = []
        self.confirm_calls = 0

    def state(self, assignment: sqlite3.Row) -> TargetState:
        return self._state

    def submit(self, assignment: sqlite3.Row, files: list[Path]) -> dict[str, Any]:
        self.submits.append([f.name for f in files])
        if self.network_failures > 0:
            self.network_failures -= 1
            raise NetworkError("connection refused")
        if self.uncertain:
            raise UncertainError("timed out after sending")
        return {"attempt": len(self.submits)}

    def confirm(self, assignment: sqlite3.Row, receipt: dict[str, Any]) -> bool:
        self.confirm_calls += 1
        return self.confirms


def ready_assignment(
    conn: sqlite3.Connection, tmp_path: Path, due: datetime | None = None, candidate: bool = True
) -> int:
    course = conn.execute("SELECT * FROM course").fetchone() or make_course(conn, tmp_path / "ws")
    aid = make_assignment(
        conn, course, state="READY", ext=str(len(conn.execute("SELECT id FROM assignment").fetchall()) + 900)
    )
    adir = Path(conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()["dir"])
    vdir = adir / "ai" / "v1"
    vdir.mkdir(parents=True)
    (vdir / "essay.md").write_text("final essay", "utf-8")
    manifest = [{"path": "essay.md", "size": 11, "sha256": hashlib.sha256(b"final essay").hexdigest()}]
    cur = conn.execute(
        "INSERT INTO artifact (assignment_id, origin, version, path, manifest_json, created_at) "
        "VALUES (?, 'ai', 1, ?, ?, 'now')",
        (aid, str(vdir), json.dumps(manifest)),
    )
    if candidate:
        sub.set_candidate(conn, aid, int(cur.lastrowid or 0))
    if due is not None:
        conn.execute("UPDATE assignment SET due_at = ? WHERE id = ?", (due.strftime("%Y-%m-%dT%H:%M:%SZ"), aid))
    return aid


def statuses(conn: sqlite3.Connection) -> list[str]:
    return [r["status"] for r in conn.execute("SELECT status FROM submission ORDER BY id")]


# ------------------------------------------------------------------ service


def test_confirmed_submission_is_archived(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    target = FakeTarget()
    r = sub.submit(conn, aid, "manual", target)
    assert r.outcome is Outcome.CONFIRMED and statuses(conn) == ["CONFIRMED"]
    assert target.submits == [["essay.md"]]
    adir = Path(conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()["dir"])
    [archived] = list((adir / "submit").iterdir())
    assert (archived / "files" / "essay.md").read_text("utf-8") == "final essay"
    assert json.loads((archived / "receipt.json").read_text("utf-8"))["confirmed"] is True


def test_same_content_is_never_submitted_twice(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    target = FakeTarget()
    sub.submit(conn, aid, "manual", target)
    r = sub.submit(conn, aid, "manual", target)
    assert r.outcome is Outcome.REFUSED and "duplicate" in r.reason
    assert len(target.submits) == 1


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (lambda c, a: c.execute("UPDATE assignment SET state = 'SOLVING' WHERE id = ?", (a,)), "state SOLVING"),
        (lambda c, a: c.execute("UPDATE artifact SET is_candidate = 0"), "no_candidate"),
        (lambda c, a: todos.add(c, todos.NewTodo(todos.Kind.NEEDS_USER, "blocking", "sign"), a), "blocking_todos"),
    ],
)
def test_preconditions_refuse_without_touching_the_target(conn, tmp_path, setup, reason) -> None:
    aid = ready_assignment(conn, tmp_path)
    setup(conn, aid)
    target = FakeTarget()
    r = sub.submit(conn, aid, "manual", target)
    assert (r.outcome, r.reason) == (Outcome.REFUSED, reason)
    assert target.submits == [] and statuses(conn) == []


def test_info_todos_do_not_block(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    todos.add(conn, todos.NewTodo(todos.Kind.AI_POLICY, "info", "policy"), aid)
    assert sub.submit(conn, aid, "manual", FakeTarget()).outcome is Outcome.CONFIRMED


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        (TargetState(True, None), "locked"),
        (TargetState(False, 0), "no_attempts_left"),
    ],
)
def test_fresh_target_state_refuses(conn, tmp_path, state, reason) -> None:
    aid = ready_assignment(conn, tmp_path)
    target = FakeTarget(state)
    r = sub.submit(conn, aid, "manual", target)
    assert (r.outcome, r.reason) == (Outcome.REFUSED, reason)
    assert target.submits == [] and statuses(conn) == ["FAILED"]


def test_content_already_upstream_is_not_resubmitted(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    art = sub.candidate(conn, aid)
    target = FakeTarget(TargetState(False, None, {sub.content_key(aid, art)}))
    assert sub.submit(conn, aid, "manual", target).reason == "already_submitted_upstream"
    assert target.submits == []


def test_network_errors_are_retried_twice(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    target = FakeTarget(network_failures=2)
    assert sub.submit(conn, aid, "manual", target).outcome is Outcome.CONFIRMED
    assert len(target.submits) == 3
    aid2 = ready_assignment(conn, tmp_path)
    target2 = FakeTarget(network_failures=3)
    assert sub.submit(conn, aid2, "manual", target2).outcome is Outcome.FAILED
    assert len(target2.submits) == 3
    # A FAILED attempt certainly did not go through, so the same content may be tried again.
    assert sub.submit(conn, aid2, "manual", FakeTarget()).outcome is Outcome.CONFIRMED


def test_uncertain_submission_is_never_retried_only_confirmed(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    target = FakeTarget(uncertain=True, confirms=True)
    assert sub.submit(conn, aid, "manual", target).outcome is Outcome.CONFIRMED
    assert len(target.submits) == 1 and target.confirm_calls == 1


def test_unconfirmed_is_never_shown_as_success(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    r = sub.submit(conn, aid, "manual", FakeTarget(confirms=False))
    assert r.outcome is Outcome.UNCONFIRMED and statuses(conn) == ["UNCONFIRMED"]
    assert [t["kind"] for t in todos.open_todos(conn, aid)] == ["submission_unconfirmed"]
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'urgent_notification'").fetchone()[0] == 1
    # The open 'unconfirmed' TODO blocks a resubmit; even after the user clears it,
    # UNCONFIRMED might have gone through, so the same content is not sent again.
    assert sub.submit(conn, aid, "manual", FakeTarget()).reason == "blocking_todos"
    todos.resolve(conn, todos.open_todos(conn, aid)[0]["id"])
    assert "duplicate" in sub.submit(conn, aid, "manual", FakeTarget()).reason


def test_without_target_nothing_is_written_and_user_is_told(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    r = sub.submit(conn, aid, "manual", None)
    assert r.outcome is Outcome.UNSUPPORTED and statuses(conn) == ["UNSUPPORTED"]
    [todo] = todos.open_todos(conn, aid)
    assert (todo["kind"], todo["level"]) == ("submit_manually", "blocking")


def test_single_candidate_per_assignment(conn, tmp_path) -> None:
    aid = ready_assignment(conn, tmp_path)
    cur = conn.execute(
        "INSERT INTO artifact (assignment_id, origin, version, path, manifest_json, created_at) "
        "VALUES (?, 'user', 1, 'x', '[]', 'now')",
        (aid,),
    )
    sub.set_candidate(conn, aid, int(cur.lastrowid or 0))
    assert conn.execute("SELECT COUNT(*) FROM artifact WHERE is_candidate = 1").fetchone()[0] == 1
    with pytest.raises(LookupError):
        sub.set_candidate(conn, aid, 99999)


# ---------------------------------------------------------------- scheduler


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def sched_env(home: Path, tmp_path: Path) -> tuple[services.Context, sqlite3.Connection, Clock]:
    cfgmod.save(cfgmod.Config(workspace=str(tmp_path / "ws")))
    ctx = services.Context(data_dir=home)
    return ctx, ctx.connect(), Clock(NOW)


def test_reminders_fire_once_per_window(sched_env, tmp_path) -> None:
    ctx, conn, clock = sched_env
    aid = ready_assignment(conn, tmp_path, due=NOW + timedelta(hours=20), candidate=False)
    s = Scheduler(ctx, clock=clock)
    assert s.tick() == [f"remind:{aid}:24h"]
    assert s.tick() == []
    clock.now = NOW + timedelta(hours=18)
    assert s.tick()[-1] == f"remind:{aid}:3h"  # an 18 h jump also reports a wake-up
    assert s.tick() == []


def test_fallback_is_off_by_default(sched_env, tmp_path) -> None:
    ctx, conn, clock = sched_env
    ready_assignment(conn, tmp_path, due=NOW + timedelta(minutes=10))
    target = FakeTarget()
    Scheduler(ctx, clock=clock, target_factory=lambda: target).tick()
    assert target.submits == [] and statuses(conn) == []


def test_on_done_submits_once(sched_env, tmp_path) -> None:
    ctx, conn, clock = sched_env
    aid = ready_assignment(conn, tmp_path)
    services.set_fallback(conn, "assignment", aid, "on_done")
    target = FakeTarget()
    s = Scheduler(ctx, clock=clock, target_factory=lambda: target)
    s.tick()
    s.tick()
    assert len(target.submits) == 1 and statuses(conn) == ["CONFIRMED"]
    assert conn.execute("SELECT trigger FROM submission").fetchone()["trigger"] == "on_done"


def test_before_deadline_window_and_missed_deadline(sched_env, tmp_path) -> None:
    ctx, conn, clock = sched_env
    aid = ready_assignment(conn, tmp_path, due=NOW + timedelta(minutes=90))
    services.set_fallback(conn, "assignment", aid, "before_deadline", 60)
    target = FakeTarget()
    s = Scheduler(ctx, clock=clock, target_factory=lambda: target)
    s.tick()
    assert target.submits == []  # 90 min left, window is 60
    clock.now = NOW + timedelta(minutes=31)
    s.tick()
    assert len(target.submits) == 1

    late = ready_assignment(conn, tmp_path, due=NOW - timedelta(minutes=5))
    services.set_fallback(conn, "assignment", late, "before_deadline", 60)
    log = s.tick()
    assert f"fallback:{late}:missed" in log and len(target.submits) == 1  # never submitted late
    assert [t["kind"] for t in todos.open_todos(conn, late)] == ["fallback"]


def test_blocking_todo_pauses_fallback_then_it_proceeds(sched_env, tmp_path) -> None:
    ctx, conn, clock = sched_env
    aid = ready_assignment(conn, tmp_path, due=NOW + timedelta(minutes=30))
    services.set_fallback(conn, "assignment", aid, "before_deadline", 60)
    blocker = todos.add(conn, todos.NewTodo(todos.Kind.NEEDS_USER, "blocking", "sign it"), aid)
    target = FakeTarget()
    s = Scheduler(ctx, clock=clock, target_factory=lambda: target)
    s.tick()
    s.tick()
    assert target.submits == []
    urgent = conn.execute("SELECT COUNT(*) FROM event WHERE type = 'urgent_notification'").fetchone()[0]
    assert urgent == 1  # told once, not every minute
    todos.resolve(conn, blocker)
    fallback_todo = next(t for t in todos.open_todos(conn, aid) if t["kind"] == "fallback")
    todos.resolve(conn, fallback_todo["id"])
    s.tick()
    assert len(target.submits) == 1


def test_assignment_policy_overrides_course(sched_env, tmp_path) -> None:
    _, conn, _ = sched_env
    aid = ready_assignment(conn, tmp_path)
    course_id = conn.execute("SELECT course_id FROM assignment WHERE id = ?", (aid,)).fetchone()[0]
    services.set_fallback(conn, "course", course_id, "on_done")
    assert effective_policy(conn, aid) == ("on_done", 0)
    services.set_fallback(conn, "assignment", aid, "off")
    assert effective_policy(conn, aid) == ("off", 0)


def test_policy_validation_and_explanation(sched_env, tmp_path) -> None:
    _, conn, _ = sched_env
    aid = ready_assignment(conn, tmp_path)
    conn.execute("UPDATE assignment SET allowed_attempts = 1 WHERE id = ?", (aid,))
    info = services.set_fallback(conn, "assignment", aid, "before_deadline", 30)
    assert info["allowed_attempts"] == 1 and info["can_resubmit_later"] is False
    assert info["computer_must_be_awake"] is True
    for args in (("assignment", aid, "always", 0), ("assignment", aid, "before_deadline", 0), ("team", aid, "off", 0)):
        with pytest.raises(ValueError):
            services.set_fallback(conn, *args)
    with pytest.raises(services.NotFound):
        services.set_fallback(conn, "assignment", 4242, "off")


def test_wake_from_sleep_is_detected(sched_env) -> None:
    ctx, _, clock = sched_env
    s = Scheduler(ctx, interval_s=60, clock=clock)
    s.tick()
    clock.now = NOW + timedelta(hours=8)  # the laptop slept overnight
    assert "wake" in s.tick()


def test_sync_runs_on_interval_only_when_configured(sched_env, monkeypatch) -> None:
    ctx, _, clock = sched_env
    calls: list[int] = []
    monkeypatch.setattr(services, "sync", lambda ctx, conn, courses=None: calls.append(1))
    s = Scheduler(ctx, clock=clock)
    s.tick()
    assert calls == []  # no Canvas configured
    cfg = cfgmod.load()
    cfg.canvas.base_url = "https://canvas.example.edu"
    cfgmod.save(cfg)
    s.tick()
    assert calls == []  # the student has not been told yet what comes down (REQUIREMENTS §8.3)
    cfg.downloads_agreed = True
    cfgmod.save(cfg)
    s.tick()
    s.tick()
    assert calls == [1]
    clock.now = NOW + timedelta(hours=7)
    s.tick()
    assert calls == [1, 1]
