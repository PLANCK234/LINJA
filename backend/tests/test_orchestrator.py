"""Full runs against fake backends (ARCHITECTURE §16 'orchestration tests')."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from linja.core import todos
from linja.core.locks import FileLock, LockBusy, assignment_lock, take_solver_slot
from linja.core.states import State
from linja.roles.main import Decision
from linja.roles.orchestrator import Orchestrator, SolverActivity, recover_interrupted
from tests.conftest import FakeChat, FakeSolver, make_assignment, make_course

DONE = {
    "status": "DONE",
    "summary": "Essay written.",
    "deliverables": [{"path": "out/essay.md", "description": "essay"}],
    "verification": [{"check": "word count", "result": "pass", "detail": "480"}],
    "unfinished": [],
    "needs_user": [],
}
POLICY = "Generative AI tools may be used only if disclosed in a short statement."


def setup(conn: sqlite3.Connection, tmp_path: Path, syllabus: str = "") -> tuple[int, Path]:
    course = make_course(conn, tmp_path / "ws")
    if syllabus:
        cdir = Path(course["dir"]) / "_course"
        cdir.mkdir(parents=True)
        (cdir / "syllabus.md").write_text(syllabus, encoding="utf-8")
    aid = make_assignment(conn, course)
    return aid, Path(conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()["dir"])


def orch(conn: sqlite3.Connection, tmp_path: Path, chat: FakeChat, solver: FakeSolver, packs: Path) -> Orchestrator:
    return Orchestrator(conn, chat, solver, packs, tmp_path / "scratch", solver_timeout_s=60)


def state(conn: sqlite3.Connection, aid: int) -> str:
    return str(conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()["state"])


def open_kinds(conn: sqlite3.Connection, aid: int) -> list[str]:
    return sorted(r["kind"] for r in todos.open_todos(conn, aid))


def test_done_run_produces_version_study_material_and_policy_todo(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path, syllabus=f"Course rules.\n{POLICY}\nGrading: 40% essays.")
    chat = FakeChat({"ai_policy_excerpts": [{"source": "Syllabus", "quote": POLICY}]})
    solver = FakeSolver(DONE, {"out/essay.md": "Sorting essay."})
    out = orch(conn, tmp_path, chat, solver, packs_dir).run(aid)

    assert out.state is State.READY and out.version == 1
    assert (adir / "ai" / "v1" / "essay.md").read_text("utf-8") == "Sorting essay."
    assert (adir / "learn" / "study-v1.md").read_text("utf-8") == "# Notes"
    assert state(conn, aid) == "READY"
    # The policy is shown verbatim, attributed, as an info item; it does not block.
    [policy] = todos.open_todos(conn, aid)
    assert (policy["kind"], policy["level"], policy["excerpt"], policy["source_ref"]) == (
        "ai_policy", "info", POLICY, "Syllabus",
    )  # fmt: skip
    assert POLICY in (adir / "TODO.md").read_text("utf-8")
    run = conn.execute("SELECT * FROM run").fetchone()
    assert run["status"] == "done" and run["pack_id"] == "general" and run["pack_version"] == "test-1"
    assert json.loads(run["usage_json"])["input_tokens"] == 10 + 100 + 3  # main, solver, distill
    artifact = conn.execute("SELECT * FROM artifact").fetchone()
    assert artifact["origin"] == "ai" and json.loads(artifact["manifest_json"])[0]["path"] == "essay.md"


def test_prompt_is_archived_isolated_and_keeps_contract_verbatim(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    solver = FakeSolver(DONE, {"out/essay.md": "x"})
    orch(conn, tmp_path, FakeChat(), solver, packs_dir).run(aid)
    prompt = solver.prompts[0]
    archived = (adir / ".linja" / "runs" / "1" / "final_prompt.md").read_text("utf-8")
    assert archived == prompt
    assert "FIXTURE-CONTRACT-VERBATIM" in prompt and "FIXTURE-INSTRUCT" in prompt
    assert "Keep it under 500 words." in prompt  # Main's additions, outside the data block
    tag = prompt.split("Everything between <", 1)[1].split(">", 1)[0]
    assert prompt.index(f"\n<{tag}>\n") < prompt.index("Write a short essay") < prompt.index(f"\n</{tag}>\n")
    assert solver.seen_source == ["assignment.md"]  # the solver works on a copy of source/
    assert "Never ask the user anything" in prompt  # non-interactive: needs go to status.json


def test_hallucinated_policy_quote_is_not_shown(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path, syllabus="Late work loses 10% per day.")
    chat = FakeChat(
        {"ai_policy_excerpts": [{"source": "Syllabus", "quote": "AI is strictly forbidden in this course."}]}
    )
    orch(conn, tmp_path, chat, FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert open_kinds(conn, aid) == []
    analysis = json.loads((adir / ".linja" / "runs" / "1" / "analysis.json").read_text("utf-8"))
    assert analysis["rejected_quotes"][0]["quote"].startswith("AI is strictly")


def test_done_with_missing_deliverable_is_downgraded_to_partial(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    status = {**DONE, "deliverables": [{"path": "out/essay.md"}, {"path": "out/figure.png"}]}
    out = orch(conn, tmp_path, FakeChat(), FakeSolver(status, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert out.state is State.READY_PARTIAL
    [todo] = todos.open_todos(conn, aid)
    assert todo["kind"] == "solver_unfinished" and "out/figure.png" in todo["body"]
    assert conn.execute("SELECT status FROM run").fetchone()["status"] == "partial"


def test_partial_lists_unfinished_and_needs_user_as_blocking(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    status = {
        **DONE,
        "status": "PARTIAL",
        "unfinished": [{"item": "Q3", "reason": "needs lab data"}],
        "needs_user": [{"item": "sign the cover sheet", "reason": "signature"}],
    }
    out = orch(conn, tmp_path, FakeChat(), FakeSolver(status, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert out.state is State.READY_PARTIAL
    rows = todos.open_todos(conn, aid)
    assert {r["kind"] for r in rows} == {"solver_unfinished", "needs_user"}
    assert all(r["level"] == "blocking" for r in rows)


def test_solver_blocked_skips_distillation(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    status = {**DONE, "status": "BLOCKED", "summary": "Needs a video of the student.", "deliverables": []}
    chat = FakeChat()
    out = orch(conn, tmp_path, chat, FakeSolver(status), packs_dir).run(aid)
    assert out.state is State.BLOCKED and out.version is None
    assert len(chat.prompts) == 1  # analysis only, no distillation
    assert not any((adir / "learn").iterdir())
    assert "blocked" in open_kinds(conn, aid)


def test_main_cannot_start_blocks_before_solver(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    chat = FakeChat({"can_start": False, "cannot_start_reason": "Task is on an external quiz site."})
    solver = FakeSolver(DONE)
    out = orch(conn, tmp_path, chat, solver, packs_dir).run(aid)
    assert out.state is State.BLOCKED
    assert solver.prompts == []
    assert "external quiz site" in todos.open_todos(conn, aid)[0]["body"]


def test_human_only_items_become_blocking_todos(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    chat = FakeChat({"human_only": [{"item": "peer review", "reason": "assigned after deadline"}]})
    orch(conn, tmp_path, chat, FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert open_kinds(conn, aid) == ["human_only"]


def test_missing_status_after_clean_exit_is_blocked(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    out = orch(conn, tmp_path, FakeChat(), FakeSolver(None, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert out.state is State.BLOCKED


def test_backend_crash_without_status_is_failed_not_blocked(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    out = orch(conn, tmp_path, FakeChat(), FakeSolver(None, exit_code=3), packs_dir).run(aid)
    assert out.state is State.FAILED
    run = conn.execute("SELECT status, error FROM run").fetchone()
    assert run["status"] == "failed" and "exit 3" in run["error"]


def test_timeout_downgrades_done(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    out = orch(conn, tmp_path, FakeChat(), FakeSolver(DONE, {"out/essay.md": "x"}, timed_out=True), packs_dir).run(aid)
    assert out.state is State.READY_PARTIAL


def test_analysis_retries_once_then_fails(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    assert orch(conn, tmp_path, FakeChat(fail=1), FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir).run(
        aid
    ).state is (State.READY)
    aid2 = make_assignment(conn, conn.execute("SELECT * FROM course").fetchone(), ext="502")
    out = orch(conn, tmp_path, FakeChat(fail=2), FakeSolver(DONE), packs_dir).run(aid2)
    assert out.state is State.FAILED
    assert state(conn, aid2) == "FAILED"


def test_distill_failure_keeps_answer_and_todos(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    status = {**DONE, "needs_user": [{"item": "upload", "reason": "student account"}]}
    chat = FakeChat(distill_text="")  # empty study material is treated as a backend failure
    out = orch(conn, tmp_path, chat, FakeSolver(status, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert out.state is State.READY, "the notes are extra: the work stays finished (owner, 2026-11-26)"
    assert (adir / "ai" / "v1" / "essay.md").exists()
    assert open_kinds(conn, aid) == ["needs_user"]


def test_rerun_adds_version_and_supersedes_old_run_todos(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    partial = {**DONE, "status": "PARTIAL", "unfinished": [{"item": "Q3", "reason": "time"}]}
    orch(conn, tmp_path, FakeChat(), FakeSolver(partial, {"out/essay.md": "first"}), packs_dir).run(aid)
    assert open_kinds(conn, aid) == ["solver_unfinished"]
    out = orch(conn, tmp_path, FakeChat(), FakeSolver(DONE, {"out/essay.md": "second"}), packs_dir).run(aid)
    # One AI version, revised in place; the earlier content is kept in the history.
    assert out.version == 1
    assert (adir / "ai" / "v1" / "essay.md").read_text("utf-8") == "second"
    (backup,) = (adir / ".linja" / "history").iterdir()
    assert (backup / "essay.md").read_text("utf-8") == "first"
    assert not (adir / "ai" / "v2").exists()
    assert open_kinds(conn, aid) == []
    statuses = [r["status"] for r in conn.execute("SELECT status FROM todo ORDER BY id")]
    assert statuses == ["superseded"]


def test_rule_todos_from_sync_survive_reruns(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    todos.add(conn, todos.NewTodo(todos.Kind.OFFLINE, "info", "offline"), aid)
    orch(conn, tmp_path, FakeChat(), FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert open_kinds(conn, aid) == ["offline"]


def test_cannot_start_from_in_progress_state(conn, tmp_path, packs_dir) -> None:
    from linja.core.states import TransitionError

    course = make_course(conn, tmp_path / "ws")
    aid = make_assignment(conn, course, state="SOLVING")
    with pytest.raises(TransitionError):
        orch(conn, tmp_path, FakeChat(), FakeSolver(DONE), packs_dir).run(aid)


def test_interrupted_runs_are_marked_failed(conn, tmp_path) -> None:
    course = make_course(conn, tmp_path / "ws")
    aid = make_assignment(conn, course, state="SOLVING")
    conn.execute("INSERT INTO run (assignment_id, status, started_at) VALUES (?, 'running', 'x')", (aid,))
    with assignment_lock(tmp_path, aid):  # still being run (here, or by `linja run`): left alone
        assert recover_interrupted(conn, tmp_path) == 0
        assert recover_interrupted(conn, tmp_path, held=aid) == 1  # the lock holder recovers its own
    assert state(conn, aid) == "FAILED"
    assert conn.execute("SELECT error FROM run").fetchone()["error"] == "interrupted"
    assert recover_interrupted(conn, tmp_path) == 0


def test_a_run_without_its_lock_was_interrupted(conn, tmp_path) -> None:
    course = make_course(conn, tmp_path / "ws")
    aid = make_assignment(conn, course, state="ANALYZING")
    conn.execute("INSERT INTO run (assignment_id, status, started_at) VALUES (?, 'running', 'x')", (aid,))
    assert recover_interrupted(conn, tmp_path) == 1
    assert state(conn, aid) == "FAILED"


def test_locks_are_exclusive_and_survive_leftover_files(tmp_path) -> None:
    lock = tmp_path / "locks" / "x.lock"
    with FileLock(lock), pytest.raises(LockBusy), FileLock(lock):  # also between handles of one process
        pass
    with FileLock(lock):  # released after the first block
        pass
    # 2026-11-19: a killed backend left the old lock file behind and every executor stalled.
    # A file without a living holder means nothing now.
    lock.write_text("51812", encoding="utf-8")
    with FileLock(lock):
        pass


def test_a_killed_holder_releases_the_lock(tmp_path) -> None:
    import subprocess
    import sys

    lock = tmp_path / "held.lock"
    code = (
        "import sys, time; from pathlib import Path; from linja.core.locks import FileLock; "
        f"FileLock(Path({str(lock)!r})).acquire(); print('held', flush=True); time.sleep(60)"
    )
    holder = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        with pytest.raises(LockBusy):
            FileLock(lock).acquire()
    finally:
        holder.kill()
        holder.wait()
    # In a Windows venv python.exe is a launcher; the interpreter it started ends a moment later.
    for attempt in range(50):
        try:
            with FileLock(lock):
                break
        except LockBusy:
            assert attempt < 49, "the lock outlived its holder"
            time.sleep(0.1)


def test_parallel_runs_take_different_solver_folders(tmp_path) -> None:
    first, a = take_solver_slot(tmp_path)
    second, b = take_solver_slot(tmp_path)
    assert (first, second) == ("solver", "solver-1")
    a.release()
    assert take_solver_slot(tmp_path)[0] == "solver"  # handed back
    b.release()


def test_solver_activity_is_throttled_but_keeps_the_newest(conn, tmp_path) -> None:
    course = make_course(conn, tmp_path / "ws")
    aid = make_assignment(conn, course)
    run_id = conn.execute(
        "INSERT INTO run (assignment_id, status, started_at) VALUES (?, 'running', 'x')", (aid,)
    ).lastrowid
    act = SolverActivity(conn, run_id, 1, every_s=60)
    act("command", "python a.py")
    act("command", "python b.py")  # within the interval: held back
    act("command", "python c.py")  # replaces b
    act("file", "out/report.md")  # another kind is not throttled by commands
    act("secret", "x")  # unknown kinds are ignored
    act.flush()
    rows = [
        json.loads(r[0]) for r in conn.execute("SELECT payload FROM event WHERE type = 'solver_activity' ORDER BY id")
    ]
    assert [(r["kind"], r["text"]) for r in rows] == [
        ("command", "python a.py"),
        ("file", "out/report.md"),
        ("command", "python c.py"),
    ]
    act("note", "word " * 200)
    act.flush()
    last = json.loads(conn.execute("SELECT payload FROM event ORDER BY id DESC LIMIT 1").fetchone()[0])
    assert len(last["text"]) <= 300


def test_missing_pack_fails_cleanly(conn, tmp_path) -> None:
    aid, _ = setup(conn, tmp_path)
    out = orch(conn, tmp_path, FakeChat(), FakeSolver(DONE), tmp_path / "no-packs").run(aid)
    assert out.state is State.FAILED and "missing" in out.message


def test_match_course_files() -> None:
    from linja.roles.orchestrator import match_course_files

    files = [{"id": 1, "display_name": "Coursework1.ZIP"}, {"id": 2, "display_name": "notes.pdf"},
             {"id": 3, "display_name": "notes.docx"}]  # fmt: skip
    found, missing = match_course_files(["coursework1.zip", "coursework1", "notes", "absent.pdf"], files)
    assert {k: v["id"] for k, v in found.items()} == {"coursework1.zip": 1, "coursework1": 1}
    assert missing == ["notes", "absent.pdf"]  # "notes" is ambiguous: not guessed


def test_referenced_course_files_are_fetched_before_solving(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    course_dir = adir.parent
    (course_dir / "_course").mkdir(exist_ok=True)
    (course_dir / "_course" / "files.json").write_text(json.dumps([{"id": 77, "display_name": "starter.zip"}]), "utf-8")
    fetched: list[str] = []

    def fetch(ref: str, dest: Path) -> Path:
        fetched.append(ref)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "starter.zip").write_bytes(b"PK")
        return dest / "starter.zip"

    chat = FakeChat({"referenced_files": ["starter.zip", "handout.pdf"]})
    solver = FakeSolver(DONE, {"out/essay.md": "x"})
    o = Orchestrator(conn, chat, solver, packs_dir, tmp_path / "scratch", 60, fetch)
    o.run(aid)
    assert fetched == ["77"]
    assert "attachments" in solver.seen_source
    [missing] = [r for r in todos.open_todos(conn, aid) if r["kind"] == "attachment_missing"]
    assert "handout.pdf" in missing["body"] and missing["level"] == "blocking"


def test_a_named_file_is_found_elsewhere_in_the_library(conn, tmp_path, packs_dir) -> None:
    """REQUIREMENTS §4.9.1 (2026-11-27): not under Files by that name, but in a module or another
    assignment's attachments under a close name: fetched, no to-do."""
    aid, adir = setup(conn, tmp_path)
    (adir.parent / "_course").mkdir(exist_ok=True)
    (adir.parent / "_course" / "files.json").write_text("[]", "utf-8")
    cid = conn.execute("SELECT course_id FROM assignment WHERE id = ?", (aid,)).fetchone()[0]
    conn.execute(
        "INSERT INTO course_file (course_id, kind, external_id, title, category, classified_by, created_at, "
        "updated_at) VALUES (?, 'assignment_file', 'x1', 'Starter Code (v2).zip', 'other', 'rule', 't', 't')",
        (cid,),
    )
    fid = conn.execute("SELECT id FROM course_file WHERE external_id = 'x1'").fetchone()[0]
    stored = tmp_path / "lib" / "Starter Code (v2).zip"

    def fetch_library(file_id: int) -> None:
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(b"PK")
        conn.execute("UPDATE course_file SET path = ? WHERE id = ?", (str(stored), file_id))

    chat = FakeChat({"referenced_files": ["starter_code_v2.zip"]})
    solver = FakeSolver(DONE, {"out/essay.md": "x"})
    o = Orchestrator(conn, chat, solver, packs_dir, tmp_path / "scratch", 60, None, fetch_library=fetch_library)
    o.run(aid)
    assert (adir / "source" / "attachments" / "Starter Code (v2).zip").is_file()
    assert not [r for r in todos.open_todos(conn, aid) if r["kind"] == "attachment_missing"]
    assert fid


def test_referenced_files_without_login_become_todos(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    (adir.parent / "_course").mkdir(exist_ok=True)
    (adir.parent / "_course" / "files.json").write_text(json.dumps([{"id": 77, "display_name": "a.zip"}]), "utf-8")
    chat = FakeChat({"referenced_files": ["a.zip"]})
    orch(conn, tmp_path, chat, FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir).run(aid)
    assert [r["kind"] for r in todos.open_todos(conn, aid)] == ["attachment_missing"]


def test_fetching_material_triggers_one_reanalysis_and_zip_members_count(conn, tmp_path, packs_dir) -> None:
    import zipfile

    aid, adir = setup(conn, tmp_path)
    (adir.parent / "_course").mkdir(exist_ok=True)
    (adir.parent / "_course" / "files.json").write_text(json.dumps([{"id": 9, "display_name": "cw1.zip"}]), "utf-8")

    def fetch(ref: str, dest: Path) -> Path:
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest / "cw1.zip", "w") as zf:
            zf.writestr("cw1/starter.py", "pass")
        return dest / "cw1.zip"

    class TwoStepChat(FakeChat):
        def complete(self, prompt, schema=None):  # type: ignore[no-untyped-def]
            if schema is not None and "starter.py" not in prompt:
                self.analysis = {**self.analysis, "can_start": False, "cannot_start_reason": "zip missing"}
            elif schema is not None:
                self.analysis = {**self.analysis, "can_start": True, "cannot_start_reason": ""}
            return super().complete(prompt, schema)

    chat = TwoStepChat({"referenced_files": ["cw1.zip", "starter.py"]})
    out = Orchestrator(conn, chat, FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir, tmp_path / "s", 60, fetch).run(
        aid
    )
    assert out.state is State.READY
    schema_calls = [p for p in chat.prompts if "Analyse ONE assignment" in p]
    assert len(schema_calls) == 2
    assert [r["kind"] for r in todos.open_todos(conn, aid)] == []  # starter.py is inside the zip
    assert (adir / ".linja" / "runs" / "1" / "analysis-initial.json").exists()


def test_tool_caches_are_not_versioned(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    files = {"out/essay.md": "x", "out/.uv-cache/blob": "y" * 100, "out/pkg/__pycache__/m.pyc": "z"}
    orch(conn, tmp_path, FakeChat(), FakeSolver(DONE, files), packs_dir).run(aid)
    v1 = adir / "ai" / "v1"
    assert (v1 / "essay.md").exists()
    assert not (v1 / ".uv-cache").exists() and not (v1 / "pkg" / "__pycache__").exists()


def test_backend_error_reason_reaches_the_run_record(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)

    class QuotaSolver(FakeSolver):
        def run(self, workdir, prompt, timeout_s, log_dir, on_activity=None):  # type: ignore[no-untyped-def]
            res = super().run(workdir, prompt, timeout_s, log_dir)
            res.error = "You've hit your usage limit."
            return res

    out = orch(conn, tmp_path, FakeChat(), QuotaSolver(None, exit_code=1), packs_dir).run(aid)
    assert out.state is State.FAILED and "usage limit" in out.message


def test_failed_distillation_resumes_without_rerunning_the_solver(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    status = {**DONE, "needs_user": [{"item": "upload", "reason": "student account"}]}
    solver = FakeSolver(status, {"out/essay.md": "answer"})
    first = orch(conn, tmp_path, FakeChat(distill_text=""), solver, packs_dir).run(aid)
    # The study notes could not be written: the work is still finished (owner, 2026-11-26).
    assert first.state is State.READY
    assert conn.execute("SELECT 1 FROM event WHERE type = 'distill_failed'").fetchone()
    # A process killed while writing the notes leaves the run failed at that step.
    conn.execute(
        "UPDATE run SET status = 'failed', step = 'DISTILLING', error = 'interrupted' WHERE id = ?", (first.run_id,)
    )
    conn.execute("UPDATE assignment SET state = 'FAILED' WHERE id = ?", (aid,))
    o = orch(conn, tmp_path, FakeChat(), FakeSolver(DONE), packs_dir)
    assert o.resumable(aid) is not None
    second = o.run(aid)
    assert second.state is State.READY and second.version == 1
    assert o.solver.prompts == []  # the Solver was not run again
    assert (adir / "learn" / "study-v1.md").read_text("utf-8") == "# Notes"
    assert not (adir / "ai" / "v2").exists()
    [todo] = todos.open_todos(conn, aid)
    assert todo["kind"] == "needs_user" and todo["run_id"] == second.run_id
    assert (adir / ".linja" / "runs" / str(second.run_id) / "review.json").exists()


def test_fresh_or_non_distill_failures_do_not_resume(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    first = orch(conn, tmp_path, FakeChat(), FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir).run(aid)
    conn.execute("UPDATE run SET status = 'failed', step = 'DISTILLING' WHERE id = ?", (first.run_id,))
    conn.execute("UPDATE assignment SET state = 'FAILED' WHERE id = ?", (aid,))
    solver = FakeSolver(DONE, {"out/essay.md": "y"})
    out = orch(conn, tmp_path, FakeChat(), solver, packs_dir).run(aid, fresh=True)
    assert out.version == 1 and len(solver.prompts) == 1
    aid2 = make_assignment(conn, conn.execute("SELECT * FROM course").fetchone(), ext="777")
    orch(conn, tmp_path, FakeChat(fail=2), FakeSolver(DONE), packs_dir).run(aid2)  # failed in analysis
    assert orch(conn, tmp_path, FakeChat(), FakeSolver(DONE), packs_dir).resumable(aid2) is None


def sends_back(times: int):  # type: ignore[no-untyped-def]
    """Main sends the work back to the Solver this many times, then takes LINJA's default."""
    left = [times]

    def decide(run_id, aid, node, allowed, suggested, rounds_left, facts):  # type: ignore[no-untyped-def]
        if node == "solver_returned" and left[0] > 0 and "revise" in allowed:
            left[0] -= 1
            return Decision("revise")
        return Decision(suggested)

    return decide


class RevisingSolver(FakeSolver):
    """Round n writes essay.md = 'v<n>'; records what out/ looked like at the start."""

    def __init__(self, statuses: list[dict | None]) -> None:  # type: ignore[type-arg]
        super().__init__(statuses[0])
        self.statuses = statuses
        self.calls = 0
        self.started_with: list[list[str]] = []

    def run(self, workdir, prompt, timeout_s, log_dir, on_activity=None):  # type: ignore[no-untyped-def]
        self.started_with.append(sorted(p.name for p in (workdir / "out").iterdir()))
        self.status = self.statuses[min(self.calls, len(self.statuses) - 1)]
        self.calls += 1
        self.files = {"out/essay.md": f"v{self.calls}"} if self.status is not None else {}
        return super().run(workdir, prompt, timeout_s, log_dir)


def test_main_sends_the_work_back_once(conn, tmp_path, packs_dir) -> None:
    aid, adir = setup(conn, tmp_path)
    solver = RevisingSolver([DONE])
    o = orch(conn, tmp_path, FakeChat(), solver, packs_dir)
    o.decide = sends_back(1)
    out = o.run(aid)
    assert out.state is State.READY and out.version == 1
    assert solver.started_with == [[], ["essay.md"]]  # round 2 starts from v1
    # Revised in place; round 1's content is in the history.
    (backup,) = (adir / ".linja" / "history").iterdir()
    assert (backup / "essay.md").read_text("utf-8") == "v1"
    assert conn.execute("SELECT rounds FROM run").fetchone()[0] == 2
    assert (adir / ".linja" / "runs" / "1" / "final_prompt-r2.md").exists()
    assert conn.execute("SELECT COUNT(*) FROM review").fetchone()[0] == 0  # no Teacher any more (2026-11-23)


def test_revisions_stop_at_pack_max_rounds(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    solver = RevisingSolver([DONE])
    o = orch(conn, tmp_path, FakeChat(), solver, packs_dir)
    o.decide = sends_back(99)
    out = o.run(aid)
    assert solver.calls == 1 + 2  # fixture pack: max_rounds = 2
    assert out.version == 1  # still the one AI version


def test_without_main_sending_it_back_there_is_one_round(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    solver = RevisingSolver([DONE])
    orch(conn, tmp_path, FakeChat(), solver, packs_dir).run(aid)
    assert solver.calls == 1


def test_handing_partial_work_to_the_coach_does_not_make_it_done(conn, tmp_path, packs_dir) -> None:
    """Hard rule 4: "distill" never turns PARTIAL into DONE, and what is left stays a TODO."""
    aid, _ = setup(conn, tmp_path)
    partial = {**DONE, "status": "PARTIAL", "unfinished": [{"item": "Q2", "reason": "time"}]}
    out = orch(conn, tmp_path, FakeChat(), RevisingSolver([partial]), packs_dir).run(aid)
    assert out.state is State.READY_PARTIAL
    assert "solver_unfinished" in open_kinds(conn, aid)


def test_failed_revision_keeps_previous_version(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    solver = RevisingSolver([DONE, {**DONE, "status": "BLOCKED", "deliverables": []}])
    o = orch(conn, tmp_path, FakeChat(), solver, packs_dir)
    o.decide = sends_back(1)
    out = o.run(aid)
    assert out.state is State.READY and out.version == 1
    assert "revision_failed" in [r["type"] for r in conn.execute("SELECT type FROM event")]


def test_crashed_revision_keeps_previous_version(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    solver = RevisingSolver([DONE, None])
    original = solver.run

    def run(workdir, prompt, timeout_s, log_dir, on_activity=None):  # type: ignore[no-untyped-def]
        res = original(workdir, prompt, timeout_s, log_dir)
        if solver.calls == 2:
            res.exit_code, res.error = 1, "usage limit"
        return res

    solver.run = run  # type: ignore[method-assign]
    o = orch(conn, tmp_path, FakeChat(), solver, packs_dir)
    o.decide = sends_back(1)
    out = o.run(aid)
    assert out.state is State.READY and out.version == 1


def test_token_limit_stops_revisions_with_a_reminder(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    solver = RevisingSolver([DONE])
    o = Orchestrator(conn, FakeChat(), solver, packs_dir, tmp_path / "s", 60, max_run_tokens=100, decide=sends_back(9))
    out = o.run(aid)
    assert solver.calls == 1 and out.state is State.READY
    assert [r["kind"] for r in todos.open_todos(conn, aid)] == ["limit"]


def test_limit_reached_before_solving_fails(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    o = Orchestrator(conn, FakeChat(), FakeSolver(DONE), packs_dir, tmp_path / "s", 60, max_run_tokens=1)
    out = o.run(aid)
    assert out.state is State.FAILED and "limit" in out.message


def test_revision_replaces_round_one_todos(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)
    partial = {**DONE, "status": "PARTIAL", "unfinished": [{"item": "Q2", "reason": "time"}]}
    o = orch(conn, tmp_path, FakeChat(), RevisingSolver([partial, DONE]), packs_dir)
    o.decide = sends_back(1)
    o.run(aid)
    assert open_kinds(conn, aid) == []  # Q2 was finished in the revision


def test_cli_show_reports_versions(conn, tmp_path, packs_dir, monkeypatch, capsys) -> None:
    from linja import cli

    aid, _ = setup(conn, tmp_path)
    orch(conn, tmp_path, FakeChat(), FakeSolver(DONE, {"out/essay.md": "x"}), packs_dir).run(aid)
    monkeypatch.setattr(cli, "_conn", lambda: conn)
    assert cli.main(["show", str(aid)]) == 0
    out = capsys.readouterr().out
    assert "ai v1" in out
    assert cli.main(["show", "999"]) == 2


def test_a_deliverable_in_another_encoding_never_stops_a_run(tmp_path) -> None:
    """Found 2026-11-26: a notebook saved in GBK made every distillation fail."""
    from linja.roles.orchestrator import deliverable_sections

    nb = {"cells": [{"cell_type": "markdown", "source": ["# 作业三"], "outputs": []}]}
    (tmp_path / "a.ipynb").write_bytes(json.dumps(nb, ensure_ascii=False).encode("gbk"))
    (tmp_path / "b.ipynb").write_bytes(bytes([0xF5, 0]) + b" not a notebook")
    (tmp_path / "c.md").write_bytes("中文".encode("gbk"))
    got = dict(deliverable_sections(tmp_path))
    assert {"Deliverable: a.ipynb", "Deliverable: c.md"} <= set(got)  # b.ipynb has nothing to show
    assert "[markdown]" in got["Deliverable: a.ipynb"]


def test_an_unexpected_error_fails_the_run_with_its_real_reason(conn, tmp_path, packs_dir) -> None:
    aid, _ = setup(conn, tmp_path)

    class Broken(FakeSolver):
        def run(self, workdir, prompt, timeout_s, log_dir, on_activity=None):  # type: ignore[no-untyped-def]
            raise UnicodeDecodeError("utf-8", bytes([0xF5]), 0, 1, "invalid start byte")

    out = orch(conn, tmp_path, FakeChat(), Broken(DONE), packs_dir).run(aid)
    assert out.state is State.FAILED and "0xf5" in out.message
    assert "UnicodeDecodeError" in conn.execute("SELECT error FROM run WHERE id = ?", (out.run_id,)).fetchone()[0]
