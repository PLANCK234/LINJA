"""Each provider's own way of searching the web, and the model check-up (REQUIREMENTS §7,
docs/spikes/openai-compat.local.md 2026-11-26). Fake transports only: no real AI service is called."""

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import aicheck, services
from linja.backends import ChatResult, SolverResult, Usage
from linja.backends.openai_compat import OpenAICompatBackend, Provider, SearchUnavailable, json_in
from linja.settings import config as cfgmod
from tests.conftest import H

LINKS = {"links": [{"url": "https://cs231n.github.io/", "title": "Notes", "kind": "page", "lecture": 0, "why": "x"}], "missing": [], "note": "ok"}  # fmt: skip


class Wire:
    """Records requests and answers like an OpenAI-compatible service (or Gemini's own API)."""

    def __init__(self, status: int = 200, content: str = '{"answer": 42}') -> None:
        self.calls: list[tuple[str, dict[str, str], dict[str, Any]]] = []
        self.status = status
        self.content = content

    def __call__(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        self.calls.append((url, headers, json.loads(body)))
        if self.status != 200:
            return self.status, b'{"error": {"message": "web search is not enabled for this account"}}'
        if ":generateContent" in url:
            reply = {"candidates": [{"content": {"parts": [{"text": self.content}]}}], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 7}}  # fmt: skip
        else:
            reply = {"choices": [{"message": {"content": self.content}}], "usage": {"prompt_tokens": 5, "completion_tokens": 7}}  # fmt: skip
        return 200, json.dumps(reply).encode()


def backend(kind: str, wire: Wire, search: bool) -> OpenAICompatBackend:
    p = cfgmod.default_providers()[kind]
    provider = Provider(kind, p.base_url, "m1", p.max_tokens, p.json_mode, p.token_param, p.search)
    return OpenAICompatBackend(provider, lambda: "key-for-tests", "m1", transport=wire, search=search)


SCHEMA = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "integer"}}}


def test_each_provider_searches_its_own_way_and_only_for_the_searcher() -> None:
    for kind, check in (
        ("doubao", lambda b: b["web_search_options"] == {} and "response_format" not in b),
        ("deepseek", lambda b: {t["type"] for t in b["tools"]} == {"deepseek_web_search", "deepseek_read_url"}),
    ):
        wire = Wire()
        assert backend(kind, wire, search=True).complete("find", SCHEMA).data == {"answer": 42}
        assert check(wire.calls[0][2]), kind
        plain = Wire()
        backend(kind, plain, search=False).complete("find", SCHEMA)
        body = plain.calls[0][2]
        assert "web_search_options" not in body and "tools" not in body, f"{kind} searches only as the Searcher"
    wire = Wire(content='Here it is:\n```json\n{"answer": 42}\n```')
    got = backend("gemini", wire, search=True).complete("find", SCHEMA)
    url, headers, body = wire.calls[0]
    assert url.endswith("/v1beta/models/m1:generateContent") and "/openai" not in url
    assert headers["x-goog-api-key"] == "key-for-tests" and body["tools"] == [{"google_search": {}}]
    assert got.data == {"answer": 42} and got.usage.output_tokens == 7
    wire = Wire()
    backend("gemini", wire, search=False).complete("x", SCHEMA)
    assert wire.calls[0][0].endswith("/openai/chat/completions")
    qwen = Wire()
    backend("qwen", qwen, search=True).complete("x", SCHEMA)
    assert "tools" not in qwen.calls[0][2], "a provider without search is asked plainly"


def test_a_refused_search_is_said_as_such() -> None:
    with pytest.raises(SearchUnavailable):
        backend("doubao", Wire(status=400), search=True).complete("find", SCHEMA)


def test_json_is_found_inside_a_code_block_or_after_a_line() -> None:
    assert json_in('```json\n{"a": 1}\n```') == {"a": 1}
    assert json_in('Sure. {"a": 2} Hope it helps.') == {"a": 2}
    with pytest.raises(json.JSONDecodeError):
        json_in("no json here")


# ------------------------------------------------------------------ the check-up


class Smart:
    """A model that does each of LINJA's tasks right."""

    name = "fake"
    model = "fake-1"

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        u = Usage(10, 0, 5, 0)
        if schema is None:
            return ChatResult("OK", None, u)
        props = schema.get("properties", {})
        if "word" in props:
            d: dict[str, Any] = {"answer": 42, "word": "linja"}
        elif "intent" in props:
            d = {"intent": "adjust", "topic": "", "details": "", "reason": "", "adjust": [{"key": "lesson.minutes", "value": "30", "why": "x"}]}  # fmt: skip
        elif "lessons" in props:
            d = {
                "stages": ["Threads", "Memory"],
                "lessons": [
                    {
                        "title": "Races",
                        "stage": 1,
                        "goals": ["spot a race", "fix one with a lock"],
                        "parts": [{"file": "f1", "from": 3, "to": 40}],
                    },
                    {
                        "title": "Memory",
                        "stage": 2,
                        "goals": ["explain a cache line", "spot false sharing"],
                        "parts": [{"file": "f1", "from": 41, "to": 80}],
                    },
                ],
                "skip": [{"file": "f1", "from": 1, "to": 2, "why": "front matter"}],
            }
        elif "links" in props:
            d = LINKS
        else:
            d = {"questions": [{"kind": "true_false", "stem": "A data race needs a write.", "options": [], "answer": "true", "accept": [], "explanation": "e", "difficulty": 1, "point": "Data race", "language": "", "variant": "", "starter": "", "solution": "", "tests": "", "example": ""}]}  # fmt: skip
        return ChatResult(json.dumps(d), d, u)

    def run(self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Any = None) -> SolverResult:
        (workdir / "hello.txt").write_text("LINJA works", encoding="utf-8")
        return SolverResult(0, False, 1.0)


def test_the_check_up_tries_every_task_and_says_what_failed(conn: sqlite3.Connection, tmp_path: Path) -> None:
    report = aicheck.run(conn, "fake", lambda search: Smart(), lambda: Smart(), tmp_path, True)
    assert [i.id for i in report.items] == list(aicheck.CHECKS)
    assert report.ok, [(i.id, i.detail) for i in report.items if not i.ok]
    assert next(i for i in report.items if i.id == "reply").tokens == 15
    assert next(i for i in report.items if i.id == "search").detail.startswith("searched")

    class Dumb(Smart):
        def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
            return ChatResult("I cannot", None, Usage())

    bad = aicheck.run(conn, "dumb", lambda s: Dumb(), None, tmp_path, False)
    assert not bad.ok and all(not i.ok for i in bad.items)
    assert "cannot write files" in next(i for i in bad.items if i.id == "solver").detail


def test_check_up_through_the_api(client: TestClient, ctx: services.Context) -> None:
    ctx.backend_factory = lambda cfg, scratch: Smart()  # type: ignore[assignment]
    started = client.post("/api/backends/deepseek/check", headers=H, json={"only": ["reply", "json"]}).json()
    assert started["report"]["ok"] and [i["id"] for i in started["report"]["items"]] == ["reply", "json"]
    assert client.get("/api/backends/deepseek/check", headers=H).json()["running"] is False
    assert client.post("/api/backends/nope/check", headers=H, json={}).status_code == 404


def test_the_searcher_asks_again_without_search_when_refused(conn: sqlite3.Connection, ctx: services.Context) -> None:
    from linja.selfcourse import create
    from linja.selfcourse import service as self_service

    cfg = ctx.load_config()
    cfg.backend.roles["searcher"] = cfgmod.RoleBackend(kind="doubao")
    ctx.save_config(cfg)
    asked: list[bool] = []

    class Refusing(Smart):
        def __init__(self, search: bool) -> None:
            self.search = search

        def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
            asked.append(self.search)
            if self.search:
                raise SearchUnavailable("not enabled")
            return super().complete(prompt, schema)

    ctx._raw_backend = lambda cfg, role, search=True, timeout_s=None: Refusing(search and role == "searcher")  # type: ignore[method-assign]
    c = ctx.connect()
    cid = create(c, cfg.workspace_path, "CV")
    self_service._collect(ctx, c, cid, "CS231n", "")
    assert asked[:2] == [True, False], "searched, refused, then asked without searching"
    notes = [json.loads(r[0]) for r in c.execute("SELECT payload FROM event WHERE type = 'searcher_note'")]
    assert any("豆包搜索" in n["note"] for n in notes)
    c.close()
