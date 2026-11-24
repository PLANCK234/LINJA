"""HTTP API, executor and services, end to end over fake backends (no network, no AI)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.api.app import create_app
from linja.scheduler.executor import Executor
from tests.conftest import TOKEN, H


def test_health_is_open_everything_else_needs_the_token(client: TestClient) -> None:
    assert client.get("/api/health").json()["ok"] is True
    for path in ("/api/today", "/api/assignments", "/api/todos", "/api/settings"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get(path, headers=H).status_code == 200
    assert client.get("/api/events?limit=1").status_code == 401


def test_short_token_is_refused(ctx: services.Context) -> None:
    with pytest.raises(ValueError):
        create_app(ctx, "short")


def test_add_start_execute_and_read_back(client: TestClient, ctx: services.Context) -> None:
    r = client.post("/api/assignments", json={"title": "Essay", "text": "Write about sorting."}, headers=H)
    assert r.status_code == 201
    aid = r.json()["id"]
    detail = client.get(f"/api/assignments/{aid}", headers=H).json()
    assert detail["state"] == "AWAITING_GO" and detail["can_start"] is True
    assert [t["kind"] for t in detail["todos"]] == ["local_submit"]

    assert client.post(f"/api/assignments/{aid}/start", json={}, headers=H).status_code == 202
    assert client.post(f"/api/assignments/{aid}/start", json={}, headers=H).status_code == 409  # already queued
    assert client.get(f"/api/assignments/{aid}", headers=H).json()["state"] == "QUEUED"

    assert Executor(ctx).tick() == aid  # the worker picks the queued assignment up
    assert Executor(ctx).tick() is None  # and then the queue is empty

    detail = client.get(f"/api/assignments/{aid}", headers=H).json()
    assert detail["state"] == "READY"
    assert [v["version"] for v in detail["versions"]] == [1]
    assert "reviews" not in detail  # no Teacher any more (2026-11-23)
    assert detail["runs"][0]["status"] == "done"
    assert "description_html" not in detail

    listed = client.get("/api/assignments", headers=H).json()
    assert [a["id"] for a in listed] == [aid]


def test_fresh_flag_survives_the_queue(client: TestClient, ctx: services.Context) -> None:
    aid = client.post("/api/assignments", json={"title": "T", "text": "x"}, headers=H).json()["id"]
    client.post(f"/api/assignments/{aid}/start", json={"fresh": True}, headers=H)
    conn = ctx.connect()
    payload = conn.execute("SELECT payload FROM event WHERE type = 'run_queued'").fetchone()["payload"]
    assert json.loads(payload) == {"fresh": True}


def test_errors_map_to_http_statuses(client: TestClient) -> None:
    assert client.get("/api/assignments/999", headers=H).status_code == 404
    assert client.post("/api/assignments/999/start", json={}, headers=H).status_code == 404
    assert client.post("/api/todos/999/done", headers=H).status_code == 404
    assert client.post("/api/assignments", json={"title": ""}, headers=H).status_code == 422
    assert client.post("/api/assignments", json={"title": "T"}, headers=H).status_code == 422  # no text, no files
    bad_due = {"title": "T", "text": "x", "due_at": "someday"}
    assert client.post("/api/assignments", json=bad_due, headers=H).status_code == 422


def test_todo_done_twice_is_a_conflict(client: TestClient) -> None:
    client.post("/api/assignments", json={"title": "T", "text": "x"}, headers=H)
    [todo] = client.get("/api/todos", headers=H).json()
    assert client.post(f"/api/todos/{todo['id']}/done", headers=H).status_code == 200
    assert client.post(f"/api/todos/{todo['id']}/done", headers=H).status_code == 409
    assert client.get("/api/todos", headers=H).json() == []


def test_settings_whitelist_and_no_secrets(client: TestClient) -> None:
    s = client.get("/api/settings", headers=H).json()
    assert s["trigger"] == "ask" and s["packs"] == ["general"] and s["canvas"]["logged_in"] is False
    r = client.patch("/api/settings", json={"trigger": "manual", "backend.max_run_minutes": 30}, headers=H)
    assert r.status_code == 200 and r.json()["trigger"] == "manual"
    assert r.json()["backend"]["max_run_minutes"] == 30
    for bad in ({"trigger": "auto"}, {"backend.max_run_tokens": -1}, {"canvas.secret": "x"}, {"packs_dir": "/"}):
        assert client.patch("/api/settings", json=bad, headers=H).status_code == 422, bad
    r = client.patch("/api/settings", json={"canvas.base_url": "https://Canvas.Example.edu/x"}, headers=H)
    assert r.json()["canvas"]["base_url"] == "https://canvas.example.edu"
    assert "cookie=" not in json.dumps(r.json()) and "token" not in json.dumps(r.json()).replace("max_run_tokens", "")


def test_sync_requires_configuration_then_works(client: TestClient) -> None:
    assert client.post("/api/sources/canvas/sync", json={}, headers=H).status_code == 412
    client.patch("/api/settings", json={"canvas.base_url": "https://canvas.example.edu"}, headers=H)
    r = client.post("/api/sources/canvas/sync", json={}, headers=H)
    assert r.status_code == 200 and r.json()["new"] == 3


def test_today_answers_the_three_questions(client: TestClient) -> None:
    client.patch("/api/settings", json={"canvas.base_url": "https://canvas.example.edu"}, headers=H)
    client.post("/api/sources/canvas/sync", json={}, headers=H)
    today = client.get("/api/today", headers=H).json()
    assert set(today) == {"needs_you", "due_soon", "recently_finished"}
    assert [t["kind"] for t in today["needs_you"]] == ["external_platform"]  # blocking only


def test_event_stream_replays_and_resumes(client: TestClient) -> None:
    client.post("/api/assignments", json={"title": "T", "text": "x"}, headers=H)
    with client.stream("GET", f"/api/events?token={TOKEN}&limit=2") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    events = [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]
    ids = [int(line[3:]) for line in body.splitlines() if line.startswith("id:")]
    assert len(events) == 2 and events[0]["type"] == "assignment_added_locally"
    with client.stream("GET", f"/api/events?limit=1&after={ids[-1]}", headers=H) as r:
        nxt = [json.loads(line[5:]) for line in r.iter_lines() if line.startswith("data:")]
    assert nxt and nxt[0]["type"] != events[0]["type"]


def test_executor_survives_a_crashing_run(ctx: services.Context, client: TestClient) -> None:
    aid = client.post("/api/assignments", json={"title": "T", "text": "x"}, headers=H).json()["id"]
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)

    def boom(cfg: Any, scratch: Path) -> Any:
        raise RuntimeError("backend exploded")

    ctx.backend_factory = boom
    assert Executor(ctx).tick() is None
    conn = ctx.connect()
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'executor_error'").fetchone()[0] == 1


def test_serve_refuses_public_address_without_token(home: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    from linja import cli

    monkeypatch.delenv("LINJA_API_TOKEN", raising=False)
    assert cli.main(["serve", "--host", "0.0.0.0"]) == 2
    assert "LINJA_API_TOKEN" in capsys.readouterr().err


def test_candidate_submit_and_fallback_endpoints(client: TestClient, ctx: services.Context) -> None:
    aid = client.post("/api/assignments", json={"title": "T", "text": "x"}, headers=H).json()["id"]
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    version = client.get(f"/api/assignments/{aid}", headers=H).json()["versions"][0]
    assert client.post(f"/api/assignments/{aid}/candidate/{version['id']}", headers=H).status_code == 200
    assert client.post(f"/api/assignments/{aid}/candidate/9999", headers=H).status_code == 404
    # Clear the informational local TODO is not required (info does not block); no target -> unsupported.
    r = client.post(f"/api/assignments/{aid}/submit", headers=H).json()
    assert r["outcome"] == "UNSUPPORTED"  # nothing is ever written without a verified target
    assert any(t["kind"] == "submit_manually" for t in client.get("/api/todos", headers=H).json())

    r = client.put(f"/api/assignments/{aid}/fallback", json={"mode": "before_deadline", "minutes": 30}, headers=H)
    assert r.status_code == 200 and r.json()["mode"] == "before_deadline" and "can_resubmit_later" in r.json()
    bad = {"mode": "before_deadline", "minutes": 0}
    assert client.put(f"/api/assignments/{aid}/fallback", json=bad, headers=H).status_code == 422
    assert client.put(f"/api/teams/{aid}/fallback", json={"mode": "off"}, headers=H).status_code == 404
    assert client.get(f"/api/assignments/{aid}/fallback", headers=H).json()["minutes"] == 30


def test_documents_and_dashboard_static(ctx: services.Context, tmp_path: Path) -> None:
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>LINJA</title>", "utf-8")
    c = TestClient(create_app(ctx, TOKEN, run_workers=False, dashboard_dir=web))
    aid = c.post("/api/assignments", json={"title": "T", "text": "Prove it."}, headers=H).json()["id"]
    docs = c.get(f"/api/assignments/{aid}/documents", headers=H).json()
    assert "Prove it." in docs["task"] and docs["study"] == [] and docs["attachments"] == []
    assert c.get(f"/api/assignments/{aid}/documents").status_code == 401
    assert "LINJA" in c.get("/").text  # dashboard served from the same origin
    assert c.get("/api/health").json()["ok"] is True  # API still wins over the static mount


def test_event_stream_from_now_skips_history(client: TestClient, ctx: services.Context) -> None:
    client.post("/api/assignments", json={"title": "Old", "text": "x"}, headers=H)
    conn = ctx.connect()
    from linja.core.db import record_event

    record_event(conn, "marker_after_subscribe")  # recorded before streaming, so -1 skips it too

    def newest() -> int:
        return int(conn.execute("SELECT MAX(id) FROM event").fetchone()[0])

    before = newest()
    record_event(conn, "fresh_event")
    with client.stream("GET", f"/api/events?after={before}&limit=1", headers=H) as r:
        [data] = [json.loads(line[5:]) for line in r.iter_lines() if line.startswith("data:")]
    assert data["type"] == "fresh_event"
    assert client.get("/api/events?after=-2&limit=1", headers=H).status_code == 422


def test_web_follows_design_checklist() -> None:
    """DESIGN.md §10: colours only from tokens; copy without exclamation marks or emoji."""
    import re

    web = Path(__file__).resolve().parents[2] / "apps" / "web" / "src"
    if not web.is_dir():
        pytest.skip("web app not present")
    for f in list(web.rglob("*.css")) + list(web.rglob("*.tsx")):
        if f.name == "tokens.css":
            continue
        text = f.read_text("utf-8")
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", text), f"raw colour in {f.name}"
    copy = json.loads((web / "i18n" / "zh-CN.json").read_text("utf-8"))
    for key, text in copy.items():
        assert "!" not in text and "！" not in text, key
        assert not re.search(r"[\U0001F300-\U0001FAFF]", text), key


def test_canvas_login_validates_then_stores_in_keychain_only(
    client: TestClient, ctx: services.Context, fake_keyring: Any, home: Path
) -> None:
    from linja.sources.canvas_api import CanvasError, ErrorKind

    class Probe:
        def __init__(self, base_url: str, auth: str, secret: str) -> None:
            self.secret = secret

        def list_courses(self) -> list[dict[str, Any]]:
            if self.secret != "good-cookie-value":
                raise CanvasError(ErrorKind.AUTH, "HTTP 401")
            return [{"id": 1}, {"id": 2}]

    ctx.client_factory = Probe
    assert client.post("/api/sources/canvas/login", json={"secret": "x"}, headers=H).status_code == 412  # no URL
    client.patch("/api/settings", json={"canvas.base_url": "https://canvas.example.edu"}, headers=H)
    r = client.post("/api/sources/canvas/login", json={"secret": "wrong"}, headers=H)
    assert r.status_code == 422 and "wrong" not in r.text
    assert fake_keyring.store == {}
    r = client.post("/api/sources/canvas/login", json={"secret": "good-cookie-value"}, headers=H)
    assert r.json() == {"logged_in": True, "courses": 2}
    assert "good-cookie-value" in "".join(fake_keyring.store.values())
    # The secret must not leak into config, events or the settings response (rule 9).
    assert "good-cookie-value" not in (home / "config.json").read_text("utf-8")
    events = ctx.connect().execute("SELECT payload FROM event").fetchall()
    assert all("good-cookie-value" not in e["payload"] for e in events)
    assert "good-cookie-value" not in client.get("/api/settings", headers=H).text
    assert client.delete("/api/sources/canvas/login", headers=H).json() == {"logged_in": False}
    assert fake_keyring.store == {}


def test_sync_interval_setting(client: TestClient) -> None:
    assert (
        client.patch("/api/settings", json={"sync_interval_hours": 2.5}, headers=H).json()["sync_interval_hours"] == 2.5
    )
    assert client.patch("/api/settings", json={"sync_interval_hours": -1}, headers=H).status_code == 422


def test_backends_and_onboarding_flag(client: TestClient, ctx: services.Context) -> None:
    ctx.detect_backends = lambda: [{"name": "codex", "installed": True, "logged_in": True, "detail": "Logged in"}]
    assert client.get("/api/backends", headers=H).json()[0]["logged_in"] is True
    assert client.get("/api/settings", headers=H).json()["onboarded"] is False
    assert client.patch("/api/settings", json={"onboarded": "yes"}, headers=H).status_code == 422
    assert client.patch("/api/settings", json={"onboarded": True}, headers=H).json()["onboarded"] is True


def test_codex_login_status_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    from linja.backends import cli_codex

    monkeypatch.setattr(cli_codex.shutil, "which", lambda name: None)
    assert cli_codex.login_status()["installed"] is False
    monkeypatch.setattr(cli_codex.shutil, "which", lambda name: "/bin/codex")
    ok = subprocess.CompletedProcess([], 0, "Logged in using ChatGPT\n", "")
    monkeypatch.setattr(cli_codex.subprocess, "run", lambda *a, **k: ok)
    assert cli_codex.login_status() == {
        "name": "codex", "installed": True, "logged_in": True, "detail": "Logged in using ChatGPT",
    }  # fmt: skip
    no = subprocess.CompletedProcess([], 1, "", "Not logged in\n")
    monkeypatch.setattr(cli_codex.subprocess, "run", lambda *a, **k: no)
    assert cli_codex.login_status()["logged_in"] is False
