"""Assignment brief, open-in-folder, workbench state, sync lock and read-only
originals (REQUIREMENTS §4.9.1, §7; ARCHITECTURE §10, §14)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient

from linja import agents, brief, services
from linja.api.app import create_app
from linja.backends import BackendError, ChatResult, Usage
from linja.roles import translator
from linja.scheduler.executor import Executor
from linja.workspace import paths
from tests.conftest import TOKEN, H

TEXT = (
    "Complete Tasks 1-3 individually. Total: 100 marks.\n\n"
    "Submit HHL_STUDENTID.zip here by 11:59 PM on Sunday, November 29.\n\n"
    "Generative AI is permitted. Please complete the AI-use statement in your answer template."
)


def _marked(text: str, spans: list[tuple[int, int]]) -> list[str]:
    return [text[s:e] for s, e in spans]


def test_rule_highlights_find_the_important_bits() -> None:
    marked = _marked(TEXT, brief.rule_spans(TEXT, "en"))
    assert "individually" in marked
    assert "100 marks" in marked
    assert "HHL_STUDENTID.zip" in marked
    assert any("11:59 PM" in m for m in marked)
    assert any(m.startswith("Generative AI is permitted") for m in marked)
    assert not any(m.startswith(" ") for m in marked)


def test_phrases_are_used_only_when_verbatim() -> None:
    assert brief.phrase_spans("abc abc", ["abc", "nowhere", ""]) == [(0, 3), (4, 7)]
    assert brief.merge([(5, 9), (0, 3), (2, 6), (12, 12)]) == [(0, 9)]


class FakeTranslator:
    name, model = "fake-coach", None

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        assert schema is translator.TRANSLATE_SCHEMA
        self.calls += 1
        data = {
            "text_zh": "独立完成任务 1-3，满分 100 分。",
            "key_en": ["Tasks 1-3", "not in text"],
            "key_zh": ["满分 100 分"],
        }
        return ChatResult(json.dumps(data), data, Usage())


def _local(client: TestClient, text: str = TEXT) -> int:
    r = client.post("/api/assignments", json={"title": "HHL", "text": text}, headers=H)
    return int(r.json()["id"])


def test_brief_then_translation_is_cached(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    b = client.get(f"/api/assignments/{aid}/brief", headers=H).json()
    assert b["zh"] is None and "individually" in _marked(b["en"]["text"], b["en"]["highlights"])

    fake = FakeTranslator()
    ctx.backend_factory = lambda cfg, scratch: fake
    b = client.post(f"/api/assignments/{aid}/translate", headers=H).json()
    assert b["zh"]["text"].startswith("独立完成")
    zh_marked = _marked(b["zh"]["text"], b["zh"]["highlights"])
    assert "满分 100 分" in zh_marked or "100 分" in "".join(zh_marked)
    assert "Tasks 1-3" in _marked(b["en"]["text"], b["en"]["highlights"])  # Coach phrase, verbatim
    client.post(f"/api/assignments/{aid}/translate", headers=H)
    assert fake.calls == 1  # saved, not translated again
    assert client.get("/api/assignments/999/brief", headers=H).status_code == 404


def test_open_folder_only_inside_the_workspace_and_only_locally(ctx: services.Context) -> None:
    opened: list[Path] = []
    ctx.reveal = opened.append
    remote = TestClient(create_app(ctx, TOKEN, run_workers=False))
    aid = _local(remote)
    # TestClient's host is "testclient": not local, so refused.
    assert (
        remote.post("/api/open", json={"kind": "assignment", "id": aid, "area": "attachments"}, headers=H).status_code
        == 403
    )

    ctx.local_clients = frozenset({"testclient"})
    local = TestClient(create_app(ctx, TOKEN, run_workers=False))
    r = local.post("/api/open", json={"kind": "assignment", "id": aid, "area": "attachments"}, headers=H)
    assert r.status_code == 200 and opened[-1].parts[-2:] == ("source", "attachments")
    assert (
        local.post("/api/open", json={"kind": "assignment", "id": aid, "area": "../.."}, headers=H).status_code == 422
    )
    assert local.post("/api/open", json={"kind": "course", "id": 999, "area": "slides"}, headers=H).status_code == 404
    assert local.post("/api/open", json={"kind": "disk", "id": 1}, headers=H).status_code == 422


def test_workbench_follows_the_run(client: TestClient, ctx: services.Context) -> None:
    state = client.get("/api/agents", headers=H).json()
    assert [a["role"] for a in state["agents"]] == ["main", "solver", "coach", "translator", "searcher"]
    assert {a["state"] for a in state["agents"]} == {"sleeping"}
    assert not any(e["active"] for e in state["edges"])

    aid = _local(client)
    conn = ctx.connect()
    conn.execute(
        "INSERT INTO run (assignment_id, status, step, rounds, started_at) VALUES (?, 'running', 'SOLVING', 1, 'x')",
        (aid,),
    )
    s = agents.state(conn)
    by = {a["role"]: a for a in s["agents"]}
    assert by["solver"]["state"] == "working" and by["solver"]["assignment_id"] == aid
    assert [e for e in s["edges"] if e["active"]] == [{"from": "main", "to": "solver", "active": True, "back": False}]
    conn.execute("UPDATE run SET rounds = 2")
    edge = next(e for e in agents.state(conn)["edges"] if e["active"])
    assert (edge["from"], edge["to"], edge["back"]) == ("main", "solver", True)  # sent back to revise
    conn.execute("UPDATE run SET status = 'done'")


def test_agents_wake_after_work_then_doze_off(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    by = {a["role"]: a["state"] for a in agents.state(ctx.connect())["agents"]}
    assert by["coach"] == "idle" and by["main"] == "idle"
    from datetime import UTC, datetime, timedelta

    later = datetime.now(UTC) + timedelta(hours=1)
    assert {a["state"] for a in agents.state(ctx.connect(), now=later)["agents"]} == {"sleeping"}


def test_only_one_sync_at_a_time(ctx: services.Context) -> None:
    conn = ctx.connect()
    (ctx.data_dir / "sync.lock").write_text("123")
    with pytest.raises(services.SyncBusy):
        services.sync(ctx, conn)
    old = (ctx.data_dir / "sync.lock").stat().st_mtime - 3 * 3600
    os.utime(ctx.data_dir / "sync.lock", (old, old))  # a crashed process left it behind
    with pytest.raises(services.NotConfigured):  # past the lock; fails later for lack of Canvas
        services.sync(ctx, conn)
    assert not (ctx.data_dir / "sync.lock").exists()


def test_read_only_originals_and_writable_copies(tmp_path: Path) -> None:
    src = tmp_path / "ws" / "a" / "source"
    src.mkdir(parents=True)
    (src / "brief.pdf").write_bytes(b"x")
    paths.make_read_only(src)
    assert not os.access(src / "brief.pdf", os.W_OK)
    scratch = tmp_path / "ws" / "scratch" / "solver"
    import shutil

    shutil.copytree(src, scratch / "source")
    paths.safe_rmtree_within(scratch, tmp_path / "ws" / "scratch")  # read-only copies still deletable
    assert not scratch.exists()
    paths.make_writable(src)
    assert (src / "brief.pdf").stat().st_mode & stat.S_IWRITE


def test_a_run_leaves_the_ai_version_read_only(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    vdir = Path(ctx.connect().execute("SELECT path FROM artifact WHERE origin = 'ai'").fetchone()[0])
    files = [p for p in vdir.rglob("*") if p.is_file()]
    assert files and not any(os.access(p, os.W_OK) for p in files)
    # Seeding "my version" from it gives an editable copy.
    art = ctx.connect().execute("SELECT id FROM artifact WHERE origin = 'ai'").fetchone()[0]
    client.post(f"/api/assignments/{aid}/mine/seed/{art}", headers=H)
    draft = vdir.parent.parent / "mine" / "draft"
    assert all(os.access(p, os.W_OK) for p in draft.rglob("*") if p.is_file())


def test_pdfs_of_any_category_are_served(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    """REQUIREMENTS §4.9 (owner, 2026-11-23): whatever LINJA can show is read in the workspace."""
    from linja.scheduler.sync import LibraryOptions, sync_all
    from tests.test_library import fake_main_classify
    from tests.test_sync import FakeClient

    conn = ctx.connect()
    sync_all(conn, FakeClient(), tmp_path / "ws", "ask", library=LibraryOptions(classify=fake_main_classify))  # type: ignore[arg-type]
    rows = {r["title"]: r for r in conn.execute("SELECT * FROM course_file")}
    slides, syllabus = rows["Lecture 1.pdf"]["id"], rows["Course Syllabus.pdf"]["id"]
    r = client.get(f"/api/library/{slides}/pdf", headers=H)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    # The syllabus is not downloaded by itself (only slides are): nothing to serve yet.
    assert client.get(f"/api/library/{syllabus}/pdf", headers=H).status_code == 404
    saved = tmp_path / "syllabus.pdf"
    saved.write_bytes(b"%PDF-1.4 fictional")
    conn.execute("UPDATE course_file SET path = ? WHERE id = ?", (str(saved), syllabus))
    assert client.get(f"/api/library/{syllabus}/pdf", headers=H).status_code == 200
    lib = client.get(f"/api/courses/{rows['Lecture 1.pdf']['course_id']}/library", headers=H).json()
    exts = {f["title"]: f["ext"] for f in lib["files"] if f["downloaded"]}
    assert exts["Lecture 1.pdf"] == "pdf" and exts["Course Syllabus.pdf"] == "pdf"


def test_a_report_that_could_not_be_read_is_reread_not_resolved(client: TestClient, ctx: services.Context) -> None:
    from linja.backends import SolverResult

    calls: list[str] = []

    class BomSolver:
        name, model = "fake", None

        def run(
            self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Any = None
        ) -> SolverResult:
            calls.append("solve")
            (workdir / "out" / "a.md").write_text("answer", encoding="utf-8")
            status = {"status": "PARTIAL", "summary": "needs ID", "deliverables": [{"path": "out/a.md"}],
                      "verification": [], "unfinished": [], "needs_user": []}  # fmt: skip
            (workdir / "status.json").write_text("garbage" + json.dumps(status), encoding="utf-8")
            return SolverResult(0, False, 1.0, Usage())

    backend = ctx.extra["backend"]
    backend.solver = BomSolver()
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    conn = ctx.connect()
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "BLOCKED"

    # The report was fine after all (here: repaired; in real life: a BOM LINJA now reads).
    run_dir = (
        Path(conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()[0]) / ".linja" / "runs" / "1"
    )
    text = (run_dir / "status.json").read_text(encoding="utf-8").removeprefix("garbage")
    (run_dir / "status.json").write_text(text, encoding="utf-8-sig")
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    assert calls == ["solve"]  # not solved again
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "READY_PARTIAL"
    assert conn.execute("SELECT COUNT(*) FROM artifact WHERE origin = 'ai'").fetchone()[0] == 1


def test_profile_chat_and_revise_from_chat(client: TestClient, ctx: services.Context) -> None:
    r = client.patch("/api/settings", json={"profile.name": "Test Student", "profile.student_id": "12345"}, headers=H)
    assert r.json()["profile"]["student_id"] == "12345"

    aid = _local(client)
    assert client.post(f"/api/assignments/{aid}/revise", headers=H).status_code == 409  # nothing to revise yet
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()

    r = client.post(
        f"/api/assignments/{aid}/chat", json={"text": "AI-use statement: I used LINJA for drafting."}, headers=H
    )
    assert r.status_code == 202
    msgs = client.get(f"/api/assignments/{aid}/chat", headers=H).json()
    user_at = next(i for i, m in enumerate(msgs) if m["speaker"] == "user")
    reply = msgs[user_at + 1]
    assert (reply["speaker"], reply["status"]) == ("main", "done") and reply["body"]  # Main answers
    assert client.post(f"/api/assignments/{aid}/chat", json={"text": "  "}, headers=H).status_code == 422

    backend = ctx.extra["backend"]
    assert client.post(f"/api/assignments/{aid}/revise", headers=H).status_code == 202
    Executor(ctx).tick()
    prompt = backend.solver.prompts[-1]
    assert "## From the student" in prompt
    assert "Your previous report. ./out/ already contains that version" in prompt  # carries on
    assert "I used LINJA for drafting." in prompt and "12345" in prompt
    # The student's words sit outside the course-data block.
    assert prompt.index("I used LINJA for drafting.") < prompt.index("course-data-")
    versions = [v["version"] for v in client.get(f"/api/assignments/{aid}", headers=H).json()["versions"]]
    assert versions == [1]  # one AI version, revised in place (owner, 2026-11-17)
    assert len(backend.solver.prompts) == 2  # one revision round, not a full re-run of Main


def test_non_solving_items_never_block_by_contract() -> None:
    from linja.packs.loader import SOLVER_HEADER

    assert "NEVER a reason to report PARTIAL or BLOCKED" in SOLVER_HEADER
    assert "Do not invent an AI-use statement" in SOLVER_HEADER


def test_web_effects_never_return_a_value() -> None:
    """A useEffect written as `() => expr` returns expr; React then calls it as a
    cleanup. scrollIntoView returns a Promise in recent Chromium, which froze the chat."""
    import re

    web = Path(__file__).resolve().parents[2] / "apps" / "web" / "src"
    if not web.is_dir():
        pytest.skip("web app not present")
    for f in web.rglob("*.tsx"):
        assert not re.search(r"useEffect\(\(\)\s*=>\s*[^{\s]", f.read_text("utf-8")), f.name


def test_chat_settles_todos_and_carries_on_by_itself(client: TestClient, ctx: services.Context) -> None:
    """REQUIREMENTS §4.12: states follow the conversation; "go on" needs no button."""
    from linja.core import todos

    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    conn = ctx.connect()
    tid = todos.add(conn, todos.NewTodo(todos.Kind.NEEDS_USER, "blocking", "Name and student ID"), aid)
    other = conn.execute("SELECT id FROM todo WHERE id != ? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()

    backend = ctx.extra["backend"]
    # The fake Solver claims to settle this to-do and one that is not open here (ignored).
    backend.chat.chat_reply = {"reply": "Starting now.", "continue_now": True, "resolved_todos": [tid, 99999]}
    client.post(f"/api/assignments/{aid}/chat", json={"text": "ID 12345, go on"}, headers=H)
    assert conn.execute("SELECT status FROM todo WHERE id = ?", (tid,)).fetchone()[0] == "done"
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "QUEUED"
    if other is not None:
        assert conn.execute("SELECT status FROM todo WHERE id = ?", (other[0],)).fetchone()[0] in ("open", "done")
    Executor(ctx).tick()
    versions = [v["version"] for v in client.get(f"/api/assignments/{aid}", headers=H).json()["versions"]]
    assert versions == [1]  # one AI version, revised in place (owner, 2026-11-17)

    # Saying "go on" while it is already running is harmless.
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    client.post(f"/api/assignments/{aid}/chat", json={"text": "go on"}, headers=H)
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'chat_continue_skipped'").fetchone()[0] == 1


def test_the_dashboard_listens_to_every_event_type() -> None:
    """Timely status (owner, 2026-11-17): a page refreshes only on event types it
    listens to, so every type the backend records must be in the web client's list."""
    import re

    root = Path(__file__).resolve().parents[1] / "linja"
    web = Path(__file__).resolve().parents[2] / "apps" / "web" / "src" / "api.ts"
    if not web.is_file():
        pytest.skip("web app not present")
    recorded: set[str] = set()
    for f in root.rglob("*.py"):
        recorded |= set(re.findall(r'record_event\(\s*(?:self\.)?conn,\s*"([a-z_]+)"', f.read_text("utf-8")))
    listened = set(re.findall(r'^  "([a-z_]+)",$', web.read_text("utf-8"), re.MULTILINE))
    assert recorded <= listened, sorted(recorded - listened)


def test_briefs_are_translated_ahead_when_idle(client: TestClient, ctx: services.Context) -> None:
    from linja.scheduler.executor import TRANSLATION_OFFSET

    cfg = ctx.load_config()
    cfg.translate_ahead = True
    ctx.save_config(cfg)
    fake = FakeTranslator()
    ctx.backend_factory = lambda cfg, scratch: fake
    aid = _local(client)
    assert Executor(ctx).tick() == -TRANSLATION_OFFSET - aid
    assert client.get(f"/api/assignments/{aid}/brief", headers=H).json()["zh"] is not None
    assert Executor(ctx).tick() is None and fake.calls == 1  # nothing left to translate


def test_download_endpoints(client: TestClient, ctx: services.Context) -> None:
    client.patch("/api/settings", json={"canvas.base_url": "https://canvas.example.edu"}, headers=H)
    client.post("/api/sources/canvas/sync", json={}, headers=H)
    conn = ctx.connect()
    rows = {r["title"]: r for r in conn.execute("SELECT * FROM course_file")}
    course_id = rows["Course Syllabus.pdf"]["course_id"]
    lib = client.get(f"/api/courses/{course_id}/library", headers=H).json()
    syl = next(f for f in lib["files"] if f["title"] == "Course Syllabus.pdf")
    assert syl["downloaded"] is False and syl["canvas_url"].endswith("/files/900")
    r = client.post(f"/api/library/{syl['id']}/download", headers=H)
    assert r.status_code == 200 and r.json()["path"].endswith("Course Syllabus.pdf")
    r = client.post(f"/api/courses/{course_id}/library/download", json={"category": "syllabus"}, headers=H)
    assert r.status_code == 202
    left = conn.execute(
        "SELECT COUNT(*) FROM course_file WHERE category = 'syllabus' AND kind = 'file' AND path IS NULL"
    ).fetchone()[0]
    assert left == 0
    assert client.post("/api/library/99999/download", headers=H).status_code == 404


def test_a_run_fetches_the_syllabus_files_it_needs(client: TestClient, ctx: services.Context) -> None:
    client.patch("/api/settings", json={"canvas.base_url": "https://canvas.example.edu"}, headers=H)
    client.post("/api/sources/canvas/sync", json={}, headers=H)
    conn = ctx.connect()
    assert conn.execute("SELECT path FROM course_file WHERE title = 'Course Syllabus.pdf'").fetchone()[0] is None
    aid = conn.execute("SELECT id FROM assignment WHERE external_id = '501'").fetchone()[0]
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    assert conn.execute("SELECT path FROM course_file WHERE title = 'Course Syllabus.pdf'").fetchone()[0]


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        ("PermissionError: [WinError 32] used by another process", "retry"),
        ("BackendError: codex timed out after 600s", "retry"),
        ("CanvasError: transfer broke off: IncompleteRead", "retry"),
        ("BackendError: You've hit your usage limit", "needs_student"),
        ("BackendError: model_not_found", "needs_student"),
        ("ValueError: something odd", "unknown"),
    ],
)
def test_failures_are_classified(error: str, kind: str) -> None:
    assert services.classify_failure(error) == kind


class _FlakySolver:
    """Dies without a status the first ``fail`` times, then works."""

    name, model = "fake", None

    def __init__(self, fail: int) -> None:
        self.fail, self.calls = fail, 0

    def run(self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Any = None) -> Any:
        from linja.backends import SolverResult

        self.calls += 1
        if self.calls <= self.fail:
            return SolverResult(1, False, 1.0, Usage(), "stream disconnected")
        (workdir / "out" / "a.md").write_text("answer", encoding="utf-8")
        status = {"status": "DONE", "summary": "all good", "deliverables": [{"path": "out/a.md"}],
                  "verification": [], "unfinished": [], "needs_user": []}  # fmt: skip
        (workdir / "status.json").write_text(json.dumps(status), encoding="utf-8")
        return SolverResult(0, False, 1.0, Usage())


def test_main_retries_a_temporary_failure_and_reports_in_the_chat(client: TestClient, ctx: services.Context) -> None:
    backend = ctx.extra["backend"]
    backend.solver = _FlakySolver(fail=1)
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()  # fails; Main decides to run again
    conn = ctx.connect()
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "QUEUED"
    Executor(ctx).tick()  # the retry works
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "READY"
    said = [m["body"] for m in client.get(f"/api/assignments/{aid}/chat", headers=H).json() if m["speaker"] == "main"]
    # Main's own words at each step (the fake Main names the step and its choice).
    for expected in ("Main on run_failed: retry", "Main on solver_returned: distill",
                     "Main on run_finished: finish"):  # fmt: skip
        assert expected in said, expected
    assert all(chr(92) + "n" not in m for m in said)


def test_main_stops_after_two_retries_and_leaves_quota_problems_to_the_student(
    client: TestClient, ctx: services.Context
) -> None:
    backend = ctx.extra["backend"]
    backend.solver = _FlakySolver(fail=10)
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    for _ in range(4):
        Executor(ctx).tick()
    conn = ctx.connect()
    # Guard rail: at most two automatic retries a day, whatever Main would like.
    assert conn.execute("SELECT COUNT(*) FROM run WHERE assignment_id = ?", (aid,)).fetchone()[0] == 3
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "FAILED"
    last = [m["body"] for m in client.get(f"/api/assignments/{aid}/chat", headers=H).json()][-1]
    assert last == "Main on run_failed: stop"

    aid2 = _local(client)
    services.main_after_run(ctx, conn, 1, aid2, "failed", "BackendError: You've hit your usage limit")
    said = [m["body"] for m in client.get(f"/api/assignments/{aid2}/chat", headers=H).json()]
    assert said == ["Main on run_failed: stop"]  # LINJA's hint for quota problems: stop, not retry


def test_the_solver_sees_what_went_wrong(client: TestClient, ctx: services.Context) -> None:
    backend = ctx.extra["backend"]
    backend.solver = _FlakySolver(fail=10)
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    client.post(f"/api/assignments/{aid}/chat", json={"text": "what went wrong?"}, headers=H)
    prompt = backend.chat.prompts[-1]
    assert "What happened recently" in prompt and "stream disconnected" in prompt


def test_chat_calls_never_share_a_folder(tmp_path: Path) -> None:
    import threading

    from linja.backends import cli_codex

    seen: list[str] = []
    gate = threading.Barrier(3)
    backend = cli_codex.CodexBackend(tmp_path)

    def use() -> None:
        slot, lock = backend._chat_slot()  # locked across threads and processes
        try:
            seen.append(slot)
            gate.wait(timeout=5)
        finally:
            lock.release()

    threads = [threading.Thread(target=use) for _ in range(3)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(set(seen)) == 3


def test_oversized_prompts_fail_clearly(tmp_path: Path) -> None:
    from linja.backends import BackendError
    from linja.backends.cli_codex import MAX_PROMPT_CHARS, CodexBackend

    with pytest.raises(BackendError, match="prompt too large"):
        CodexBackend(tmp_path).complete("x" * (MAX_PROMPT_CHARS + 1))


def test_a_broken_download_is_a_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import http.client

    from linja.sources import canvas_api

    class Resp:
        status = 200
        headers: ClassVar[dict[str, str]] = {}

        def __enter__(self) -> Any:
            return self

        def __exit__(self, *a: object) -> None:
            return None

        def read(self) -> bytes:
            raise http.client.IncompleteRead(b"x", 10)

    monkeypatch.setattr(canvas_api._opener, "open", lambda req, timeout: Resp())
    with pytest.raises(canvas_api.CanvasError) as err:
        canvas_api.urllib_transport("https://canvas.example.edu/x", {})
    assert err.value.kind is canvas_api.ErrorKind.NETWORK


def test_brief_includes_attached_instructions(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client, "See the PDF.")
    adir = Path(ctx.connect().execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()[0])
    att = adir / "source" / "attachments"
    att.mkdir(parents=True, exist_ok=True)
    (att / "Instructions.md").write_text(r"Task 1: prove that $e^{i\pi} = -1$. Worth 40 marks.", encoding="utf-8")
    (att / "data.zip").write_bytes(b"PK")
    text = client.get(f"/api/assignments/{aid}/brief", headers=H).json()["en"]
    assert "## Instructions.md" in text["text"] and r"$e^{i\pi} = -1$" in text["text"]
    assert "40 marks" in _marked(text["text"], text["highlights"])
    assert "data.zip" not in text["text"]  # archives are listed as attachments, not read
    assert any(p.name.startswith("Instructions.md.") for p in (adir / ".linja" / "attachment-text").iterdir())


def test_notebooks_reach_reviewers_as_text(tmp_path: Path) -> None:
    from linja.roles.orchestrator import deliverable_sections

    nb = {"cells": [{"cell_type": "code", "source": ["print(1+1)"], "outputs": [{"text": ["2\n"]}]},
                    {"cell_type": "markdown", "source": ["# Results"]}]}  # fmt: skip
    (tmp_path / "run.ipynb").write_text(json.dumps(nb), encoding="utf-8")
    ((title, text),) = deliverable_sections(tmp_path)
    assert title.endswith("run.ipynb") and "print(1+1)" in text and "[output]\n2" in text and "# Results" in text


def test_prompt_compiler_budgets_and_keeps_trust_apart() -> None:
    from linja.packs.compiler import PromptCompiler

    pc = PromptCompiler("TASK", total_budget=150)
    pc.add_trusted("From the student", "use my ID 1")
    pc.add_data("A", "a" * 100, budget=80).add_data("B", "b" * 100, budget=100).add_data("C", "c" * 10, budget=10)
    sections = pc.sections()
    assert [t for t, _ in sections] == ["A", "B"]  # C no longer fits the total
    assert sections[0][1].startswith("a" * 80) and "[...truncated]" in sections[0][1]
    assert len(sections[1][1].split("\n")[0]) == 70  # what is left of the total
    prompt = pc.compile()
    assert prompt.index("use my ID 1") < prompt.index("course-data-")


def test_distillation_gets_the_whole_picture(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client, "Prove the identity.")
    adir = Path(ctx.connect().execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()[0])
    (adir / "source" / "attachments").mkdir(parents=True, exist_ok=True)
    (adir / "source" / "attachments" / "Brief.md").write_text("Use Euler's formula.", encoding="utf-8")
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    prompt = (adir / ".linja" / "runs" / "1" / "distill_prompt.md").read_text(encoding="utf-8")
    for part in ("Worked solution walkthrough", "Assignment instructions: Brief.md", "Use Euler's formula.",
                 "Solver report", "Deliverable: a.md", "LaTeX"):  # fmt: skip
        assert part in prompt, part


def test_main_closes_todos_and_instructs_the_solver(client: TestClient, ctx: services.Context) -> None:
    """Owner, 2026-11-17: the chat is the student prompting Main; Main prompts the Solver
    and removes the to-dos the conversation settled."""
    from linja.core import todos

    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    conn = ctx.connect()
    tid = todos.add(conn, todos.NewTodo(todos.Kind.HUMAN_ONLY, "blocking", "Provide the student ID"), aid)
    backend = ctx.extra["backend"]
    backend.chat.chat_reply = {
        "reply": "Got it, the Solver is adding your ID now.",
        "resolved_todos": [tid],
        "solver_instructions": "Put student ID 12345 on the title page and name the zip HW_12345.zip.",
        "continue_now": True,
    }
    client.post(f"/api/assignments/{aid}/chat", json={"text": "my ID is 12345"}, headers=H)
    assert conn.execute("SELECT status FROM todo WHERE id = ?", (tid,)).fetchone()[0] == "done"
    kinds = [(m["speaker"], m["kind"]) for m in client.get(f"/api/assignments/{aid}/chat", headers=H).json()]
    assert ("main", "instruction") in kinds
    Executor(ctx).tick()  # the continuation Main started
    prompt = backend.solver.prompts[-1]
    assert "Main's instructions" in prompt and "HW_12345.zip" in prompt
    assert prompt.index("HW_12345.zip") < prompt.index("course-data-")  # trusted, outside the course data


def test_main_analysis_hears_the_student(client: TestClient, ctx: services.Context) -> None:
    client.patch("/api/settings", json={"profile.student_id": "777"}, headers=H)
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/chat", json={"text": "I will upload it myself."}, headers=H)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    analysis_prompt = next(p for p in ctx.extra["backend"].chat.prompts if "Analyse ONE assignment" in p)
    assert "From the student (trusted)" in analysis_prompt
    assert "777" in analysis_prompt and "I will upload it myself." in analysis_prompt


def test_viewer_reads_inside_the_assignment_only(client: TestClient, ctx: services.Context) -> None:
    aid = _local(client)
    adir = Path(ctx.connect().execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()[0])
    att = adir / "source" / "attachments"
    att.mkdir(parents=True, exist_ok=True)
    (att / "notes.md").write_text("# Hi $x^2$", encoding="utf-8")
    nb = {"cells": [{"cell_type": "markdown", "source": ["## Title"]},
                    {"cell_type": "code", "source": ["1+1"], "outputs": [{"text": ["2"]}]}]}  # fmt: skip
    (att / "run.ipynb").write_text(json.dumps(nb), encoding="utf-8")
    files = client.get(f"/api/assignments/{aid}/area/attachments", headers=H).json()
    assert {f["path"] for f in files} == {"notes.md", "run.ipynb"}
    raw = client.get(f"/api/view?kind=assignment&id={aid}&area=attachments&path=notes.md", headers=H)
    assert raw.status_code == 200 and raw.text == "# Hi $x^2$"
    md = client.get(f"/api/view?kind=assignment&id={aid}&area=attachments&path=run.ipynb&text=true", headers=H).json()
    assert md["format"] == "markdown" and "## Title" in md["text"] and "```python\n1+1\n```" in md["text"]
    escape = client.get(f"/api/view?kind=assignment&id={aid}&area=attachments&path=../../../x", headers=H)
    assert escape.status_code in (404, 422)
    assert client.get(f"/api/view?kind=assignment&id={aid}&area=etc&path=x", headers=H).status_code == 422


def test_main_can_send_work_back_with_its_own_instructions(client: TestClient, ctx: services.Context) -> None:
    """REQUIREMENTS §4.12.0: Main judges the step, not a fixed rule."""
    backend = ctx.extra["backend"]
    backend.chat.decisions = [
        {"action": "revise", "report": "The essay misses the conclusion; sending it back.",
         "solver_instructions": "Add a two-sentence conclusion at the end of a.md.", "resolved_todos": []},
    ]  # fmt: skip
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    prompts = backend.solver.prompts
    assert len(prompts) == 2 and "Add a two-sentence conclusion" in prompts[1]
    chat = client.get(f"/api/assignments/{aid}/chat", headers=H).json()
    assert any(m["kind"] == "instruction" and "conclusion" in m["body"] for m in chat)
    assert any(m["body"] == "The essay misses the conclusion; sending it back." for m in chat)
    assert ctx.connect().execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "READY"


def test_out_of_bounds_choices_and_a_silent_main_fall_back_to_defaults(
    client: TestClient, ctx: services.Context
) -> None:
    backend = ctx.extra["backend"]
    backend.chat.decisions = [{"action": "submit_now", "report": "x", "solver_instructions": "", "resolved_todos": []}]
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    conn = ctx.connect()
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "READY"
    assert len(backend.solver.prompts) == 1  # "submit_now" is not an action: LINJA's default (distill) held

    from linja.roles import main as main_role

    class Broken:
        name, model = "broken", None

        def complete(self, prompt: str, schema: Any = None) -> Any:
            raise BackendError("Main is offline")

    ctx.backend_factory = lambda cfg, scratch: Broken()
    d = services.main_decides(ctx, conn, 1, aid, "solver_returned", ["distill", "revise"], "distill", 1, [])
    assert isinstance(d, main_role.Decision) and d.action == "distill" and not d.by_main
    last = client.get(f"/api/assignments/{aid}/chat", headers=H).json()[-1]["body"]
    assert "Main 这次没能做出判断" in last and "Main is offline" in last


def test_go_on_after_linja_stopped_picks_up_where_it_stopped(client: TestClient, ctx: services.Context) -> None:
    """Owner, 2026-11-26: an assignment must not stay in an error that is no longer true. The
    work was finished when LINJA stopped writing the study notes; "go on" resumes there."""
    aid = _local(client)
    client.post(f"/api/assignments/{aid}/start", json={}, headers=H)
    Executor(ctx).tick()
    conn = ctx.connect()
    run = conn.execute("SELECT id FROM run WHERE assignment_id = ? ORDER BY id DESC", (aid,)).fetchone()[0]
    conn.execute("UPDATE run SET status = 'failed', step = 'DISTILLING', error = 'interrupted' WHERE id = ?", (run,))
    conn.execute("UPDATE assignment SET state = 'FAILED' WHERE id = ?", (aid,))
    backend = ctx.extra["backend"]
    solved_before = len(backend.solver.prompts)
    backend.chat.chat_reply = {"reply": "Carrying on.", "continue_now": True, "resolved_todos": []}
    client.post(f"/api/assignments/{aid}/chat", json={"text": "fixed, go on"}, headers=H)
    queued = conn.execute(
        "SELECT payload FROM event WHERE type = 'run_queued' AND entity_id = ? ORDER BY id DESC", (aid,)
    ).fetchone()[0]
    assert '"revise": true' not in queued, "resumed, not revised"
    Executor(ctx).tick()
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == "READY"
    assert len(backend.solver.prompts) == solved_before, "the Solver did not redo the work"
