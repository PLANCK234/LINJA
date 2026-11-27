"""What the AI costs and when LINJA holds back (REQUIREMENTS §7.1, ARCHITECTURE 8.1).

Tokens of different models cannot be compared, so use is also shown on two common scales:
money at the official price, and "how many GPT five-hour allowances". The size of that
allowance is measured on this computer, from the percentages Codex reports and what LINJA
used in between; until then only the published range of messages is given. Prices come
from ``prices.json`` with their sources; a model without one gets none."""

from __future__ import annotations

import json
import logging
import sqlite3
import subprocess
import threading
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from linja.backends import BackendError, ChatResult, SolverResult, Usage
from linja.core.db import record_event, utcnow
from linja.settings import config as cfgmod

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
READ_TIMEOUT_S = 20
MIN_RISE = 5  # percent points between two readings before they say anything about size
CALIBRATION_DAYS = 30
FRESH_PAGE_S = 60
FRESH_BACKGROUND_S = 600


class UsageLimit(BackendError):
    """The student's own limit stopped this call. ``str()`` is the reason code."""


# ------------------------------------------------------------------ prices


@cache
def prices() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((Path(__file__).parent / "prices.json").read_text(encoding="utf-8"))
    return data


def _named(model: str | None, name: str) -> bool:
    """``gpt-6-sol`` also covers dated and suffixed names ("gpt-6-sol-1015"), not others."""
    m = (model or "").lower()
    return m == name or m.startswith(f"{name}-")


def price_of(model: str | None, day: str | None = None) -> dict[str, Any] | None:
    day = day or utcnow()[:10]
    for p in sorted(prices()["models"], key=lambda p: -len(p["match"])):
        if _named(model, p["match"]) and str(p.get("from", "")) <= day:
            return dict(p)
    return None


def cost_usd(
    model: str | None, inp: int, cached: int, out: int, cny_per_usd: float, day: str | None = None
) -> float | None:
    """At the official price; None when there is none. Cached input is part of the input
    and reasoning is part of the output, as the providers count them."""
    p = price_of(model, day)
    if p is None:
        return None
    cached = min(cached, inp)
    cached_price = p["input"] if p["cached"] is None else p["cached"]
    total = ((inp - cached) * p["input"] + cached * cached_price + out * p["output"]) / 1_000_000
    return float(total / cny_per_usd if p["currency"] == "CNY" else total)


def plus_messages(model: str | None) -> tuple[int, int] | None:
    for name, span in prices()["plus_messages_per_5h"]["models"].items():
        if _named(model, name):
            return int(span[0]), int(span[1])
    return None


# ------------------------------------------------------------------ recording


def codex_default_model(home: Path | None = None) -> str | None:
    """The model Codex uses when LINJA names none: the user's own config (read only), if the
    command-line Codex can use it. The Codex desktop app shares that config and may set a model
    only it has (seen 2026-11-26: every call failed with model_not_found); then the first model
    the command line lists for the account (``models_cache.json``, its own order) is used."""
    from linja.backends.cli_codex import codex_home

    base = home or codex_home()
    try:
        data = tomllib.loads((base / "config.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        data = {}
    model = data.get("model") if isinstance(data.get("model"), str) else None
    listed = codex_models(base)
    if listed and model not in listed:
        return listed[0]
    return model


def codex_models(home: Path) -> list[str]:
    """The models the command-line Codex lists for this account, best first ([] if unknown)."""
    try:
        cache = json.loads((home / "models_cache.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    rows = [m for m in cache.get("models", []) if isinstance(m, dict) and m.get("slug")]
    shown = [m for m in rows if m.get("visibility", "list") == "list"]
    return [str(m["slug"]) for m in sorted(shown, key=lambda m: m.get("priority", 99))]


def record(
    conn: sqlite3.Connection, role: str, kind: str, model: str | None, usage: Usage, seconds: float, ok: bool
) -> None:
    conn.execute(
        "INSERT INTO llm_call (at, role, kind, model, input_tokens, cached_tokens, output_tokens, reasoning_tokens, "
        "seconds, ok) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            utcnow(),
            role,
            kind,
            model or "",
            usage.input_tokens,
            usage.cached_input_tokens,
            usage.output_tokens,
            usage.reasoning_output_tokens,
            round(seconds, 1),
            int(ok),
        ),
    )


class Metered:
    """A backend that writes down what each call used. ``gate``: asked before a call; a
    reason code stops it (the student's own limit)."""

    def __init__(
        self,
        inner: Any,
        connect: Callable[[], sqlite3.Connection],
        role: str,
        kind: str,
        model: str | None,
        gate: Callable[[], str | None] | None = None,
    ) -> None:
        self._inner = inner
        self._connect = connect
        self._role = role
        self._kind = kind
        self._model = model
        self._gate = gate

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _write(self, usage: Usage, started: float, ok: bool) -> None:
        try:
            conn = self._connect()
            try:
                record(conn, self._role, self._kind, self._model, usage, time.monotonic() - started, ok)
            finally:
                conn.close()
        except Exception:
            # Counting must never cost the student an answer they already paid for.
            log.warning("could not record AI usage", exc_info=True)

    def _check(self) -> None:
        reason = self._gate() if self._gate is not None else None
        if reason:
            raise UsageLimit(reason)

    def complete(
        self, prompt: str, schema: dict[str, Any] | None = None, images: list[Path] | None = None
    ) -> ChatResult:
        self._check()
        started = time.monotonic()
        try:
            result: ChatResult = (
                self._inner.complete(prompt, schema, images=images) if images else self._inner.complete(prompt, schema)
            )
        except Exception:
            self._write(Usage(), started, False)
            raise
        self._write(result.usage, started, True)
        return result

    def run(self, *args: Any, **kwargs: Any) -> SolverResult:
        self._check()
        started = time.monotonic()
        try:
            result: SolverResult = self._inner.run(*args, **kwargs)
        except Exception:
            self._write(Usage(), started, False)
            raise
        self._write(result.usage, started, result.exit_code == 0)
        return result


# ------------------------------------------------------------------ the GPT plan's windows


@dataclass
class Windows:
    plan: str
    primary: tuple[float, int, int] | None  # percent used, minutes long, resets at (unix)
    secondary: tuple[float, int, int] | None


def parse_windows(result: dict[str, Any]) -> Windows:
    """Only the plan and the two windows are kept; nothing that names the account."""
    snap = result.get("rateLimits") or {}

    def window(raw: Any) -> tuple[float, int, int] | None:
        if not isinstance(raw, dict) or raw.get("usedPercent") is None:
            return None
        return float(raw["usedPercent"]), int(raw.get("windowDurationMins") or 0), int(raw.get("resetsAt") or 0)

    return Windows(str(snap.get("planType") or ""), window(snap.get("primary")), window(snap.get("secondary")))


def read_codex_windows(timeout_s: int = READ_TIMEOUT_S) -> Windows:
    """Ask the installed Codex for its limits (docs/spikes/codex-limits.local.md). Uses no
    quota: no prompt is sent."""
    from linja.backends.cli_codex import find_codex

    exe = find_codex()
    if exe is None:
        raise BackendError("codex is not installed")
    proc = subprocess.Popen(
        [exe, "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        creationflags=CREATE_NO_WINDOW,
    )
    killer = threading.Timer(timeout_s, proc.kill)
    killer.start()
    assert proc.stdin is not None and proc.stdout is not None

    def send(message: dict[str, Any]) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    try:
        client = {"name": "linja", "title": "LINJA", "version": "0.1"}
        send({"method": "initialize", "id": 0, "params": {"clientInfo": client}})
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == 0:
                if "error" in msg:
                    raise BackendError("Codex refused to start its app server")
                send({"method": "initialized", "params": {}})
                params = {"excludeResetCreditDetails": True}
                send({"method": "account/rateLimits/read", "id": 1, "params": params})
            elif msg.get("id") == 1:
                if "result" not in msg:
                    raise BackendError(str((msg.get("error") or {}).get("message") or "no limits reported")[:200])
                return parse_windows(msg["result"])
        raise BackendError("Codex did not report its limits")
    except OSError as err:
        raise BackendError(f"Codex did not report its limits: {err}") from err
    finally:
        killer.cancel()
        # Closing its input ends the app server by itself; on Windows the launcher is a
        # script, so killing only that would leave the server behind.
        try:
            proc.stdin.close()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()
        proc.stdout.close()


def save_windows(conn: sqlite3.Connection, w: Windows) -> None:
    p, s = w.primary or (None, None, None), w.secondary or (None, None, None)
    conn.execute(
        "INSERT INTO quota_reading (at, plan, primary_pct, primary_mins, primary_resets, secondary_pct, "
        "secondary_mins, secondary_resets) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (utcnow(), w.plan, *p, *s),
    )
    old = (datetime.now(UTC) - timedelta(days=CALIBRATION_DAYS * 2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("DELETE FROM quota_reading WHERE at < ?", (old,))


def _age_s(at: str) -> float:
    return (datetime.now(UTC) - datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)).total_seconds()


def latest(conn: sqlite3.Connection) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute("SELECT * FROM quota_reading ORDER BY id DESC LIMIT 1").fetchone()
    return row


_READ_LOCK = threading.Lock()
_READ_FAILED_AT = 0.0


def refresh(conn: sqlite3.Connection, read: Callable[[], Windows] | None, fresh_s: float) -> str | None:
    """A new reading unless one is younger than ``fresh_s``. Returns an error text, or
    None. A failed attempt counts as fresh, so a missing Codex is not asked every second."""
    global _READ_FAILED_AT
    if read is None:
        return None
    row = latest(conn)
    if row is not None and _age_s(row["at"]) < fresh_s:
        return None
    with _READ_LOCK:
        if time.monotonic() - _READ_FAILED_AT < fresh_s and _READ_FAILED_AT:
            return "waiting"
        try:
            save_windows(conn, read())
            _READ_FAILED_AT = 0.0
            return None
        except Exception as err:  # noqa: BLE001 - shown on the usage page; asked again later
            log.info("could not read the Codex limits: %s", err)
            _READ_FAILED_AT = time.monotonic()
            return f"{type(err).__name__}: {err}"[:200]


def current_pct(row: sqlite3.Row | None, which: str) -> float | None:
    """The window's use now: a window that has been reset since the reading is empty."""
    if row is None or row[f"{which}_pct"] is None:
        return None
    resets = row[f"{which}_resets"]
    if resets and time.time() >= int(resets):
        return 0.0
    return float(row[f"{which}_pct"])


# ------------------------------------------------------------------ size of the window


def _codex_credits(conn: sqlite3.Connection, after: str, until: str) -> float:
    total = 0.0
    for r in conn.execute(
        "SELECT model, substr(at, 1, 10) AS day, SUM(input_tokens) AS i, SUM(cached_tokens) AS c, "
        "SUM(output_tokens) AS o FROM llm_call WHERE kind = 'codex' AND at > ? AND at <= ? GROUP BY model, day",
        (after, until),
    ):
        usd = cost_usd(r["model"], r["i"], r["c"], r["o"], 1.0, r["day"])
        total += (usd or 0.0) * prices()["credits_per_usd"]
    return total


def window_credits(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """How much one five-hour window holds, measured: use between two readings of the same
    window, divided by the rise. Other Codex use in the meantime only makes the result
    smaller, so the largest one is the best and is called "at least"."""
    since = (datetime.now(UTC) - timedelta(days=CALIBRATION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute(
        "SELECT * FROM quota_reading WHERE at >= ? AND primary_pct IS NOT NULL ORDER BY id", (since,)
    ).fetchall()
    best: dict[str, Any] | None = None
    start: sqlite3.Row | None = None
    for r in rows:
        same = (
            start is not None
            and r["plan"] == start["plan"]
            and abs(int(r["primary_resets"] or 0) - int(start["primary_resets"] or 0)) <= 120
            and r["primary_pct"] >= start["primary_pct"]
        )
        if not same:
            start = r
            continue
        assert start is not None
        rise = float(r["primary_pct"]) - float(start["primary_pct"])
        if rise < MIN_RISE:
            continue
        used = _codex_credits(conn, start["at"], r["at"])
        if used <= 0:
            continue
        size = used / (rise / 100)
        if best is None or size > best["credits"]:
            best = {
                "credits": size,
                "usd": size / prices()["credits_per_usd"],
                "measured_at": r["at"],
                "plan": r["plan"],
            }
    return best


# ------------------------------------------------------------------ limits


def _local_midnight_utc() -> str:
    local = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def tokens_today(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM llm_call WHERE at >= ?", (_local_midnight_utc(),)
    ).fetchone()
    return int(row[0])


def blocked(conn: sqlite3.Connection, cfg: cfgmod.Config, what: str, role: str = "coach") -> str | None:
    """Why ``what`` ("background", "start" or "ask") has to wait: paused, daily, window,
    week; None when it may go. Allowance percentages hold back background work only, and
    only for a role that runs on the GPT plan."""
    u = cfg.usage
    if u.paused:
        return "paused"
    if u.daily_tokens and tokens_today(conn) >= u.daily_tokens:
        return "daily"
    if what == "background" and cfg.backend.for_role(role)[0] == "codex":
        row = latest(conn)
        for which, limit, reason in (
            ("primary", u.background_5h_pct, "window"),
            ("secondary", u.background_week_pct, "week"),
        ):
            pct = current_pct(row, which)
            if limit and pct is not None and pct >= limit:
                return reason
    return None


def batch_tokens(conn: sqlite3.Connection, cfg: cfgmod.Config) -> int:
    """A learning batch's budget: its own setting, and never past the day's limit."""
    own = cfg.learning.max_batch_tokens
    if not cfg.usage.daily_tokens:
        return own
    left = max(1, cfg.usage.daily_tokens - tokens_today(conn))
    return min(own, left) if own else left


def note_blocked(conn: sqlite3.Connection, what: str, reason: str | None) -> None:
    """One event when a limit starts or stops holding something back, not one a second."""
    if _BLOCKED.get(what) != reason:
        _BLOCKED[what] = reason
        record_event(conn, "usage_limited", what=what, reason=reason or "")


_BLOCKED: dict[str, str | None] = {}


# ------------------------------------------------------------------ the report


def _group(conn: sqlite3.Connection, since: str, cny: float) -> list[dict[str, Any]]:
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for r in conn.execute(
        "SELECT role, kind, model, substr(at, 1, 10) AS day, COUNT(*) AS calls, SUM(ok = 0) AS failed, "
        "SUM(input_tokens) AS i, SUM(cached_tokens) AS c, SUM(output_tokens) AS o FROM llm_call WHERE at >= ? "
        "GROUP BY role, kind, model, day",
        (since,),
    ):
        key = (r["role"], r["kind"], r["model"])
        g = rows.setdefault(
            key,
            {
                "role": r["role"], "kind": r["kind"], "model": r["model"], "calls": 0, "failed": 0,
                "input": 0, "cached": 0, "output": 0, "usd": None,
            },
        )  # fmt: skip
        g["calls"] += r["calls"]
        g["failed"] += r["failed"]
        g["input"] += r["i"]
        g["cached"] += r["c"]
        g["output"] += r["o"]
        usd = cost_usd(r["model"], r["i"], r["c"], r["o"], cny, r["day"])
        if usd is not None:
            g["usd"] = (g["usd"] or 0.0) + usd
    return sorted(rows.values(), key=lambda g: -(g["input"] + g["output"]))


def _scales(group: dict[str, Any], size: dict[str, Any] | None) -> dict[str, Any]:
    """The common scale of one row: measured windows, else the published message range."""
    out = dict(group)
    out["windows"] = None
    out["windows_range"] = None
    if size is not None and group["usd"] is not None:
        out["windows"] = group["usd"] * prices()["credits_per_usd"] / size["credits"]
    span = plus_messages(group["model"]) if group["kind"] == "codex" else None
    answered = group["calls"] - group["failed"]
    if span is not None:
        out["windows_range"] = [answered / span[1], answered / span[0]]
    return out


def _total(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ranged = [r["windows_range"] for r in rows if r["windows_range"]]
    measured = [r["windows"] for r in rows if r["windows"] is not None]
    priced = [r["usd"] for r in rows if r["usd"] is not None]
    return {
        "calls": sum(r["calls"] for r in rows),
        "input": sum(r["input"] for r in rows),
        "cached": sum(r["cached"] for r in rows),
        "output": sum(r["output"] for r in rows),
        "usd": sum(priced) if priced else None,
        "unpriced": sum(r["calls"] for r in rows if r["usd"] is None),
        "windows": sum(measured) if measured else None,
        "windows_range": [sum(x[0] for x in ranged), sum(x[1] for x in ranged)] if ranged else None,
    }


def _days(conn: sqlite3.Connection, n: int = 14) -> list[dict[str, Any]]:
    """Tokens per local day, oldest first, days without use included."""
    today = datetime.now().astimezone().date()
    days = {(today - timedelta(days=i)).isoformat(): {"tokens": 0, "calls": 0} for i in range(n)}
    since = (datetime.now(UTC) - timedelta(days=n + 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for r in conn.execute("SELECT at, input_tokens + output_tokens AS t FROM llm_call WHERE at >= ?", (since,)):
        at = datetime.strptime(r["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone().date().isoformat()
        if at in days:
            days[at]["tokens"] += int(r["t"])
            days[at]["calls"] += 1
    return [{"date": d, **days[d]} for d in sorted(days)]


def report(conn: sqlite3.Connection, cfg: cfgmod.Config, error: str | None = None) -> dict[str, Any]:
    size = window_credits(conn)
    cny = cfg.usage.cny_per_usd
    week_ago = (datetime.now(UTC) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = [_scales(g, size) for g in _group(conn, _local_midnight_utc(), cny)]
    week = [_scales(g, size) for g in _group(conn, week_ago, cny)]
    row = latest(conn)
    windows = None
    if row is not None:

        def window(which: str) -> dict[str, Any] | None:
            pct = current_pct(row, which)
            if pct is None:
                return None
            return {"pct": pct, "minutes": row[f"{which}_mins"], "resets_at": row[f"{which}_resets"]}

        windows = {
            "plan": row["plan"],
            "read_at": row["at"],
            "primary": window("primary"),
            "secondary": window("secondary"),
        }
    used = sorted({p["source"] for g in week for p in [price_of(g["model"])] if p})
    return {
        "windows": windows,
        "windows_error": error,
        "size": size,
        "today": _total(today),
        "week": _total(week),
        "rows": week,
        "days": _days(conn),
        "limits": {
            "paused": cfg.usage.paused,
            "daily_tokens": cfg.usage.daily_tokens,
            "background_5h_pct": cfg.usage.background_5h_pct,
            "background_week_pct": cfg.usage.background_week_pct,
            "cny_per_usd": cny,
            "tokens_today": tokens_today(conn),
        },
        "blocked": {w: blocked(conn, cfg, w) for w in ("background", "start", "ask")},
        "prices": {"checked": prices()["checked"], "sources": used},
    }
