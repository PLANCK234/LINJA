"""OpenAI-compatible backend (DeepSeek, Doubao, ...) over a fake HTTP transport:
no network, no real keys (AGENTS.md testing rules)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from linja.backends import BackendError
from linja.backends.openai_compat import OpenAICompatBackend, Provider, ToolBox

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer"],
          "properties": {"answer": {"type": "string"}}}  # fmt: skip


class FakeAPI:
    """Replies in order; records every request body."""

    def __init__(self, replies: list[tuple[int, dict[str, Any]]]) -> None:
        self.replies = replies
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        assert url == "https://api.example.test/v1/chat/completions"
        self.requests.append(json.loads(body))
        self.headers.append(headers)
        status, data = self.replies.pop(0)
        return status, json.dumps(data).encode()


def answer(content: str | None = None, calls: list[dict[str, Any]] | None = None) -> tuple[int, dict[str, Any]]:
    msg: dict[str, Any] = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = calls
    return 200, {"choices": [{"message": msg, "finish_reason": "tool_calls" if calls else "stop"}],
                 "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                           "prompt_tokens_details": {"cached_tokens": 4}}}  # fmt: skip


def call(i: int, name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def backend(api: FakeAPI, key: str | None = "sk-test", json_mode: str = "json_object") -> OpenAICompatBackend:
    provider = Provider("deepseek", "https://api.example.test/v1", "m-1", 2048, json_mode)
    return OpenAICompatBackend(provider, lambda: key, transport=api)


def test_plain_chat_and_usage() -> None:
    api = FakeAPI([answer("Hello.")])
    r = backend(api).complete("Hi")
    assert r.text == "Hello." and r.usage.input_tokens == 10 and r.usage.cached_input_tokens == 4
    assert api.requests[0]["model"] == "m-1" and api.requests[0]["max_tokens"] == 2048
    assert api.headers[0]["Authorization"] == "Bearer sk-test"


def test_json_is_validated_and_retried_once() -> None:
    api = FakeAPI([answer("   "), answer('{"answer": "42"}')])  # DeepSeek may send blanks for invalid JSON
    r = backend(api).complete("Q", SCHEMA)
    assert r.data == {"answer": "42"} and r.usage.output_tokens == 10
    assert api.requests[0]["response_format"] == {"type": "json_object"}
    assert "json" in api.requests[0]["messages"][0]["content"].lower()  # DeepSeek requires the word
    assert "empty reply" in api.requests[1]["messages"][-1]["content"]

    bad = FakeAPI([answer('{"wrong": 1}'), answer('{"wrong": 2}')])
    with pytest.raises(BackendError, match="validation"):
        backend(bad).complete("Q", SCHEMA)


def test_errors_are_reported_plainly() -> None:
    with pytest.raises(BackendError, match="no API key"):
        backend(FakeAPI([]), key=None).complete("Hi")
    api = FakeAPI([(402, {"error": {"message": "Insufficient Balance"}})])
    with pytest.raises(BackendError, match="HTTP 402: Insufficient Balance"):
        backend(api).complete("Hi")


def test_solver_tool_loop_writes_runs_and_reports(tmp_path: Path) -> None:
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "task.md").write_text("Compute 6*7.", encoding="utf-8")
    (tmp_path / "out").mkdir()
    status = {"status": "DONE", "summary": "ok", "deliverables": [{"path": "out/answer.txt"}],
              "verification": [], "unfinished": [], "needs_user": []}  # fmt: skip
    api = FakeAPI([
        answer(None, [call(1, "read_file", {"path": "source/task.md"})]),
        answer(None, [call(2, "write_file", {"path": "out/calc.py", "content": "print(6*7)"}),
                      call(3, "run_command", {"command": f"{Path(sys.executable).name} out/calc.py"})]),
        answer(None, [call(4, "write_file", {"path": "out/answer.txt", "content": "42"}),
                      call(5, "write_file", {"path": "status.json", "content": json.dumps(status)})]),
        answer("Done: 42."),
    ])  # fmt: skip
    r = backend(api).run(tmp_path, "Solve it.", 60, tmp_path / "log")
    assert r.exit_code == 0 and not r.timed_out
    assert (tmp_path / "out" / "answer.txt").read_text("utf-8") == "42"
    assert json.loads((tmp_path / "status.json").read_text("utf-8"))["status"] == "DONE"
    tool_results = [m for m in api.requests[-1]["messages"] if m["role"] == "tool"]
    assert "Compute 6*7." in tool_results[0]["content"]
    assert "exit code 0" in tool_results[2]["content"] and "42" in tool_results[2]["content"]
    assert (tmp_path / "log" / "last_message.txt").read_text("utf-8") == "Done: 42."
    assert api.requests[0]["tools"][0]["function"]["name"] == "list_files"


def test_toolbox_limits(tmp_path: Path) -> None:
    (tmp_path / "source").mkdir()
    box = ToolBox(tmp_path)
    assert "read-only" in box.call("write_file", json.dumps({"path": "source/x.md", "content": "no"}))
    assert "outside" in box.call("read_file", json.dumps({"path": "../secret.txt"}))
    assert "not an allowed program" in box.call("run_command", json.dumps({"command": "curl https://x.test"}))
    assert "not an allowed program" in box.call("run_command", json.dumps({"command": "cmd /c del *"}))
    assert box.call("nope", "{}").startswith("error: unknown tool")
    assert "error" in box.call("write_file", "not json")


def test_api_keys_go_to_the_keychain_and_roles_can_use_them(client: Any, ctx: Any, fake_keyring: Any) -> None:
    from tests.conftest import H

    r = client.put("/api/backends/deepseek/key", json={"key": "sk-secret-123"}, headers=H)
    assert r.status_code == 200 and "sk-secret-123" not in r.text
    assert client.put("/api/backends/nope/key", json={"key": "x"}, headers=H).status_code == 404
    listed = {b["name"]: b for b in client.get("/api/backends", headers=H).json()}
    assert listed["deepseek"]["logged_in"] is True and listed["doubao"]["logged_in"] is False
    assert "sk-secret-123" not in json.dumps(client.get("/api/settings", headers=H).json())

    r = client.patch("/api/settings", json={"backend.roles.coach.kind": "deepseek",
                                            "backend.api.doubao.model": "doubao-seed-2-1-pro-260915"},
                     headers=H)  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["backend"]["roles"]["coach"]["effective_kind"] == "deepseek"
    assert r.json()["backend"]["roles"]["coach"]["effective_model"] == "deepseek-v4-pro"
    assert client.patch("/api/settings", json={"backend.api.openai_compat.base_url": "http://x"},
                        headers=H).status_code == 422  # fmt: skip

    from linja import services
    from linja.backends.openai_compat import OpenAICompatBackend

    real = services.Context(data_dir=ctx.data_dir)
    coach = real._raw_backend(ctx.load_config(), "coach")
    assert isinstance(coach, OpenAICompatBackend) and coach.model == "deepseek-v4-pro"


def test_prompt_mode_never_sends_response_format() -> None:
    """Claude's compatibility layer answers 400 to json_object (docs/spikes/openai-compat.local.md)."""
    api = FakeAPI([answer('{"answer": "ok"}')])
    r = backend(api, json_mode="prompt").complete("Q", SCHEMA)
    assert r.data == {"answer": "ok"} and "response_format" not in api.requests[0]


def test_every_preset_has_an_address_and_a_json_mode() -> None:
    from linja.settings import config as cfgmod

    providers = cfgmod.default_providers()
    assert set(providers) == set(cfgmod.API_KINDS)
    for kind, p in providers.items():
        assert p.json_mode in ("json_object", "prompt"), kind
        assert kind == "openai_compat" or p.base_url.startswith("https://") or kind == "local", kind
        assert cfgmod.address_allowed(p.base_url) or kind == "openai_compat", kind
    assert providers["claude"].json_mode == "prompt"
