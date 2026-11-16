"""The student's own versions and Teacher review on request (ARCHITECTURE §10)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from linja import services
from linja.scheduler.executor import Executor
from linja.scheduler.scheduler import Scheduler
from linja.workspace import mine
from tests.conftest import H


def _ready_with_ai_version(client: TestClient, ctx_: services.Context) -> tuple[int, Path, int]:
    aid = client.post("/api/assignments", json={"title": "Essay", "text": "Write it."}, headers=H).json()["id"]
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx_).tick()
    detail = client.get(f"/api/assignments/{aid}", headers=H).json()
    adir = Path(ctx_.connect().execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()["dir"])
    return aid, adir, detail["versions"][0]["id"]


def test_seed_only_into_an_empty_draft(client, ctx) -> None:
    aid, adir, ai_id = _ready_with_ai_version(client, ctx)
    draft = adir / "mine" / "draft"
    draft.mkdir(parents=True)
    (draft / "my-notes.md").write_text("mine, keep", "utf-8")
    r = client.post(f"/api/assignments/{aid}/mine/seed/{ai_id}", headers=H)
    assert r.status_code == 409
    assert (draft / "my-notes.md").read_text("utf-8") == "mine, keep"  # rule 10
    assert not (draft / "a.md").exists()

    (draft / "my-notes.md").unlink()
    r = client.post(f"/api/assignments/{aid}/mine/seed/{ai_id}", headers=H)
    assert r.status_code == 200 and r.json()["seeded_from"]["artifact_id"] == ai_id
    assert (draft / "a.md").read_text("utf-8") == "answer"
    assert (adir / ".linja" / "mine-origin.json").exists() and not (adir / "mine" / "mine-origin.json").exists()


def test_snapshots_are_new_versions_and_tagged(client, ctx) -> None:
    aid, adir, _ = _ready_with_ai_version(client, ctx)
    assert client.post(f"/api/assignments/{aid}/mine/snapshot", headers=H).status_code == 409  # empty
    draft = adir / "mine" / "draft"
    draft.mkdir(parents=True)
    (draft / "essay.md").write_text("my own essay", "utf-8")
    st = client.get(f"/api/assignments/{aid}/mine", headers=H).json()
    assert st["unsaved_changes"] is True and st["files"] == 1
    first = client.post(f"/api/assignments/{aid}/mine/snapshot", headers=H).json()
    assert first["version"] == 1
    assert client.get(f"/api/assignments/{aid}/mine", headers=H).json()["unsaved_changes"] is False
    assert client.post(f"/api/assignments/{aid}/mine/snapshot", headers=H).status_code == 409  # unchanged

    (draft / "essay.md").write_text("my own essay, revised", "utf-8")
    second = client.post(f"/api/assignments/{aid}/mine/snapshot", headers=H).json()
    assert second["version"] == 2
    assert (adir / "mine" / "v1" / "essay.md").read_text("utf-8") == "my own essay"  # never rewritten
    assert (draft / "essay.md").read_text("utf-8") == "my own essay, revised"  # draft untouched
    versions = client.get(f"/api/assignments/{aid}", headers=H).json()["versions"]
    assert [(v["origin"], v["version"]) for v in versions] == [("ai", 1), ("user", 1), ("user", 2)]


def test_seeded_drafts_snapshot_as_mixed(client, ctx) -> None:
    aid, adir, ai_id = _ready_with_ai_version(client, ctx)
    client.post(f"/api/assignments/{aid}/mine/seed/{ai_id}", headers=H)
    (adir / "mine" / "draft" / "a.md").write_text("answer, edited by me", "utf-8")
    client.post(f"/api/assignments/{aid}/mine/snapshot", headers=H)
    origins = [v["origin"] for v in client.get(f"/api/assignments/{aid}", headers=H).json()["versions"]]
    assert origins == ["ai", "mixed"]


def test_review_request_is_processed_by_the_executor(client, ctx) -> None:
    aid, adir, _ = _ready_with_ai_version(client, ctx)
    draft = adir / "mine" / "draft"
    draft.mkdir(parents=True)
    (draft / "essay.md").write_text("mine", "utf-8")
    snap = client.post(f"/api/assignments/{aid}/mine/snapshot", headers=H).json()
    r1 = client.post(f"/api/artifacts/{snap['artifact_id']}/review", headers=H).json()
    r2 = client.post(f"/api/artifacts/{snap['artifact_id']}/review", headers=H).json()
    assert r1 == r2  # one pending request per version
    assert client.post("/api/artifacts/9999/review", headers=H).status_code == 404

    assert Executor(ctx).tick() == -r1["request_id"]
    reviews = client.get(f"/api/assignments/{aid}", headers=H).json()["reviews"]
    mine_review = [r for r in reviews if r["origin"] == "user"]
    assert len(mine_review) == 1 and mine_review[0]["run_id"] is None and mine_review[0]["estimated_score"] == "8/10"
    assert Executor(ctx).tick() is None


def test_failed_review_is_recorded_not_lost(client, ctx) -> None:
    _aid, _adir, ai_id = _ready_with_ai_version(client, ctx)
    ctx.extra["backend"].chat.teacher_fail = True
    rid = client.post(f"/api/artifacts/{ai_id}/review", headers=H).json()["request_id"]
    Executor(ctx).tick()
    row = ctx.connect().execute("SELECT status, error FROM review_request WHERE id = ?", (rid,)).fetchone()
    assert row["status"] == "failed" and "teacher down" in row["error"]


def test_scheduler_notices_draft_edits_once(client, ctx) -> None:
    aid, adir, _ = _ready_with_ai_version(client, ctx)
    s = Scheduler(ctx, clock=lambda: datetime(2026, 12, 1, tzinfo=UTC))
    assert not any(k.startswith("mine:") for k in s.tick())
    draft = adir / "mine" / "draft"
    draft.mkdir(parents=True)
    (draft / "x.md").write_text("1", "utf-8")
    assert any(k.startswith(f"mine:{aid}:") for k in s.tick())
    assert not any(k.startswith("mine:") for k in s.tick())
    (draft / "x.md").write_text("2", "utf-8")
    assert any(k.startswith(f"mine:{aid}:") for k in s.tick())


def test_files_endpoint_lists_every_version(client, ctx) -> None:
    aid, _adir, _ = _ready_with_ai_version(client, ctx)
    files = client.get("/api/files", headers=H).json()
    assert [(f["origin"], f["assignment_id"]) for f in files] == [("ai", aid)]
    assert files[0]["manifest"][0]["path"] == "a.md"


def test_tree_hash_ignores_empty_trees(tmp_path: Path) -> None:
    assert mine.tree_hash(tmp_path / "missing") is None
    (tmp_path / "d").mkdir()
    assert mine.tree_hash(tmp_path / "d") is None
    (tmp_path / "d" / "f").write_text("x", "utf-8")
    assert isinstance(mine.tree_hash(tmp_path / "d"), str)
    assert json.dumps(mine.tree_hash(tmp_path / "d"))
