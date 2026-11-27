"""Who uses which AI is chosen for the student as soon as an AI works (REQUIREMENTS §7 接好 AI 后
五个角色立即分好工), and an installed Codex is found off PATH (找到用户已经装好的 Codex)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from linja import ai_roles, services, usage
from linja.backends import cli_codex
from linja.settings import config as cfgmod


@pytest.fixture(autouse=True)
def _fresh() -> Any:
    ai_roles._FAILED.clear()
    yield
    ai_roles._FAILED.clear()


def _found(*ready: str) -> list[dict[str, Any]]:
    return [{"name": k, "installed": True, "logged_in": k in ready} for k in ("codex", *cfgmod.API_KINDS)]


def test_without_codex_every_role_gets_the_ai_the_student_has(ctx: services.Context) -> None:
    changed = ai_roles.ensure(ctx, _found("deepseek"))
    assert set(changed) == set(cfgmod.ROLES) and set(changed.values()) == {"deepseek"}
    cfg = ctx.load_config()
    assert cfg.backend.kind == "deepseek", "nothing falls back to a Codex the student does not have"
    assert all(cfg.backend.for_role(r)[0] == "deepseek" for r in cfgmod.ROLES)
    assert cfg.backend.for_role("main")[1] == "deepseek-v4-pro", "the strongest model by default"
    assert ai_roles.ensure(ctx, _found("deepseek")) == {}, "nothing to change the second time"


def test_the_strongest_wins_and_the_searcher_gets_one_that_searches(ctx: services.Context) -> None:
    ai_roles.ensure(ctx, _found("claude", "deepseek"))
    cfg = ctx.load_config()
    assert cfg.backend.for_role("main")[0] == "claude"
    assert cfg.backend.for_role("searcher")[0] == "deepseek", "Claude's API has no web search preset here"
    # Codex arrives later: LINJA's own choices move up to it.
    ai_roles.ensure(ctx, _found("codex", "claude", "deepseek"))
    assert ctx.load_config().backend.for_role("main")[0] == "codex"


def test_the_students_own_choice_stays_while_it_works(ctx: services.Context) -> None:
    services.update_settings(ctx, {"backend.roles.coach.kind": "kimi"})
    assert ctx.load_config().backend.roles["coach"].auto is False
    ai_roles.ensure(ctx, _found("codex", "kimi"))
    cfg = ctx.load_config()
    assert cfg.backend.for_role("coach")[0] == "kimi" and cfg.backend.for_role("main")[0] == "codex"
    # Kimi's key stops working: the coach moves on rather than failing every call.
    ai_roles.tested("kimi", False)
    ai_roles.ensure(ctx, _found("codex", "kimi"))
    assert ctx.load_config().backend.for_role("coach")[0] == "codex"


def test_nothing_ready_changes_nothing(ctx: services.Context) -> None:
    assert ai_roles.ensure(ctx, _found()) == {}
    assert ctx.load_config().backend.roles == {}


def test_a_key_that_passes_its_test_is_given_to_the_roles(ctx: services.Context, fake_keyring: Any) -> None:
    services.set_api_key("deepseek", "sk-test")
    ctx.detect_backends = lambda: [{"name": "codex", "installed": False, "logged_in": False}]
    out = services.test_api_backend(ctx, "deepseek")
    assert out["ok"] and set(out["assigned"]) == set(cfgmod.ROLES)


def test_openai_without_a_model_gets_its_newest_general_one() -> None:
    ids = ["gpt-4o-mini", "gpt-6", "gpt-6-mini", "gpt-6-2026-01-01", "gpt-6-pro", "gpt-5.5", "o4", "text-embedding-3"]
    assert ai_roles.pick_model("openai", ids) == "gpt-6"
    assert ai_roles.pick_model("local", ["nomic-embed-text", "qwen3:8b"]) == "qwen3:8b"


def test_codex_is_found_where_installers_and_editors_put_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cli_codex.shutil, "which", lambda name: None)
    assert cli_codex.find_codex() is None
    name = "codex.exe" if cli_codex.os.name == "nt" else "codex"
    ext = Path.home() / ".vscode" / "extensions" / "openai.chatgpt-26.1-win32-x64" / "bin" / "windows-x86_64" / name
    ext.parent.mkdir(parents=True)
    ext.write_bytes(b"")
    assert cli_codex.find_codex() == str(ext)


def test_a_model_only_the_desktop_app_has_is_not_used(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text('model = "desktop-only"\n', encoding="utf-8")
    assert usage.codex_default_model(tmp_path) == "desktop-only", "no list known: the config stands"
    rows = [
        {"slug": "hidden", "visibility": "hide", "priority": 1},
        {"slug": "cli-best", "visibility": "list", "priority": 2},
        {"slug": "cli-next", "visibility": "list", "priority": 3},
    ]
    (tmp_path / "models_cache.json").write_text(json.dumps({"models": rows}), encoding="utf-8")
    assert usage.codex_default_model(tmp_path) == "cli-best"


def test_a_refused_model_is_swapped_for_the_next_one(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from linja.backends import BackendError, ChatResult

    backend = cli_codex.CodexBackend(tmp_path, "refused")
    monkeypatch.setattr(usage, "codex_models", lambda home: ["refused", "works"])
    seen: list[str | None] = []

    def once(prompt: str, schema: Any, images: Any) -> ChatResult:
        seen.append(backend.model)
        if backend.model == "refused":
            raise BackendError("codex exited with 1: model_not_found")
        return ChatResult("ok", None)

    monkeypatch.setattr(backend, "_complete_once", once)
    assert backend.complete("hi").text == "ok" and seen == ["refused", "works"]
    assert cli_codex.CodexBackend(tmp_path, "refused").model == "works", "remembered for the next calls"
    cli_codex._SWAPPED.clear()
