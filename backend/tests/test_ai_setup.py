"""Connecting an AI takes only what the student must do (REQUIREMENTS §7, 2026-11-26): a key and
nothing else for a service, a click and a browser sign-in for Codex."""

from __future__ import annotations

import io
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.settings import config as cfgmod
from tests.conftest import H


def test_every_preset_service_has_a_key_page_and_most_a_model() -> None:
    for kind in cfgmod.API_KINDS:
        if kind == "openai_compat":
            continue  # any address: nothing to recommend
        assert cfgmod.KEY_PAGES[kind].startswith("https://"), kind
    assert cfgmod.recommended_model("deepseek") == "deepseek-v4-pro"
    assert cfgmod.recommended_model("openai_compat") == ""


def test_with_no_model_chosen_the_recommended_one_is_used(ctx: services.Context) -> None:
    cfg = ctx.load_config()
    cfg.backend.api["deepseek"].model = ""
    backend = services.api_backend(cfg, "deepseek", None)
    assert backend.model == cfgmod.recommended_model("deepseek")
    cfg.backend.api["deepseek"].model = "deepseek-flash"
    assert services.api_backend(cfg, "deepseek", None).model == "deepseek-flash"  # the student's choice wins


def test_the_page_learns_where_keys_come_from(client: TestClient) -> None:
    rows = {b["name"]: b for b in client.get("/api/backends", headers=H).json()}
    assert rows["claude"]["key_page"] == cfgmod.KEY_PAGES["claude"]
    assert rows["deepseek"]["recommended"] == "deepseek-v4-pro"


class _Login:
    """Stands in for `codex login`: prints what the real one printed on 2026-11-26."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.args = args
        self.stdout = io.BytesIO(
            b"Starting local login server on http://localhost:1455.\n"
            b"If your browser did not open, navigate to this URL to authenticate:\n\n"
            b"https://auth.openai.com/oauth/authorize?response_type=code&state=x\n"
        )
        self.done: int | None = None

    def poll(self) -> int | None:
        return self.done


def test_codex_sign_in_starts_without_a_terminal(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    import subprocess

    started: list[_Login] = []

    def popen(*args: Any, **kwargs: Any) -> _Login:
        started.append(_Login(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(shutil, "which", lambda name: "C:/codex.exe" if name == "codex" else None)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setitem(services._CODEX_LOGIN, "proc", None)
    r = client.post("/api/backends/codex/login", headers=H).json()
    assert r == {"started": True, "url": "https://auth.openai.com/oauth/authorize?response_type=code&state=x"}
    assert started[0].args[0] == ["C:/codex.exe", "login"]
    # A second click while the browser is still open does not start another login.
    client.post("/api/backends/codex/login", headers=H)
    assert len(started) == 1


def test_codex_sign_in_without_codex_says_so(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setitem(services._CODEX_LOGIN, "proc", None)
    assert client.post("/api/backends/codex/login", headers=H).status_code == 404
