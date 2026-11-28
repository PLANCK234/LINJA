"""A tool's caches never become part of an AI version (owner, 2026-11-28: "记得把缓存显示这个清理掉";
one version held 59009 files of a venv, a uv cache and installed packages)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from linja import services
from linja.roles.orchestrator import drop_tool_dirs, ignore_tools
from linja.scheduler.executor import Executor
from linja.workspace import paths
from tests.conftest import DONE_STATUS, FakeSolver, H
from tests.test_brief_agents import _local

CACHES = {
    "_venv/pyvenv.cfg": "home = x",
    "_venv/Lib/site-packages/torch/__init__.py": "",
    "_uv_cache/CACHEDIR.TAG": "Signature: 8a477f597d28d172789f06886806bc55",
    "_uv_cache/archive-v0/a/b.py": "",
    "_deps/numpy/__init__.py": "",
    "_deps/numpy-2.0.dist-info/METADATA": "",
    "_python/cpython-3.11-windows-x86_64-none/python.exe": "",
    "myenv/pyvenv.cfg": "home = y",  # any name: it says what it is
}
WORK = {"report.md": "# Report", "project/main.py": "print(1)", "project/cache_sim/notes.md": "a real folder"}


def _put(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_caches_are_known_by_name_or_by_what_they_hold(tmp_path: Path) -> None:
    _put(tmp_path, CACHES | WORK)
    names = [p.name for p in tmp_path.iterdir()]
    assert ignore_tools(str(tmp_path), names) == {"_venv", "_uv_cache", "_deps", "_python", "myenv"}
    assert ignore_tools(str(tmp_path / "project"), ["main.py", "cache_sim"]) == set()


def test_a_run_archives_the_work_without_the_tools_caches(client: TestClient, ctx: services.Context) -> None:
    ctx.extra["backend"].solver = FakeSolver(DONE_STATUS, {f"out/{k}": v for k, v in (CACHES | WORK).items()})
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    v = client.get(f"/api/assignments/{aid}", headers=H).json()["versions"][-1]
    assert _files(Path(v["path"])) == set(WORK)


def test_versions_archived_with_caches_are_cleaned_once_and_the_students_are_not(
    client: TestClient, ctx: services.Context
) -> None:
    aid = _local(client)
    conn = ctx.connect()
    adir = Path(conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()["dir"])
    for origin, n in (("ai", 1), ("user", 1)):
        vdir = adir / origin / f"v{n}"
        _put(vdir, CACHES | WORK)
        paths.make_read_only(vdir)  # as archived
        conn.execute(
            "INSERT INTO artifact (assignment_id, origin, version, path, manifest_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, 't')",
            (aid, origin, n, str(vdir), json.dumps([{"path": p} for p in CACHES | WORK])),
        )
    conn.close()
    assert services.clean_versions(ctx) == 1
    assert _files(adir / "ai" / "v1") == set(WORK)
    assert _files(adir / "user" / "v1") == set(CACHES | WORK), "the student's version is never changed"
    files = {f["origin"]: len(f["manifest"]) for f in client.get("/api/files", headers=H).json()}
    assert files["ai"] == len(WORK), "the Files page counts the work only"
    assert services.clean_versions(ctx) == 0, "nothing left to clean"
    assert drop_tool_dirs(adir / "ai" / "v1") == 0
