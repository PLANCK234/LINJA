"""Connecting an AI takes only what the student must do (REQUIREMENTS §7, 2026-11-26): a key and
nothing else for a service, a click and a browser sign-in for Codex."""

from __future__ import annotations

import io
from typing import Any, Self

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.settings import config as cfgmod
from tests.conftest import H


def test_every_preset_service_has_a_key_page_and_most_a_model() -> None:
    for kind in cfgmod.API_KINDS:
        if kind in cfgmod.KEY_OPTIONAL:
            continue  # a model of one's own: no key page, nothing to recommend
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


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://api.example.com/v1", True),
        ("http://localhost:11434/v1", True),
        ("http://127.0.0.1:1234/v1", True),
        ("http://192.168.1.20:8000/v1", True),
        ("http://10.0.0.5/v1", True),
        ("http://deepseek.local:8000/v1", True),
        ("http://api.example.com/v1", False),
        ("http://8.8.8.8/v1", False),
        ("ftp://localhost/v1", False),
        ("localhost:11434", False),
    ],
)
def test_plain_http_only_at_home(url: str, allowed: bool) -> None:
    assert cfgmod.address_allowed(url) is allowed


def test_a_model_of_ones_own_needs_no_key(client: TestClient, ctx: services.Context) -> None:
    from linja.backends.openai_compat import OpenAICompatBackend

    rows = {b["name"]: b for b in client.get("/api/backends", headers=H).json()}
    assert rows["local"]["key_optional"] and not rows["local"]["logged_in"]  # no model chosen yet
    r = client.patch("/api/settings", json={"backend.api.local.model": "qwen3:8b"}, headers=H)
    assert r.status_code == 200
    rows = {b["name"]: b for b in client.get("/api/backends", headers=H).json()}
    assert rows["local"]["logged_in"]  # ready without a key
    sent: list[dict[str, str]] = []

    def transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        sent.append(headers)
        return 200, b'{"choices": [{"message": {"content": "OK"}}], "usage": {}}'

    backend = services.api_backend(ctx.load_config(), "local")
    assert isinstance(backend, OpenAICompatBackend)
    backend._key = lambda: None
    backend._transport = transport
    assert backend.complete("hi").text == "OK"
    assert "Authorization" not in sent[0]
    # A private server on the local network may use plain http; a public one may not.
    assert (
        client.patch(
            "/api/settings", json={"backend.api.local.base_url": "http://192.168.1.20:8000/v1"}, headers=H
        ).status_code
        == 200
    )
    assert (
        client.patch(
            "/api/settings", json={"backend.api.local.base_url": "http://example.com/v1"}, headers=H
        ).status_code
        == 422
    )


def test_models_already_on_this_computer_are_listed(ctx: services.Context, monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    import urllib.request

    answers = {
        "http://localhost:11434/api/tags": {"models": [{"name": "qwen3:8b"}, {"name": "deepseek-r1:14b"}]},
        "http://localhost:1234/api/tags": None,
        "http://localhost:1234/v1/models": {"data": [{"id": "lmstudio-community/gemma"}]},
    }

    class Resp(io.BytesIO):
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *a: object) -> None:
            pass

    def urlopen(url: str, timeout: float = 0) -> Resp:
        body = answers.get(url)
        if body is None:
            raise OSError("connection refused")
        return Resp(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    found = services.local_models(ctx)["servers"]
    assert found == [
        {"name": "Ollama", "url": "http://localhost:11434/v1", "models": ["qwen3:8b", "deepseek-r1:14b"]},
        {"name": "LM Studio", "url": "http://localhost:1234/v1", "models": ["lmstudio-community/gemma"]},
    ]
