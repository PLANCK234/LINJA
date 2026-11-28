"""The Coach round (REQUIREMENTS §4.10, owner 2026-11-19): built-in prompts, code
questions run against hidden tests, the one-click check, mistake causes, exams,
weekly packs, Main's learning plan and public-course supplements."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import params, prompts, services
from linja.backends import ChatResult, Usage
from linja.core import db
from linja.learning import batches, external, practice, runner, weekly
from linja.roles import coach
from linja.scheduler.executor import WEEKLY_OFFSET, Executor
from linja.scheduler.sync import LibraryOptions, sync_all
from tests.conftest import H
from tests.test_learning import NOW, FakeCoach, _answer, _course_with_library, _seed_questions
from tests.test_sync import FakeClient

PY_TESTS = """
for name, args, want in [("small", (2, 3), 5), ("negative", (-1, 1), 0)]:
    try:
        got = add(*args)
        print(f"PASS {name}" if got == want else f"FAIL {name}: expected {want}, got {got}")
    except Exception as err:
        print(f"FAIL {name}: {err!r}")
"""
CODE_Q = {
    "point": "Merge sort", "kind": "code", "stem": "Write add(a, b).", "options": [], "answer": "Return a + b.",
    "accept": [], "explanation": "Addition.", "difficulty": 1, "language": "python", "variant": "write",
    "starter": "def add(a, b):\n    pass", "solution": "def add(a, b):\n    return a + b", "tests": PY_TESTS,
    "example": "",
}  # fmt: skip


# ------------------------------------------------------------------ storage and prompts


def test_v9_migration_keeps_learning_data(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    for version, script in enumerate(db.MIGRATIONS[:8]):
        for statement in script.split(";"):
            if statement.strip():
                conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {version + 1}")
    conn.execute("INSERT INTO course (source, external_id, name, code, dir) VALUES ('local', '1', 'C', 'C', 'd')")
    conn.execute(
        "INSERT INTO question (course_id, kind, stem, answer, created_at) VALUES (1, 'fill', 'a ____', 'b', 'x')"
    )
    conn.execute("INSERT INTO practice (kind, question_ids_json, started_at) VALUES ('daily', '[1]', 'x')")
    conn.execute(
        "INSERT INTO attempt (question_id, practice_id, answer, graded_by, created_at) VALUES (1, 1, 'c', 'pending', 'x')"
    )
    conn.execute("INSERT INTO review_item (question_id, due_at, updated_at) VALUES (1, 'x', 'x')")
    conn.close()

    new = db.connect(path)
    assert new.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert new.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert new.execute("PRAGMA foreign_key_check").fetchall() == []
    assert new.execute("SELECT extra_json, origin FROM question").fetchone()[:] == ("{}", "course")
    assert new.execute("SELECT coach_status FROM attempt").fetchone()[0] == "failed"  # retried at the next check
    assert new.execute("SELECT cause FROM review_item").fetchone()[0] == "misconception"
    targets = {r["table"] for r in new.execute("PRAGMA foreign_key_list(attempt)")}
    assert targets == {"question", "practice"}
    new.execute("INSERT INTO practice (kind, question_ids_json, started_at) VALUES ('weekly', '[1]', 'x')")


def test_coach_prompts_are_files_with_the_shared_rules() -> None:
    for task in ("points", "questions", "check", "weekly", "distill", "lab"):
        text = prompts.coach(task, language="中文", focus="", friction="", course="C", week="W", pack_guidance="")
        assert "You are the Coach of LINJA" in text and "{language}" not in text
    assert "true_false (about 30%)" in prompts.coach("questions", language="x", friction="")
    assert "PASS <name>" in prompts.coach("questions", language="x", friction="")


# ------------------------------------------------------------------ code


def test_runner_reports_passes_failures_and_timeouts(tmp_path: Path) -> None:
    ok = runner.run("python", "def add(a, b):\n    return a + b", PY_TESTS, tmp_path)
    assert ok.all_passed and (ok.passed, ok.total) == (2, 2)
    wrong = runner.run("python", "def add(a, b):\n    return a - b", PY_TESTS, tmp_path)
    assert (wrong.passed, wrong.total) == (0, 2) and "expected 5, got -1" in wrong.output
    slow = runner.run("python", "while True:\n    pass", PY_TESTS, tmp_path, timeout_s=2)
    assert slow.error == "timeout" and not slow.all_passed
    assert runner.run("cobol", "x", "y", tmp_path).ran is False
    assert list((tmp_path / "code").iterdir()) == []  # nothing left behind


def test_code_questions_must_pass_their_own_tests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert batches.valid_question(CODE_Q, tmp_path) == (True, True)
    broken = CODE_Q | {"solution": "def add(a, b):\n    return a * b"}
    assert batches.valid_question(broken, tmp_path) == (False, False)
    assert batches.valid_question(CODE_Q | {"tests": ""}, tmp_path)[0] is False
    monkeypatch.setattr(runner, "toolchain", lambda lang: None)  # no Python on this machine
    assert batches.valid_question(CODE_Q, tmp_path) == (True, False)  # kept, marked unverified
    assert batches.valid_question({"kind": "fill", "stem": "no blank", "answer": "x"}) == (False, False)
    assert batches.valid_question({"kind": "fill", "stem": "a ___ b", "answer": "x"}) == (True, True)


def test_batches_store_code_questions_with_their_hidden_parts(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, changed = _course_with_library(conn, tmp_path)
    chat = FakeCoach()
    chat.questions_extra = [CODE_Q, CODE_Q | {"stem": "Broken", "solution": "def add(a, b):\n    return 0"}]
    batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), chat, scratch=tmp_path)
    rows = conn.execute("SELECT * FROM question WHERE kind = 'code'").fetchall()
    assert len(rows) == 1  # the one whose solution fails its tests is dropped
    extra = json.loads(rows[0]["extra_json"])
    assert extra["verified"] is True and extra["language"] == "python" and "PASS" in extra["tests"]
    pid = practice.create(conn, "chapter", course_id, [rows[0]["id"]])
    shown = practice.view(conn, pid)["questions"][0]
    assert shown["code"]["starter"].startswith("def add") and "tests" not in shown["code"]
    assert "solution" not in shown["code"]  # revealed only after checking


# ------------------------------------------------------------------ causes


@pytest.mark.parametrize(
    ("kind", "expected", "given", "cause"),
    [
        ("fill", "recursion", "", "unanswered"),
        ("fill", "recursion", "不知道", "unanswered"),
        ("fill", "recursion", "recursoin", "careless"),
        ("fill", "recursion", "iteration", "misconception"),
        ("true_false", "true", "false", "misconception"),
    ],
)
def test_first_guess_at_the_cause(kind: str, expected: str, given: str, cause: str) -> None:
    assert practice.first_cause(kind, expected, given) == cause


def test_fill_accepts_equivalent_forms() -> None:
    assert practice.grade_objective("fill", "O(n log n)", "O(nlogn)")
    assert practice.grade_objective("fill", "n^2", "n squared", ["n squared"])
    assert practice.grade_objective("fill", "a | b", "A ｜ b")
    assert not practice.grade_objective("fill", "a | b", "a")


def _choice(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT id FROM question WHERE kind = 'choice' ORDER BY id LIMIT 1").fetchone()[0])


def test_only_misconceptions_enter_the_mistake_book(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id = _seed_questions(conn, tmp_path)
    qid = _choice(conn)
    fill = int(conn.execute("SELECT id FROM question WHERE kind = 'fill'").fetchone()[0])
    short = int(conn.execute("SELECT id FROM question WHERE kind = 'short_answer'").fetchone()[0])
    pid = practice.start(conn, "chapter", course_id, "Sorting", count=100, now=NOW)

    practice.record(conn, pid, short, "  ", now=NOW)  # blank: no AI needed, not a mistake
    assert practice.pending(conn, pid, 10) == []
    _answer(conn, pid, qid, "B", NOW, cause="unanswered")  # the Coach says: not a real attempt
    assert conn.execute("SELECT COUNT(*) FROM review_item").fetchone()[0] == 0

    _answer(conn, pid, fill, "O(n log m)", NOW, cause="careless")
    item = conn.execute("SELECT * FROM review_item WHERE question_id = ?", (fill,)).fetchone()
    assert item["cause"] == "careless" and item["due_at"] == "2026-11-17T12:00:00Z"
    later = practice.start(conn, "chapter", course_id, "Sorting", count=100, now=NOW + timedelta(days=1))
    _answer(conn, later, fill, "O(n log n)", NOW + timedelta(days=1))
    assert conn.execute("SELECT graduated FROM review_item WHERE question_id = ?", (fill,)).fetchone()[0] == 1

    view = practice.view(conn, pid)
    blank = next(q for q in view["questions"] if q["id"] == short)
    assert blank["attempt"]["error_type"] == "unanswered" and blank["attempt"]["correct"] is False


def test_friction_points_get_low_effort_questions(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id = _seed_questions(conn, tmp_path)
    short = int(conn.execute("SELECT id FROM question WHERE kind = 'short_answer'").fetchone()[0])
    pid = practice.start(conn, "chapter", course_id, "Sorting", count=100)
    practice.record(conn, pid, short, "idk")
    assert practice.friction_points(conn)
    chat = FakeCoach()
    prompts_seen: list[str] = []
    real = chat.complete

    def spy(prompt: str, schema: dict[str, Any] | None = None) -> Any:
        prompts_seen.append(prompt)
        return real(prompt, schema)

    chat.complete = spy  # type: ignore[method-assign]
    # Room under the per-point cap (MAX_QUESTIONS_PER_POINT), so the batch asks for more.
    conn.execute("UPDATE question SET retired = 1 WHERE id != ?", (short,))
    batches.run_batch(conn, batches.request(conn, course_id, "user", []), chat)
    asked = [p for p in prompts_seen if "count:" in p]
    assert asked and "mostly true_false and fill" in asked[0]


# ------------------------------------------------------------------ one-click check


def test_one_click_check_records_runs_and_grades(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id = _seed_questions(conn, tmp_path)
    conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, explanation, created_at, extra_json) "
        "VALUES (?, 1, 'code', 'Write add.', 'a + b', '', 'x', ?)",
        (course_id, json.dumps({k: CODE_Q[k] for k in ("language", "starter", "solution", "tests")})),
    )
    fake = FakeCoach()
    seen: list[str] = []
    real = fake.complete

    def spy(prompt: str, schema: dict[str, Any] | None = None) -> Any:
        seen.append(prompt)
        return real(prompt, schema)

    fake.complete = spy  # type: ignore[method-assign]
    ctx.backend_factory = lambda cfg, scratch: fake
    p = client.post("/api/practice", json={"kind": "chapter", "course_id": course_id, "chapter": "Sorting",
                                           "count": 100}, headers=H).json()  # fmt: skip
    by_kind = {q["kind"]: q for q in p["questions"]}
    answers = [
        {"question_id": by_kind["code"]["id"], "answer": "def add(a, b):\n    return a + b", "seconds": 40},
        {"question_id": by_kind["fill"]["id"], "answer": "O(n log n)", "seconds": 5},
        {"question_id": by_kind["short_answer"]["id"], "answer": "", "seconds": 1},  # left open
    ]
    view = client.post(f"/api/practice/{p['id']}/check", json={"answers": answers}, headers=H).json()
    got = {q["kind"]: q for q in view["questions"]}
    assert got["code"]["attempt"]["run"]["passed"] == 2 and got["code"]["attempt"]["graded_by"] == "coach"
    assert got["code"]["code"]["solution"].startswith("def add")  # shown once checked
    assert got["fill"]["attempt"]["correct"] is True and got["fill"]["attempt"]["seconds"] == 5
    assert "attempt" not in got["short_answer"]
    assert view["checking"] == 0
    assert any("passed 2 of 2 tests" in s for s in seen)  # the Coach saw the test run


def test_check_without_running_code_says_so(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    cfg = ctx.load_config()
    cfg.learning.run_code = False
    ctx.save_config(cfg)
    conn = ctx.connect()
    course_id = _seed_questions(conn, tmp_path)
    conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, created_at, extra_json) "
        "VALUES (?, 1, 'code', 'Write add.', 'a + b', 'x', ?)",
        (course_id, json.dumps({"language": "python", "tests": PY_TESTS, "starter": "def add(a, b):\n    pass"})),
    )
    fake = FakeCoach()
    ctx.backend_factory = lambda cfg, scratch: fake
    qid = int(conn.execute("SELECT id FROM question WHERE kind = 'code'").fetchone()[0])
    pid = practice.create(conn, "chapter", course_id, [qid])
    starter = client.post(f"/api/practice/{pid}/answer", json={"question_id": qid, "answer": "def add(a, b):\n    pass"},
                          headers=H).json()  # fmt: skip
    assert starter["attempt"]["checking"] is False  # the starter code unchanged: unanswered, no AI
    pid2 = practice.create(conn, "chapter", course_id, [qid])
    client.post(
        f"/api/practice/{pid2}/answer", json={"question_id": qid, "answer": "def add(a, b): return 1"}, headers=H
    )
    q = client.get(f"/api/practice/{pid2}", headers=H).json()["questions"][0]
    assert q["attempt"]["run"]["ran"] is False and q["attempt"]["run"]["error"] == "disabled"


# ------------------------------------------------------------------ exams


def test_exams_bring_mistakes_forward(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id = _seed_questions(conn, tmp_path)
    qid = _choice(conn)
    pid = practice.start(conn, "chapter", course_id, "Sorting", count=100, now=NOW)
    _answer(conn, pid, qid, "B", NOW)  # a real mistake, due tomorrow
    assert qid not in practice.daily_plan(conn, NOW)
    batches.add_exam(conn, course_id, "Midterm", (NOW + timedelta(days=5)).date().isoformat(), "main")
    assert practice.upcoming_exams(conn, NOW)[0]["title"] == "Midterm"
    assert qid in practice.daily_plan(conn, NOW)  # an exam is near: back now
    conn.execute("UPDATE review_item SET graduated = 1")
    exam = practice.start(conn, "exam", course_id, count=5, now=NOW)
    assert (
        json.loads(conn.execute("SELECT question_ids_json FROM practice WHERE id = ?", (exam,)).fetchone()[0])[0] == qid
    )


def test_exam_dates_api(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id = _seed_questions(conn, tmp_path)
    soon = (datetime.now(UTC) + timedelta(days=20)).date().isoformat()
    batches.add_exam(conn, course_id, "Final", soon, "main")
    r = client.post(f"/api/courses/{course_id}/exams", json={"title": "Quiz 2", "date": soon}, headers=H)
    assert r.status_code == 200 and {e["title"] for e in r.json()} == {"Final", "Quiz 2"}
    assert (
        client.post(f"/api/courses/{course_id}/exams", json={"title": "x", "date": "soon"}, headers=H).status_code
        == 422
    )
    final = next(e for e in r.json() if e["title"] == "Final")
    left = client.delete(f"/api/courses/{course_id}/exams/{final['id']}", headers=H).json()
    assert [e["title"] for e in left] == ["Quiz 2"]
    assert batches.add_exam(conn, course_id, "Final", soon, "main") is None  # Main does not bring it back
    assert [e["title"] for e in client.get(f"/api/courses/{course_id}/exams", headers=H).json()] == ["Quiz 2"]


# ------------------------------------------------------------------ weekly packs


def test_weekly_pack_material_and_test(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id = _seed_questions(conn, tmp_path)
    conn.execute("UPDATE course SET start_at = '2026-09-07T04:00:00Z'")
    now = datetime.now(UTC)
    [pack_id] = weekly.ensure_current(conn, now, UTC)
    assert weekly.ensure_current(conn, now, UTC) == []  # once a week
    assert weekly.next_pending(conn)["id"] == pack_id
    row = weekly.run_pack(conn, pack_id, FakeCoach(), now=now, tz=UTC)
    assert row["status"] == "done" and row["new_points"] == 2
    text = Path(row["path"]).read_text("utf-8")
    assert "Merge sort, again." in text and Path(row["path"]).parent.name == "每周"
    p = practice.view(conn, row["practice_id"])
    assert p["kind"] == "weekly" and len(p["questions"]) >= 6
    [listed] = weekly.packs(conn, course_id)
    assert listed["label"].startswith("第 ") and listed["text"].startswith("# ")


def test_week_numbers_count_from_the_course_start() -> None:
    course = {"start_at": "2026-09-01T07:00:00Z"}
    monday = weekly.week_start(datetime(2026, 9, 9, 12, tzinfo=UTC), UTC)
    assert monday.isoformat() == "2026-09-07" and weekly.week_no(course, monday, UTC) == 2  # type: ignore[arg-type]
    assert weekly.week_no({"start_at": None}, monday, UTC) is None  # type: ignore[arg-type]


def test_executor_makes_weekly_packs_after_learning(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id, changed = _course_with_library(conn, tmp_path)
    ctx.backend_factory = lambda cfg, scratch: FakeCoach()
    bid = batches.request(conn, course_id, "materials_changed", changed)
    batches.run_batch(conn, bid, FakeCoach())
    [pack_id] = weekly.ensure_current(conn, datetime.now(UTC))
    batches.request(conn, course_id, "user", [])
    assert weekly.next_pending(conn) is None  # waits for the course's learning first
    Executor(ctx).tick()
    assert Executor(ctx).tick() == -WEEKLY_OFFSET - pack_id
    packs = client.get(f"/api/courses/{course_id}/weekly", headers=H).json()
    assert packs[0]["status"] == "done" and packs[0]["practice_id"]


# ------------------------------------------------------------------ Main's plan and supplements


def test_main_plans_the_batch_under_guard_rails(conn: sqlite3.Connection, tmp_path: Path) -> None:
    client = FakeClient()
    client.pages_list = [
        {"url": "w1", "title": "Week 1 overview", "body": "<p>Merge sort and stability.</p>"},
        {"url": "admin", "title": "Office hours", "body": "<p>Room 101 on Tuesdays.</p>"},
    ]
    rep = sync_all(conn, client, tmp_path / "ws", "ask", library=LibraryOptions())  # type: ignore[arg-type]
    (course_id, changed), *_ = rep.library_changed.items()
    keys = {r["title"]: f"f{r['id']}" for r in conn.execute("SELECT id, title FROM course_file WHERE kind = 'page'")}
    seen: dict[str, Any] = {}

    def plan(course: sqlite3.Row, materials: list[dict[str, Any]]) -> dict[str, Any]:
        seen["materials"] = materials
        return {
            "order": [keys["Week 1 overview"], "f9999"],
            "skip": [keys["Office hours"]],
            "focus": [{"key": keys["Week 1 overview"], "focus": "stress stability"}],
            "question_scale": 9,
            "supplements": [{"course": "CS 101 notes", "url": "https://notes.example.edu/sorting", "why": "x"},
                            {"course": "bad", "url": "http://insecure.example.edu", "why": "x"}],
            "exams": [{"title": "Midterm", "date": "2026-12-01"}, {"title": "Vague", "date": "next week"}],
            "report": "Sorting first.",
        }  # fmt: skip

    fetched: list[list[dict[str, str]]] = []

    def fetch(course: sqlite3.Row, sups: list[dict[str, str]]) -> list[int]:
        fetched.append(sups)
        return external.fetch(
            conn,
            course,
            sups,
            transport=lambda url: ("text/html", f"<title>Sorting notes</title><p>{'Quick sort. ' * 40}</p>".encode()),
        )

    chat = FakeCoach()
    prompts_seen: list[str] = []
    real = chat.complete
    supplement_points = [
        {"chapter": "Sorting", "title": "Merge sort", "body": "Their version.", "importance": 3, "source": "n"},
        {"chapter": "Sorting", "title": "Quick sort", "body": "Partition.", "importance": 2, "source": "notes"},
    ]

    def spy(prompt: str, schema: dict[str, Any] | None = None) -> Any:
        prompts_seen.append(prompt)
        if schema is coach.POINTS_SCHEMA and "外部补充" in prompt:
            data = {"points": supplement_points}
            return ChatResult(json.dumps(data), data, Usage(1, 0, 1, 0))
        return real(prompt, schema)

    chat.complete = spy  # type: ignore[method-assign]
    row = batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), chat,
                            plan=plan, fetch_external=fetch)  # fmt: skip
    assert row["status"] == "done"
    assert {m["title"] for m in seen["materials"]} >= {"Week 1 overview", "Office hours"}
    assert [s["url"] for s in fetched[0]] == ["https://notes.example.edu/sorting"]  # https only
    point_prompts = [p for p in prompts_seen if "Existing knowledge points" in p or "knowledge base" in p]
    assert "Office hours" not in "".join(point_prompts)  # skipped by Main
    assert "stress stability" in point_prompts[0]
    origins = dict(conn.execute("SELECT title, origin FROM knowledge_point").fetchall())
    assert origins == {"Merge sort": "course", "Stability": "course", "Quick sort": "external"}
    body = conn.execute("SELECT body FROM knowledge_point WHERE title = 'Merge sort'").fetchone()[0]
    assert body != "Their version."  # the course's own point is not overwritten by a supplement
    source = conn.execute("SELECT source_hint FROM knowledge_point WHERE title = 'Quick sort'").fetchone()[0]
    assert source.startswith("外部补充 · CS 101 notes")
    assert json.loads(row["plan_json"])["report"] == "Sorting first."
    exams = [r["title"] for r in conn.execute("SELECT title FROM course_exam")]
    assert exams == ["Midterm"]  # the date that was not a date is ignored
    counts = [n for _, n in conn.execute(
        "SELECT kp.title, COUNT(q.id) FROM knowledge_point kp JOIN question q ON q.knowledge_point_id = kp.id "
        "WHERE kp.title = 'Merge sort' GROUP BY kp.id")]  # fmt: skip
    assert counts == [4]  # importance 3 -> 3, times the clamped factor 1.5, capped at 4 per point


def test_without_main_everything_is_processed(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, changed = _course_with_library(conn, tmp_path)

    def broken(course: sqlite3.Row, materials: list[dict[str, Any]]) -> dict[str, Any]:
        raise RuntimeError("Main is offline")

    row = batches.run_batch(
        conn, batches.request(conn, course_id, "materials_changed", changed), FakeCoach(), plan=broken
    )
    assert row["status"] == "done" and row["points_added"] == 2
    assert conn.execute("SELECT 1 FROM event WHERE type = 'learning_plan_failed'").fetchone()


@pytest.mark.parametrize(
    "url",
    ["http://cs231n.github.io/", "https://127.0.0.1/x", "https://localhost/x", "https://printer.local/",
     "https://user:pw@example.edu/", "https://example.edu:8443/"],
)  # fmt: skip
def test_supplements_only_from_public_https_pages(url: str) -> None:
    with pytest.raises(external.FetchError):
        external.check_url(url)


def test_supplement_pages_are_fetched_once_a_week(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, _ = _course_with_library(conn, tmp_path)
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    calls: list[str] = []

    def transport(url: str) -> tuple[str, bytes]:
        calls.append(url)
        if "missing" in url:
            raise OSError("HTTP 404")
        return "text/html; charset=utf-8", f"<title>Notes</title><p>{'Convolution. ' * 30}</p>".encode()

    sups = [{"course": "CS231n", "url": "https://cs231n.example.io/conv", "why": ""},
            {"course": "CS231n", "url": "https://cs231n.example.io/missing", "why": ""}]  # fmt: skip
    ids = external.fetch(conn, course, sups, transport, now=NOW)
    assert len(ids) == 1 and "Convolution" in batches.external_text(Path(course["dir"]), ids[0])
    assert conn.execute("SELECT status FROM external_source WHERE url LIKE '%missing'").fetchone()[0] == "failed"
    assert external.fetch(conn, course, sups[:1], transport, now=NOW + timedelta(days=2)) == ids
    assert calls.count("https://cs231n.example.io/conv") == 1  # reused within a week


def test_canvas_course_start_is_stored_in_utc(conn: sqlite3.Connection, tmp_path: Path) -> None:
    client = FakeClient()
    client.list_courses = lambda: [  # type: ignore[method-assign]
        {"id": 11, "name": "Intro", "course_code": "CS101", "start_at": "2026-09-01T00:00:00-06:00",
         "term": {"name": "2026 Fall", "start_at": "2026-08-25T00:00:00Z"}}
    ]  # fmt: skip
    sync_all(conn, client, tmp_path / "ws", "ask")  # type: ignore[arg-type]
    assert conn.execute("SELECT start_at FROM course").fetchone()[0] == "2026-09-01T06:00:00Z"


def test_learning_settings_can_be_switched(client: TestClient) -> None:
    r = client.patch("/api/settings", json={"learning.run_code": False, "learning.external": False}, headers=H)
    assert r.status_code == 200, r.text
    learning = r.json()["learning"]
    assert learning["run_code"] is False and learning["external"] is False and "python" in learning["runtimes"]


# ------------------------------------------------------------------ course window


def test_course_chat_answers_opens_slides_and_queues_practice(
    client: TestClient, ctx: services.Context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = ctx.connect()
    course_id, changed = _course_with_library(conn, tmp_path)
    batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), FakeCoach())
    slide = conn.execute("SELECT id FROM course_file WHERE title = 'Lecture 1.pdf'").fetchone()[0]
    # Without Main every PDF is filed as slides for now (REQUIREMENTS §4.9).
    assert slide in [s["id"] for s in client.get(f"/api/courses/{course_id}/slides", headers=H).json()]
    fake = FakeCoach()
    fake.course_reply = {
        "reply": "See the merge step.",
        "open_slides": [slide, 99999],  # an id that is not a slide of this course is ignored
        "learn": {"wanted": True, "focus": "fill-in questions on merge sort"},
    }
    seen: list[str] = []
    real = fake.complete

    def spy(prompt: str, schema: dict[str, Any] | None = None) -> Any:
        seen.append(prompt)
        return real(prompt, schema)

    fake.complete = spy  # type: ignore[method-assign]
    ctx.backend_factory = lambda cfg, scratch: fake
    r = client.post(f"/api/courses/{course_id}/chat", json={"text": "What does merge sort do?"}, headers=H)
    assert r.status_code == 202
    msgs = client.get(f"/api/courses/{course_id}/chat", headers=H).json()
    assert [(m["speaker"], m["kind"], m["status"]) for m in msgs] == [
        ("user", "message", "done"),
        ("coach", "message", "done"),
        ("coach", "open_slides", "done"),
        ("coach", "learning", "done"),
    ]
    assert msgs[1]["body"] == "See the merge step." and msgs[2]["slides"] == [{"id": slide, "title": "Lecture 1.pdf"}]
    batch = conn.execute("SELECT * FROM learning_batch WHERE status = 'pending'").fetchone()
    assert batch["reason"] == "user" and batch["focus"] == "fill-in questions on merge sort"
    prompt = seen[-1]
    assert "Merge sort" in prompt and f"{slide}: Lecture 1.pdf" in prompt  # related points and the slide list
    assert "Student: What does merge sort do?" in prompt
    assert "The slide the student has open" not in prompt

    # "This slide" is the one open next to the chat, even when no word of the question matches it.
    from linja.library import sync as library_sync

    real_text = library_sync.text_of
    monkeypatch.setattr(
        library_sync, "text_of", lambda d, fid: "Merging two sorted halves." if fid == slide else real_text(d, fid)
    )
    client.post(f"/api/courses/{course_id}/chat", json={"text": "这一页在讲什么？", "slide_id": slide}, headers=H)
    prompt = seen[-1]
    assert "The slide the student has open: Lecture 1.pdf" in prompt and "Merging two sorted halves." in prompt
    assert prompt.index("The slide the student has open") < prompt.index("Related knowledge points")
    client.post(f"/api/courses/{course_id}/chat", json={"text": "这一页呢？", "slide_id": 99999}, headers=H)
    assert "The slide the student has open" not in seen[-1]  # not a slide of this course


def test_course_chat_failure_is_shown(client: TestClient, ctx: services.Context, tmp_path: Path) -> None:
    conn = ctx.connect()
    course_id, _ = _course_with_library(conn, tmp_path)

    class Broken(FakeCoach):
        def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> Any:
            raise RuntimeError("offline")

    ctx.backend_factory = lambda cfg, scratch: Broken()
    client.post(f"/api/courses/{course_id}/chat", json={"text": "hi"}, headers=H)
    last = client.get(f"/api/courses/{course_id}/chat", headers=H).json()[-1]
    assert last["status"] == "failed" and "offline" in last["body"]
    assert client.post("/api/courses/999/chat", json={"text": "hi"}, headers=H).status_code == 404


def test_retrieval_matches_english_and_chinese() -> None:
    from linja.learning import retrieve

    assert {"merge", "sort"} <= retrieve.terms("How does Merge Sort work?")
    assert "归并" in retrieve.terms("归并排序怎么做") and "the" not in retrieve.terms("the")


@pytest.mark.parametrize(
    ("title", "exam"),
    [
        ("Final Project Milestone: Interview Question Proposal", False),  # seen on a real course
        ("Final Exam", True),
        ("Midterm", True),
        ("Midterm 2 (in class)", True),
        ("Midterm Project Report", False),
        ("Exam 1", True),
        ("期末考试", True),
        ("期末项目报告", False),
        ("Homework 3", False),
    ],
)
def test_exam_like_assignment_titles(title: str, exam: bool) -> None:
    assert bool(practice.EXAM_TITLE.search(title)) is exam


@pytest.mark.parametrize(
    ("title", "source", "exam"),
    [
        ("期中项目展示（第二场）", "main", False),  # 2026-11-20: Main read it from a syllabus
        ("Final Presentation", "main", False),
        ("Midterm Project Report", "main", False),
        ("Midterm", "main", True),
        ("Final Exam (project-based)", "main", True),  # says exam: kept
        ("Quiz 3", "main", True),
        ("期中考试", "main", True),
        ("期中项目展示", "user", True),  # the student's own entries are always kept
    ],
)
def test_main_does_not_turn_coursework_into_exams(title: str, source: str, exam: bool) -> None:
    assert practice.counts_as_exam(title, source) is exam


def test_coursework_from_main_is_neither_stored_nor_shown(conn: sqlite3.Connection, tmp_path: Path) -> None:
    from datetime import UTC, datetime

    course_id, _ = _course_with_library(conn, tmp_path)
    assert batches.add_exam(conn, course_id, "期中项目展示", "2099-01-05", "main") is None
    assert batches.add_exam(conn, course_id, "期中考试", "2099-01-06", "main") is not None
    # An entry saved before this rule existed no longer shows up either.
    conn.execute(
        "INSERT INTO course_exam (course_id, title, at, source, created_at) VALUES (?, 'Final Presentation', "
        "'2099-01-07T09:00:00Z', 'main', 'x')",
        (course_id,),
    )
    shown = practice.upcoming_exams(conn, datetime(2098, 12, 30, tzinfo=UTC), course_id, days=30)
    assert [e["title"] for e in shown] == ["期中考试"]


def test_each_lecture_has_bounded_points_and_questions(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """REQUIREMENTS §4.10 每一讲都出题 (owner, 2026-11-21): one file must not take the batch,
    and asking again and again never piles questions onto the same point."""
    course_id, changed = _course_with_library(conn, tmp_path)
    many = [
        {"chapter": "Sorting", "title": f"Point {i}", "body": "x", "importance": 3 if i < 3 else 1, "source": "x"}
        for i in range(10)
    ]
    chat = FakeCoach(points=many)
    batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), chat)
    per_file = [r[0] for r in conn.execute("SELECT COUNT(*) FROM knowledge_point GROUP BY source_file_id")]
    assert per_file and max(per_file) == len(many), "no fixed number: every point the material teaches"
    params.set_value(conn, "points.per_file", 4, "user")  # a number only when someone sets one
    conn.execute("DELETE FROM question")
    conn.execute("DELETE FROM knowledge_point")
    conn.execute("UPDATE course_file SET learned_hash = NULL")
    batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), chat)
    per_file = [r[0] for r in conn.execute("SELECT COUNT(*) FROM knowledge_point GROUP BY source_file_id")]
    assert per_file and max(per_file) <= 4
    kept = {r[0] for r in conn.execute("SELECT title FROM knowledge_point")}
    assert {"Point 0", "Point 1", "Point 2"} <= kept  # the most important survive the cap
    for _ in range(3):  # automatic batches never pile up past the caps
        conn.execute("UPDATE course_file SET learned_hash = NULL")
        batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), chat)
    worst = max(
        r[0] for r in conn.execute("SELECT COUNT(*) FROM question WHERE retired = 0 GROUP BY knowledge_point_id")
    )
    assert worst <= batches.MAX_QUESTIONS_PER_POINT
    per_file = max(
        r[0]
        for r in conn.execute(
            "SELECT COUNT(*) FROM question q JOIN knowledge_point k ON k.id = q.knowledge_point_id "
            "WHERE q.retired = 0 GROUP BY k.source_file_id"
        )
    )
    assert per_file <= batches.MAX_QUESTIONS_PER_FILE
    # The student asks for more: that batch may go past the caps, a few per point, and
    # what it adds is never retired.
    before = conn.execute("SELECT COUNT(*) FROM question WHERE retired = 0").fetchone()[0]
    asked = batches.request(conn, course_id, "user", [])
    batches.run_batch(conn, asked, chat)
    added = [
        r[0]
        for r in conn.execute("SELECT COUNT(*) FROM question WHERE batch_id = ? GROUP BY knowledge_point_id", (asked,))
    ]
    assert added and max(added) <= batches.ASKED_PER_POINT
    batches.retire_extra_questions(conn, course_id)
    assert conn.execute("SELECT COUNT(*) FROM question WHERE batch_id = ? AND retired = 1", (asked,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM question WHERE retired = 0").fetchone()[0] > before
    # Only slides are learned from: nothing from the syllabus or other resources.
    sources = {
        r[0]
        for r in conn.execute(
            "SELECT f.category FROM knowledge_point kp JOIN course_file f ON f.id = kp.source_file_id"
        )
    }
    assert sources <= batches.LEARN_CATEGORIES


def test_extra_questions_retire_but_open_mistakes_stay(conn: sqlite3.Connection, tmp_path: Path) -> None:
    course_id, changed = _course_with_library(conn, tmp_path)
    batches.run_batch(conn, batches.request(conn, course_id, "materials_changed", changed), FakeCoach())
    point = conn.execute("SELECT id FROM knowledge_point WHERE title = 'Merge sort'").fetchone()[0]

    def add(pid: int, stem: str) -> int:
        return int(
            conn.execute(
                "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, created_at) "
                "VALUES (?, ?, 'fill', ?, 'x', 'x')",
                (course_id, pid, stem),
            ).lastrowid
        )

    extra = [add(point, f"Extra {i} ____") for i in range(6)]
    conn.execute(
        "INSERT INTO review_item (question_id, stage, due_at, streak, graduated, cause, analysis, updated_at) "
        "VALUES (?, 0, '2099-01-01T00:00:00Z', 0, 0, 'misconception', '', 'x')",
        (extra[-1],),
    )
    # A point taken from a file that is not slides (sorted before the 2026-11-21 rules).
    other_file = conn.execute("SELECT id FROM course_file WHERE kind = 'file' LIMIT 1").fetchone()[0]
    conn.execute("UPDATE course_file SET category = 'other' WHERE id = ?", (other_file,))
    admin = int(
        conn.execute(
            "INSERT INTO knowledge_point (course_id, chapter, title, body, importance, source_file_id, source_hint, "
            "created_at, updated_at) VALUES (?, 'Admin', 'Grading', 'x', 1, ?, '', 'x', 'x')",
            (course_id, other_file),
        ).lastrowid
    )
    admin_q = add(admin, "Grading weight ____")

    assert batches.retire_extra_questions(conn, course_id) > 0
    active = {
        r[0] for r in conn.execute("SELECT id FROM question WHERE knowledge_point_id = ? AND retired = 0", (point,))
    }
    assert len(active) == batches.MAX_QUESTIONS_PER_POINT
    assert extra[-1] in active  # still in the open mistake book
    assert conn.execute("SELECT retired FROM question WHERE id = ?", (admin_q,)).fetchone()[0] == 1
    assert batches.retire_extra_questions(conn, course_id) == 0
