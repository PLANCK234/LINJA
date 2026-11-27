"""What the AI costs and when LINJA holds back (REQUIREMENTS §7.1, ARCHITECTURE 8.1)."""

from __future__ import annotations

import sqlite3
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import services, usage
from linja.backends import BackendError, ChatResult, SolverResult, Usage
from linja.scheduler import executor as executor_mod
from linja.settings import config as cfgmod
from tests.conftest import H

SOON = int(time.time()) + 9000


@pytest.fixture(autouse=True)
def _fresh_state() -> None:
    usage._BLOCKED.clear()
    usage._READ_FAILED_AT = 0.0


def _call(conn: sqlite3.Connection, tokens: int = 1000, at: str | None = None, **kw: Any) -> None:
    usage.record(
        conn, kw.get("role", "coach"), kw.get("kind", "codex"), kw.get("model", "gpt-6-sol"),
        Usage(tokens, kw.get("cached", 0), kw.get("out", 0)), 1.0, kw.get("ok", True),
    )  # fmt: skip
    if at:
        conn.execute("UPDATE llm_call SET at = ? WHERE id = (SELECT MAX(id) FROM llm_call)", (at,))


def _reading(conn: sqlite3.Connection, pct: float, week: float = 1, resets: int = SOON, at: str | None = None) -> None:
    usage.save_windows(conn, usage.Windows("plus", (pct, 300, resets), (week, 10080, resets + 99999)))
    if at:
        conn.execute("UPDATE quota_reading SET at = ? WHERE id = (SELECT MAX(id) FROM quota_reading)", (at,))


# -------------------------------------------------------------- prices


def test_every_price_names_its_official_source() -> None:
    for p in usage.prices()["models"]:
        assert p["source"].startswith("https://") and p["currency"] in ("USD", "CNY")
        assert p["input"] > 0 and p["output"] > 0


def test_cost_counts_cached_input_at_its_own_price() -> None:
    # gpt-6-sol: 2 / 0.20 / 10 per million.
    assert usage.cost_usd("gpt-6-sol", 1_000_000, 0, 0, 7) == pytest.approx(2.0)
    assert usage.cost_usd("gpt-6-sol", 1_000_000, 1_000_000, 0, 7) == pytest.approx(0.2)
    assert usage.cost_usd("gpt-6-sol", 0, 0, 1_000_000, 7) == pytest.approx(10.0)
    assert usage.cost_usd("glm-5.3", 1_000_000, 0, 0, 8.0) == pytest.approx(1.0)  # 8 yuan
    assert usage.cost_usd("qwen4-max", 1_000_000, 1_000_000, 0, 10.0) == pytest.approx(1.0)  # no cache price


def test_a_model_without_a_price_gets_none() -> None:
    assert usage.cost_usd("kimi-k3.1-pro", 10, 0, 10, 7) is None
    assert usage.cost_usd(None, 10, 0, 10, 7) is None


def test_names_match_whole_models_only() -> None:
    assert usage.price_of("gpt-6-sol-1015")["match"] == "gpt-6-sol"  # type: ignore[index]
    assert usage.price_of("gpt-6-solar") is None
    assert usage.price_of("my-gpt-6-sol") is None


def test_prices_change_on_their_date() -> None:
    before = usage.cost_usd("gemini-4-argon", 1_000_000, 0, 0, 7, "2026-11-30")
    after = usage.cost_usd("gemini-4-argon", 1_000_000, 0, 0, 7, "2026-12-01")
    assert (before, after) == (pytest.approx(2.0), pytest.approx(4.0))


def test_credits_follow_the_codex_table() -> None:
    per_usd = usage.prices()["credits_per_usd"]
    for model, credits in (("gpt-6.2-sol", 50), ("gpt-6.2-astra", 200), ("gpt-6-astra", 250), ("gpt-6-luna", 2.5)):
        assert (usage.cost_usd(model, 1_000_000, 0, 0, 1) or 0) * per_usd == pytest.approx(credits)


# -------------------------------------------------------------- recording


class Backend:
    name, model = "fake", "m"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def complete(self, prompt: str, schema: Any = None) -> ChatResult:
        if self.fail:
            raise BackendError("no network")
        return ChatResult("hi", None, Usage(100, 40, 7, 3))

    def run(self, *a: Any, **k: Any) -> SolverResult:
        return SolverResult(0, False, 1.0, Usage(500, 0, 50))


def test_every_call_is_recorded_without_its_content(ctx: services.Context) -> None:
    m = usage.Metered(Backend(), ctx.connect, "coach", "codex", "gpt-6-sol")
    assert m.name == "fake" and m.complete("a secret prompt").text == "hi"
    m.run()
    with pytest.raises(BackendError):
        usage.Metered(Backend(fail=True), ctx.connect, "main", "codex", "gpt-6-sol").complete("x")
    conn = ctx.connect()
    rows = [tuple(r) for r in conn.execute("SELECT role, input_tokens, cached_tokens, output_tokens, ok FROM llm_call")]
    assert rows == [("coach", 100, 40, 7, 1), ("coach", 500, 0, 50, 1), ("main", 0, 0, 0, 0)]
    assert "secret" not in str([tuple(r) for r in conn.execute("SELECT * FROM llm_call")])
    conn.close()


def test_counting_never_costs_an_answer() -> None:
    def broken() -> sqlite3.Connection:
        raise sqlite3.OperationalError("disk is full")

    assert usage.Metered(Backend(), broken, "coach", "codex", None).complete("x").text == "hi"


def test_roles_are_counted_through_the_context(ctx: services.Context) -> None:
    ai = ctx.backend(ctx.load_config(), "translator")
    assert isinstance(ai, usage.Metered)


# -------------------------------------------------------------- the plan's windows


def test_only_the_windows_are_kept_from_codex() -> None:
    w = usage.parse_windows(
        {
            "rateLimits": {
                "planType": "plus",
                "primary": {"usedPercent": 12, "windowDurationMins": 300, "resetsAt": 5},
                "secondary": None,
                "credits": {"balance": "9", "hasCredits": True, "unlimited": False},
            }
        }
    )
    assert w == usage.Windows("plus", (12.0, 300, 5), None)


def test_a_window_that_was_reset_is_empty(conn: sqlite3.Connection) -> None:
    _reading(conn, 90, resets=int(time.time()) - 10)
    assert usage.current_pct(usage.latest(conn), "primary") == 0.0


def test_readings_are_not_repeated_and_failures_wait(conn: sqlite3.Connection) -> None:
    calls = []

    def read() -> usage.Windows:
        calls.append(1)
        return usage.Windows("plus", (1.0, 300, SOON), None)

    assert usage.refresh(conn, read, 600) is None and usage.refresh(conn, read, 600) is None
    assert len(calls) == 1

    def broken() -> usage.Windows:
        calls.append(1)
        raise BackendError("codex is not installed")

    conn.execute("DELETE FROM quota_reading")
    assert "not installed" in (usage.refresh(conn, broken, 600) or "")
    assert usage.refresh(conn, broken, 600) == "waiting" and len(calls) == 2
    assert usage.refresh(conn, None, 600) is None  # tests and machines without Codex


def test_the_size_of_a_window_is_measured(conn: sqlite3.Connection) -> None:
    now = datetime.now(UTC)

    def at(minutes: int) -> str:
        return (now - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")

    _reading(conn, 10, at=at(60))
    assert usage.window_credits(conn) is None  # one reading says nothing
    _call(conn, 1_000_000, at=at(50))  # 2 USD = 50 credits
    _reading(conn, 12, at=at(40))
    assert usage.window_credits(conn) is None  # 2 points: rounding would decide
    _call(conn, 1_000_000, at=at(30))
    _reading(conn, 30, at=at(20))  # 100 credits for 20 points
    size = usage.window_credits(conn)
    assert size is not None and size["credits"] == pytest.approx(500)
    # Codex used elsewhere at the same time: the rise is bigger than ours, the size smaller.
    _reading(conn, 60, at=at(10))
    again = usage.window_credits(conn)
    assert again is not None and again["credits"] == pytest.approx(500)
    # Another window is measured by itself.
    _reading(conn, 2, resets=SOON + 18000, at=at(5))
    assert (usage.window_credits(conn) or {})["credits"] == pytest.approx(500)


# -------------------------------------------------------------- limits


def test_pause_and_daily_limit_hold_everything(conn: sqlite3.Connection) -> None:
    cfg = cfgmod.Config()
    assert {usage.blocked(conn, cfg, w) for w in ("background", "start", "ask")} == {None}
    cfg.usage.daily_tokens = 1500
    _call(conn, 1000)
    assert usage.blocked(conn, cfg, "ask") is None
    _call(conn, 400, out=100)
    assert {usage.blocked(conn, cfg, w) for w in ("background", "start", "ask")} == {"daily"}
    cfg.usage.paused = True
    assert usage.blocked(conn, cfg, "ask") == "paused"


def test_yesterdays_use_does_not_count_today(conn: sqlite3.Connection) -> None:
    cfg = cfgmod.Config()
    cfg.usage.daily_tokens = 100
    _call(conn, 1000, at=(datetime.now(UTC) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert usage.blocked(conn, cfg, "ask") is None


def test_the_window_is_kept_for_the_student(conn: sqlite3.Connection) -> None:
    cfg = cfgmod.Config()
    _reading(conn, 71, week=10)
    assert usage.blocked(conn, cfg, "background") == "window"
    assert usage.blocked(conn, cfg, "start") is None and usage.blocked(conn, cfg, "ask") is None
    _reading(conn, 10, week=90)
    assert usage.blocked(conn, cfg, "background") == "week"
    cfg.backend.roles["coach"] = cfgmod.RoleBackend(kind="deepseek")
    assert usage.blocked(conn, cfg, "background", "coach") is None  # not on the GPT plan
    assert usage.blocked(conn, cfg, "background", "translator") == "week"
    cfg.usage.background_week_pct = 0
    assert usage.blocked(conn, cfg, "background", "translator") is None


def test_a_batch_never_passes_the_days_limit(conn: sqlite3.Connection) -> None:
    cfg = cfgmod.Config()
    assert usage.batch_tokens(conn, cfg) == cfg.learning.max_batch_tokens
    cfg.usage.daily_tokens = 5000
    _call(conn, 4000)
    assert usage.batch_tokens(conn, cfg) == 1000


def test_gates_stop_questions_but_not_work_let_in(ctx: services.Context) -> None:
    services.update_settings(ctx, {"usage.paused": True})
    cfg = ctx.load_config()
    with pytest.raises(usage.UsageLimit, match="paused"):
        ctx.backend(cfg, "coach").complete("hello")
    assert ctx.backend(cfg, "coach", gate=False)._gate is None


def test_the_executor_waits_and_carries_on(ctx: services.Context, monkeypatch: pytest.MonkeyPatch) -> None:
    conn = ctx.connect()
    conn.execute(
        "INSERT INTO course (source, external_id, name, code, dir, learn) VALUES ('local', '1', 'C', 'C', 'd', 1)"
    )
    ran: list[int] = []
    monkeypatch.setattr(services, "run_learning_batch", lambda c, conn, bid: ran.append(bid))

    def batch(reason: str) -> None:
        conn.execute(
            "INSERT INTO learning_batch (course_id, reason, status, created_at) VALUES (1, ?, 'pending', 'x')",
            (reason,),
        )

    batch("materials_changed")
    _reading(conn, 95)
    ex = executor_mod.Executor(ctx)
    ex.tick_learning()
    ex.tick_learning()
    assert ran == []
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'usage_limited'").fetchone()[0] >= 1
    n = conn.execute("SELECT COUNT(*) FROM event WHERE type = 'usage_limited'").fetchone()[0]
    ex.tick_learning()
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'usage_limited'").fetchone()[0] == n  # once
    _reading(conn, 5)
    ex.tick_learning()
    assert ran == [1]
    conn.execute("UPDATE learning_batch SET status = 'done'")
    _reading(conn, 95)
    batch("user")  # the student asked for it: only a pause or the day's limit stops it
    ex.tick_learning()
    assert ran == [1, 2]
    conn.close()


# -------------------------------------------------------------- the page


def test_the_report(client: TestClient, ctx: services.Context) -> None:
    conn = ctx.connect()
    _call(conn, 1_000_000, role="solver", out=100_000)
    _call(conn, 2000, role="coach", kind="kimi", model="kimi-k3.1-pro")
    _call(conn, 0, role="coach", ok=False)
    _reading(conn, 20)
    conn.close()
    r = client.get("/api/usage", headers=H).json()
    assert r["windows"]["plan"] == "plus" and r["windows"]["primary"]["pct"] == 20
    solver = next(x for x in r["rows"] if x["role"] == "solver")
    assert solver["usd"] == pytest.approx(3.0) and solver["windows"] is None  # not measured yet
    assert solver["windows_range"] == [pytest.approx(1 / 150), pytest.approx(1 / 15)]
    kimi = next(x for x in r["rows"] if x["kind"] == "kimi")
    assert kimi["usd"] is None and kimi["windows_range"] is None
    failed = next(x for x in r["rows"] if x["failed"])
    assert failed["windows_range"] == [0, 0]
    assert r["today"]["unpriced"] == 1 and len(r["days"]) == 14 and r["days"][-1]["tokens"] == 1_102_000
    assert r["blocked"] == {"background": None, "start": None, "ask": None}
    assert r["prices"]["sources"] == ["https://developers.openai.com/api/docs/pricing"]


@pytest.mark.parametrize(
    "change",
    [
        {"usage.background_5h_pct": 101},
        {"usage.daily_tokens": -1},
        {"usage.paused": "yes"},
        {"usage.cny_per_usd": 0},
    ],
)
def test_bad_limits_are_refused(client: TestClient, change: dict[str, Any]) -> None:
    assert client.patch("/api/settings", json=change, headers=H).status_code == 422
