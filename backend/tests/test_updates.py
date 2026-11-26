"""New versions, the backup before a table change, and the packaged start (REQUIREMENTS §9.1)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import linja
from linja import cli, updates
from linja.core import db
from tests.conftest import H

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _forget() -> Any:
    updates.forget()
    yield
    updates.forget()


def test_the_shells_word_reaches_the_pages(client: TestClient, ctx: Any) -> None:
    first = client.get("/api/update", headers=H).json()
    assert first["state"] == "unsupported" and first["current"] == linja.__version__ and not first["can_install"]
    body = {"state": "available", "version": "9.1.0", "notes": "Fixed", "repo": "o/linja", "can_install": True}
    assert client.post("/api/system/update", json=body, headers=H).status_code == 200
    seen = client.get("/api/update", headers=H).json()
    assert (seen["state"], seen["version"], seen["running"]) == ("available", "9.1.0", 0)
    assert seen["page"] == "https://github.com/o/linja/releases/latest"
    for percent in (10, 20, 500):
        body = {"state": "downloading", "version": "9.1.0", "percent": percent}
        client.post("/api/system/update", json=body, headers=H)
    assert client.get("/api/update", headers=H).json()["percent"] == 0  # nonsense is not shown
    conn = ctx.connect()
    events = conn.execute("SELECT payload FROM event WHERE type = 'update_changed' ORDER BY id").fetchall()
    assert [json.loads(e["payload"])["state"] for e in events] == ["available", "downloading"]  # not every percent
    assert client.post("/api/system/update", json={"state": "hacked"}, headers=H).status_code == 422
    assert client.post("/api/system/update", json=body).status_code == 401


def test_running_work_is_counted(client: TestClient, ctx: Any) -> None:
    conn = ctx.connect()
    conn.execute(
        "INSERT INTO course (id, source, external_id, name, code, term, dir) VALUES (1,'c','1','n','c','','d')"
    )
    conn.execute(
        "INSERT INTO assignment (id, course_id, source, external_id, title, submission_types, state, dir, content_hash, "
        "discovered_at, updated_at) VALUES (1, 1, 'c', '1', 't', '[]', 'SOLVING', 'd', '', '', '')"
    )
    conn.execute("INSERT INTO run (assignment_id, status, started_at) VALUES (1, 'running', '')")
    assert client.get("/api/update", headers=H).json()["running"] == 1


def test_looking_can_be_switched_off(client: TestClient) -> None:
    assert client.get("/api/settings", headers=H).json()["updates"] == {"auto": True}
    r = client.patch("/api/settings", json={"updates.auto": False}, headers=H)
    assert r.json()["updates"] == {"auto": False}


def test_the_database_is_copied_before_its_tables_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "linja.db"
    conn = db.connect(path)
    db.record_event(conn, "kept")
    conn.close()
    assert list(tmp_path.glob("*.bak")) == []  # a new database has nothing to lose
    version = len(db.MIGRATIONS)
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS, "CREATE TABLE later (id INTEGER)"])
    db.connect(path).close()
    old = sqlite3.connect(tmp_path / f"linja.db.v{version}.bak")
    assert old.execute("PRAGMA user_version").fetchone()[0] == version
    assert old.execute("SELECT COUNT(*) FROM event WHERE type = 'kept'").fetchone()[0] == 1
    assert old.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'later'").fetchone()[0] == 0
    old.close()
    assert list(tmp_path.glob("*.tmp")) == []


def test_a_database_being_created_is_not_copied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "linja.db"
    with monkeypatch.context() as m:
        m.setattr(db, "MIGRATIONS", db.MIGRATIONS[:-1])  # another thread is at the last step
        db.connect(path).close()
    db.connect(path).close()
    assert list(tmp_path.glob("*.bak")) == []


def test_pages_opening_together_share_one_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows refuses to replace a copy another page's thread has just made; that copy is kept."""
    path = tmp_path / "linja.db"
    conn = db.connect(path)
    db.record_event(conn, "kept")
    conn.close()
    version = len(db.MIGRATIONS)
    dest = tmp_path / f"linja.db.v{version}.bak"
    real = Path.replace

    def other_thread_first(self: Path, target: Any) -> Path:
        if Path(target) == dest:
            real(self, self.with_suffix(".other"))  # the other thread's copy lands first
            Path(self.with_suffix(".other")).rename(dest)
            sqlite3.connect(self).close()  # and this thread still holds its own
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", other_thread_first)
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS, "CREATE TABLE later (id INTEGER)"])
    db.connect(path).close()
    assert dest.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_path_comes_from_the_login_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setenv("PATH", os.pathsep.join(["/usr/bin", "/bin"]))
    asked: list[list[str]] = []

    def shell(args: list[str], **_: Any) -> Any:
        asked.append(args)
        text = "Welcome back\nLINJA_PATH=" + os.pathsep.join(["/opt/bin", "/usr/bin"]) + "\n"
        return subprocess.CompletedProcess(args, 0, text, "")

    monkeypatch.setattr(subprocess, "run", shell)
    cli._login_shell_path()
    assert os.environ["PATH"].split(os.pathsep) == ["/opt/bin", "/usr/bin", "/bin"]
    assert asked[0][:2] == ["/bin/zsh", "-ilc"]

    def stuck(args: list[str], **_: Any) -> Any:
        raise subprocess.TimeoutExpired(args, 8)

    monkeypatch.setattr(subprocess, "run", stuck)
    cli._login_shell_path()
    assert os.environ["PATH"].split(os.pathsep)[0] == "/opt/bin"


def test_one_version_everywhere() -> None:
    """tools/version.py changes them together; an update compares them."""
    shell = REPO / "apps" / "desktop" / "src-tauri"
    found = {
        linja.__version__,
        tomllib.loads((REPO / "backend" / "pyproject.toml").read_text("utf-8"))["project"]["version"],
        json.loads((shell / "tauri.conf.json").read_text("utf-8"))["version"],
        tomllib.loads((shell / "Cargo.toml").read_text("utf-8"))["package"]["version"],
        json.loads((REPO / "apps" / "web" / "package.json").read_text("utf-8"))["version"],
    }
    assert len(found) == 1, found
    assert re.fullmatch(r"\d+\.\d+\.\d+", found.pop())
