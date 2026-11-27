"""Models are a choice from what the account can really use, and the roles start from a cheap setup
that does the job (REQUIREMENTS §7 模型是选择题, owner 2026-11-27)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from linja import ai_models, services
from linja.backends import BackendError, ChatResult


@pytest.fixture
def codex_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "codex"
    home.mkdir()
    rows = [
        {"slug": "big", "visibility": "list", "priority": 1, "description": "Most capable model.",
         "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}]},
        {"slug": "small", "visibility": "list", "priority": 2, "description": "Fast and affordable model.",
         "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]},
        {"slug": "denied", "visibility": "list", "priority": 3, "description": "Not for this account."},
        {"slug": "hidden", "visibility": "hide", "priority": 0},
    ]  # fmt: skip
    (home / "models_cache.json").write_text(json.dumps({"models": rows}), encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(home))
    return home


def _fake_try(monkeypatch: pytest.MonkeyPatch, denied: set[str]) -> list[str]:
    tried: list[str] = []

    def attempt(ctx: Any, kind: str, model: str) -> tuple[bool, str, float]:
        tried.append(model)
        return (model not in denied, "model_not_found" if model in denied else "", 2.0 if model == "small" else 9.0)

    monkeypatch.setattr(ai_models, "_timed_try", attempt)
    return tried


def test_only_models_that_answer_are_offered(
    ctx: services.Context, codex_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tried = _fake_try(monkeypatch, {"denied"})
    entry = ai_models.survey(ctx, "codex")
    assert sorted(tried) == ["big", "denied", "small"], "hidden ones are not tried"
    assert {m["id"]: m["reason"] for m in entry["models"]} == {"big": "", "small": "", "denied": "refused"}
    assert ai_models.preferred_codex(ctx.data_dir, "denied") == "small", "a refused default: the fastest that works"
    assert ai_models.preferred_codex(ctx.data_dir, "big") == "big", "the student's own default when it works"
    assert [m["id"] for m in ai_models.usable(ctx)["codex"]] == ["big", "small"]
    assert ai_models.survey(ctx, "codex") == entry and len(tried) == 3, "kept: not tried again every time"


def test_the_rules_give_light_low_and_a_stronger_solver(
    ctx: services.Context, codex_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_try(monkeypatch, {"denied"})
    ai_models.survey(ctx, "codex")
    setup = ai_models.recommend(ctx, None, ["codex"])
    assert setup["main"] == {"kind": "codex", "model": "small", "effort": "low", "why": "rule"}
    assert setup["solver"]["model"] == "big" and setup["solver"]["effort"] == "medium"


def test_mains_proposal_is_checked_against_what_was_tried(
    ctx: services.Context, codex_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_try(monkeypatch, {"denied"})
    ai_models.survey(ctx, "codex")

    class Main:
        def complete(self, prompt: str, schema: Any = None) -> ChatResult:
            assert "small" in prompt and "denied" not in prompt, "only models that answered are offered"
            return ChatResult("", {"roles": [
                {"role": "coach", "kind": "codex", "model": "small", "effort": "low", "why": "cheap"},
                {"role": "main", "kind": "codex", "model": "denied", "effort": "low", "why": "not tried"},
                {"role": "solver", "kind": "codex", "model": "big", "effort": "ultra", "why": "too much"},
            ]})  # fmt: skip

    setup = ai_models.recommend(ctx, Main(), ["codex"])
    assert setup["coach"]["model"] == "small"
    assert setup["main"]["model"] == "small", "an untested model is not taken; the rules stand"
    assert setup["solver"] == {"kind": "codex", "model": "big", "effort": "", "why": "too much"}, "unknown effort"


def test_the_setup_leaves_the_students_own_choices(
    ctx: services.Context, codex_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_try(monkeypatch, set())
    services.update_settings(ctx, {"backend.roles.coach.kind": "codex", "backend.roles.coach.model": "big"})

    class Down:
        def complete(self, *a: Any, **k: Any) -> Any:
            raise BackendError("no")

    ctx.backend_factory = lambda cfg, scratch: Down()
    changed = ai_models.set_up(ctx, ["codex"])
    cfg = ctx.load_config()
    assert "coach" not in changed and cfg.backend.roles["coach"].model == "big"
    assert cfg.backend.roles["main"].model == "small" and cfg.backend.roles["main"].effort == "low"


def test_codex_gets_the_effort_for_this_call_only(tmp_path: Path) -> None:
    from linja.backends.cli_codex import CodexBackend

    b = CodexBackend(tmp_path, "small", effort="low")
    b._launcher = lambda: ["codex"]  # type: ignore[method-assign]
    cmd = b._base(tmp_path, "read-only", chat=True)
    assert 'model_reasoning_effort="low"' in cmd and cmd[cmd.index("-m") + 1] == "small"


def test_a_refusal_in_a_real_call_is_kept_for_next_time(ctx: services.Context, codex_home: Path) -> None:
    ai_models.note(ctx.data_dir, "codex", "gpt-x", False, "codex exited with 1: model_not_found")
    ai_models.note(ctx.data_dir, "codex", "small", True, "", 3.0)
    assert ai_models.refused_codex(ctx.data_dir) == {"gpt-x"}
    assert ai_models.preferred_codex(ctx.data_dir, "gpt-x") == "small"
    assert ai_models.reason("codex timed out after 60s") == "timeout"
    assert ai_models.reason("HTTP 401: invalid api key") == "auth"
