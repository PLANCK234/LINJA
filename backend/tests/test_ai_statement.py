"""The AI-use statement (REQUIREMENTS §4.5, owner 2026-11-28) and work that starts only with the student's
words (§4.12 重做和接着做先说目标)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from linja import services
from linja.roles.orchestrator import STATEMENT_NOTE
from linja.scheduler.executor import Executor
from tests.conftest import DONE_STATUS, FakeSolver, H
from tests.test_brief_agents import _local

SAMPLE = "I used [tool] to draft the code of Part 1; I checked and ran it myself."


def _todos(client: TestClient, aid: int) -> list[dict[str, str]]:
    return [x for x in client.get(f"/api/assignments/{aid}", headers=H).json()["todos"] if x["status"] == "open"]


def _statement(ctx: services.Context, files: dict[str, str]) -> None:
    backend = ctx.extra["backend"]
    backend.chat.analysis["ai_statement"] = {"required": True, "sample": SAMPLE}
    backend.solver = FakeSolver(DONE_STATUS, files)


def test_main_asks_for_the_statement_with_a_sample_and_the_work_goes_on_unpacked(
    client: TestClient, ctx: services.Context
) -> None:
    _statement(ctx, {"out/report.md": "Part 1 ... [AI-use statement: to be provided by the student]"})
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    said = [m["body"] for m in client.get(f"/api/assignments/{aid}/chat", headers=H).json() if m["speaker"] == "main"]
    ask = next(b for b in said if "AI" in b and SAMPLE.splitlines()[0] in b)
    assert "> " + SAMPLE in ask, "the sample is quoted for the student to edit"
    prompt = ctx.extra["backend"].solver.prompts[-1]
    assert STATEMENT_NOTE in prompt, "the Solver works on, writing no statement and packing nothing"
    kinds = [x["kind"] for x in _todos(client, aid)]
    assert kinds.count("ai_statement") == 1, "one blocking to-do, nothing packed"
    detail = client.get(f"/api/assignments/{aid}", headers=H).json()
    assert detail["versions"], "the Solver's work is there (not PARTIAL or BLOCKED for this)"


def test_a_package_made_before_the_statement_is_flagged_and_tool_caches_are_not(
    client: TestClient, ctx: services.Context
) -> None:
    _statement(
        ctx,
        {"out/project/12345_PartI.zip": "PK", "out/_venv/Lib/x.zip": "PK", "out/report.md": "Part 1"},
    )
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    statement = [x for x in _todos(client, aid) if x["kind"] == "ai_statement"]
    packed = [x for x in statement if "12345_PartI" in x["body"]]
    assert len(statement) == 2 and len(packed) == 1 and "project/12345_PartI.zip" in packed[0]["body"]
    assert "_venv" not in packed[0]["body"]


def test_no_statement_asked_for_when_the_course_wants_none(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    assert not [x for x in _todos(client, aid) if x["kind"] == "ai_statement"]
    assert STATEMENT_NOTE not in ctx.extra["backend"].solver.prompts[-1]


def test_redo_and_carry_on_start_only_with_the_students_words(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    backend = ctx.extra["backend"]
    runs = len(backend.solver.prompts)

    r = client.post(f"/api/assignments/{aid}/chat", json={"text": "  ", "then": "redo"}, headers=H)
    assert r.status_code == 422, "no words, nothing starts"
    assert (
        client.post(f"/api/assignments/{aid}/chat", json={"text": "x", "then": "again"}, headers=H).status_code == 422
    )

    r = client.post(
        f"/api/assignments/{aid}/chat",
        json={"text": "Redo it in Python, one page of plots.", "then": "redo"},
        headers=H,
    )
    assert r.status_code == 202
    Executor(ctx).tick()
    assert len(backend.solver.prompts) == runs + 1
    prompt = backend.solver.prompts[-1]
    assert "Redo it in Python, one page of plots." in prompt
    assert "Your previous report. ./out/ already contains that version" not in prompt, "from scratch"

    r = client.post(
        f"/api/assignments/{aid}/chat", json={"text": "Part 2 lacks the error analysis.", "then": "carry_on"}, headers=H
    )
    assert r.status_code == 202
    Executor(ctx).tick()
    prompt = backend.solver.prompts[-1]
    assert "Part 2 lacks the error analysis." in prompt
    assert "Your previous report. ./out/ already contains that version" in prompt, "on the latest version"

    before = len(backend.solver.prompts)
    client.post(f"/api/assignments/{aid}/chat", json={"text": "Just a question."}, headers=H)
    Executor(ctx).tick()
    assert len(backend.solver.prompts) == before, "a plain message starts nothing by itself"
