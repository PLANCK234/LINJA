"""Assignment brief, open-in-folder, workbench state, sync lock and read-only
originals (REQUIREMENTS §4.9.1, §7; ARCHITECTURE §10, §14)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import agents, brief, services
from linja.api.app import create_app
from linja.backends import ChatResult, Usage
from linja.roles import coach
from linja.scheduler.executor import Executor
from linja.workspace import paths
from tests.conftest import TOKEN, H

TEXT = (
    "Complete Tasks 1-3 individually. Total: 100 marks.\n\n"
    "Submit HHL_STUDENTID.zip here by 11:59 PM on Sunday, November 29.\n\n"
    "Generative AI is permitted. Please complete the AI-use statement in your answer template."
)


def _marked(text: str, spans: list[tuple[int, int]]) -> list[str]:
    return [text[s:e] for s, e in spans]


def test_rule_highlights_find_the_important_bits() -> None:
    marked = _marked(TEXT, brief.rule_spans(TEXT, "en"))
    assert "individually" in marked
    assert "100 marks" in marked
    assert "HHL_STUDENTID.zip" in marked
    assert any("11:59 PM" in m for m in marked)
    assert any(m.startswith("Generative AI is permitted") for m in marked)
    assert not any(m.startswith(" ") for m in marked)


def test_phrases_are_used_only_when_verbatim() -> None:
    assert brief.phrase_spans("abc abc", ["abc", "nowhere", ""]) == [(0, 3), (4, 7)]
    assert brief.merge([(5, 9), (0, 3), (2, 6), (12, 12)]) == [(0, 9)]


class FakeTranslator:
    name, model = "fake-coach", None

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        assert schema is coach.TRANSLATE_SCHEMA
        self.calls += 1
        data = {
            "text_zh": "独立完成任务 1-3，满分 100 分。",
            "key_en": ["Tasks 1-3", "not in text"],
            "key_zh": ["满分 100 分"],
        }
        return ChatResult(json.dumps(data), data, Usage())


def _local(client: TestClient, text: str = TEXT) -> int:
    r = client.post("/api/assignments", json={"title": "HHL", "text": text}, headers=H)
    return int(r.json()["id"])


def test_brief_then_translation_is_cached(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    b = client.get(f"/api/assignments/{aid}/brief", headers=H).json()
    assert b["zh"] is None and "individually" in _marked(b["en"]["text"], b["en"]["highlights"])

    fake = FakeTranslator()
    ctx.backend_factory = lambda cfg, scratch: fake
    b = client.post(f"/api/assignments/{aid}/translate", headers=H).json()
    assert b["zh"]["text"].startswith("独立完成")
    zh_marked = _marked(b["zh"]["text"], b["zh"]["highlights"])
    assert "满分 100 分" in zh_marked or "100 分" in "".join(zh_marked)
    assert "Tasks 1-3" in _marked(b["en"]["text"], b["en"]["highlights"])  # Coach phrase, verbatim
    client.post(f"/api/assignments/{aid}/translate", headers=H)
    assert fake.calls == 1  # saved, not translated again
    assert client.get("/api/assignments/999/brief", headers=H).status_code == 404


def test_open_folder_only_inside_the_workspace_and_only_locally(ctx: services.Context) -> None:
    opened: list[Path] = []
    ctx.reveal = opened.append
    remote = TestClient(create_app(ctx, TOKEN, run_workers=False))
    aid = _local(remote)
    # TestClient's host is "testclient": not local, so refused.
    assert (
        remote.post("/api/open", json={"kind": "assignment", "id": aid, "area": "attachments"}, headers=H).status_code
        == 403
    )

    ctx.local_clients = frozenset({"testclient"})
    local = TestClient(create_app(ctx, TOKEN, run_workers=False))
    r = local.post("/api/open", json={"kind": "assignment", "id": aid, "area": "attachments"}, headers=H)
    assert r.status_code == 200 and opened[-1].parts[-2:] == ("source", "attachments")
    assert (
        local.post("/api/open", json={"kind": "assignment", "id": aid, "area": "../.."}, headers=H).status_code == 422
    )
    assert local.post("/api/open", json={"kind": "course", "id": 999, "area": "slides"}, headers=H).status_code == 404
    assert local.post("/api/open", json={"kind": "disk", "id": 1}, headers=H).status_code == 422


def test_workbench_follows_the_run(client: TestClient, ctx: services.Context) -> None:
    state = client.get("/api/agents", headers=H).json()
    assert [a["role"] for a in state["agents"]] == ["main", "solver", "teacher", "coach"]
    assert {a["state"] for a in state["agents"]} == {"sleeping"}
    assert not any(e["active"] for e in state["edges"])

    aid = _local(client)
    conn = ctx.connect()
    conn.execute(
        "INSERT INTO run (assignment_id, status, step, rounds, started_at) VALUES (?, 'running', 'SOLVING', 1, 'x')",
        (aid,),
    )
    s = agents.state(conn)
    by = {a["role"]: a for a in s["agents"]}
    assert by["solver"]["state"] == "working" and by["solver"]["assignment_id"] == aid
    assert [e for e in s["edges"] if e["active"]] == [{"from": "main", "to": "solver", "active": True, "back": False}]
    conn.execute("UPDATE run SET rounds = 2")
    edge = next(e for e in agents.state(conn)["edges"] if e["active"])
    assert (edge["from"], edge["to"], edge["back"]) == ("solver", "teacher", True)  # sent back to revise
    conn.execute("UPDATE run SET status = 'done'")


def test_agents_wake_after_work_then_doze_off(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    by = {a["role"]: a["state"] for a in agents.state(ctx.connect())["agents"]}
    assert by["teacher"] == "idle" and by["main"] == "idle"
    from datetime import UTC, datetime, timedelta

    later = datetime.now(UTC) + timedelta(hours=1)
    assert {a["state"] for a in agents.state(ctx.connect(), now=later)["agents"]} == {"sleeping"}


def test_only_one_sync_at_a_time(ctx: services.Context) -> None:
    conn = ctx.connect()
    (ctx.data_dir / "sync.lock").write_text("123")
    with pytest.raises(services.SyncBusy):
        services.sync(ctx, conn)
    old = (ctx.data_dir / "sync.lock").stat().st_mtime - 3 * 3600
    os.utime(ctx.data_dir / "sync.lock", (old, old))  # a crashed process left it behind
    with pytest.raises(services.NotConfigured):  # past the lock; fails later for lack of Canvas
        services.sync(ctx, conn)
    assert not (ctx.data_dir / "sync.lock").exists()


def test_read_only_originals_and_writable_copies(tmp_path: Path) -> None:
    src = tmp_path / "ws" / "a" / "source"
    src.mkdir(parents=True)
    (src / "brief.pdf").write_bytes(b"x")
    paths.make_read_only(src)
    assert not os.access(src / "brief.pdf", os.W_OK)
    scratch = tmp_path / "ws" / "scratch" / "solver"
    import shutil

    shutil.copytree(src, scratch / "source")
    paths.safe_rmtree_within(scratch, tmp_path / "ws" / "scratch")  # read-only copies still deletable
    assert not scratch.exists()
    paths.make_writable(src)
    assert (src / "brief.pdf").stat().st_mode & stat.S_IWRITE


def test_a_run_leaves_the_ai_version_read_only(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    vdir = Path(ctx.connect().execute("SELECT path FROM artifact WHERE origin = 'ai'").fetchone()[0])
    files = [p for p in vdir.rglob("*") if p.is_file()]
    assert files and not any(os.access(p, os.W_OK) for p in files)
    # Seeding "my version" from it gives an editable copy.
    art = ctx.connect().execute("SELECT id FROM artifact WHERE origin = 'ai'").fetchone()[0]
    client.post(f"/api/assignments/{aid}/mine/seed/{art}", headers=H)
    draft = vdir.parent.parent / "mine" / "draft"
    assert all(os.access(p, os.W_OK) for p in draft.rglob("*") if p.is_file())
