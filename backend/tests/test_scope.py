"""A course of one's own is cut as the student wants it (REQUIREMENTS §4.15 先有索引、学什么拆什么;
owner, 2026-11-28: the numbers are only defaults, an index first, cut what the student wants, talk
with them)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from linja import services
from linja.backends import ChatResult
from linja.learning import batches
from linja.selfcourse import lessons, plan, scan, scope
from tests.conftest import H
from tests.test_structure import CHAPTERS, _course_with, chapter_book


def _book(conn: sqlite3.Connection, tmp_path: Path) -> tuple[int, int]:
    cid, mats, _ = _course_with(conn, tmp_path, "Parallel")
    chapter_book(mats / "book.pdf", CHAPTERS, 300)
    scan(conn, cid)
    fid = conn.execute("SELECT id FROM course_file WHERE course_id = ?", (cid,)).fetchone()[0]
    return cid, int(fid)


def _units(conn: sqlite3.Connection, cid: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT u.*, MIN(p.page_from) AS first, MAX(p.page_to) AS last FROM learning_unit u "
        "JOIN unit_part p ON p.unit_id = u.id WHERE u.course_id = ? GROUP BY u.id ORDER BY u.position",
        (cid,),
    ).fetchall()


def test_it_starts_with_the_first_chapter_and_asks_what_else(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, _ = _book(conn, tmp_path)
    how = lessons.plan(conn, cid, None, "English")
    units = _units(conn, cid)
    assert units and {(u["first"] >= 1 and u["last"] <= 100) for u in units} == {True}, "chapter 1 only"
    assert how["scope"] == {"parts": 1, "started": True}
    talk = plan.state(conn, cid)["talk"]
    assert [x["kind"] for x in talk] == ["opening"]
    assert all(t in talk[0]["text"] for t, _ in CHAPTERS), "the index, made by the program (no model call)"
    lessons.plan(conn, cid, None, "English", asked=True)
    assert len(plan.state(conn, cid)["talk"]) == 1, "said once"
    index = scope.index(conn, cid)[0]["chapters"]
    assert [c["in_scope"] for c in index] == [True, False, False]
    assert [c["from"] for c in index] == [1, 101, 201] and index[1]["minutes"] >= 190


def test_more_chapters_are_cut_without_touching_the_lessons_there(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, fid = _book(conn, tmp_path)
    lessons.plan(conn, cid, None, "English")
    first = [u["id"] for u in _units(conn, cid)]
    conn.execute("UPDATE learning_unit SET done_at = 't' WHERE id = ?", (first[0],))
    assert scope.replace(conn, cid, [scope.Part(fid, 1, 100), scope.Part(fid, 101, 200, "deep")], "user") == []
    how = lessons.plan(conn, cid, None, "English")
    units = _units(conn, cid)
    assert [u["id"] for u in units][: len(first)] == first, "the lessons there stay, in their order"
    deep = [u for u in units if u["first"] >= 101]
    assert deep and all(u["weight"] == "core" and u["minutes"] <= 42 for u in deep), "taught in detail: shorter, key"
    assert how["new"] == len(deep) and how["removed"] == 0
    # Chapter 1 dropped: its lessons not studied go, the finished one stays.
    scope.replace(conn, cid, [scope.Part(fid, 101, 200, "deep")], "user")
    how = lessons.plan(conn, cid, None, "English")
    left = [u["id"] for u in _units(conn, cid) if u["last"] <= 100]
    assert left == [first[0]] and how["removed"] == len(first) - 1 and how["new"] == 0


def test_the_course_limit_holds_and_says_so(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, fid = _book(conn, tmp_path)
    scope.set_settings(conn, cid, {"max_lessons": 4})
    lessons.plan(conn, cid, None, "English")
    assert len(_units(conn, cid)) <= 4
    scope.replace(conn, cid, [scope.Part(fid, 1, 300)], "user")
    how = lessons.plan(conn, cid, None, "English", asked=True)
    assert len(_units(conn, cid)) == 4 and how["most"] == 4
    have = len(_units(conn, cid))
    scope.replace(conn, cid, [scope.Part(fid, 1, 300), scope.Part(fid, 0, 0)], "user")  # a part given twice
    assert len(_units(conn, cid)) == have


def test_the_courses_own_requirements_win_over_the_defaults(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, _ = _book(conn, tmp_path)
    now, problems = scope.set_settings(conn, cid, {"lesson_minutes": 25, "questions_per_lesson": 500})
    assert now["lesson_minutes"] == 25 and problems == ["questions_per_lesson: 500 is not between 5 and 100"]
    lessons.plan(conn, cid, None, "English")
    assert all(u["minutes"] <= 35 for u in _units(conn, cid)), "25-minute lessons"
    scope.set_settings(conn, cid, {"questions_per_lesson": 12, "notes": "lots of code exercises"})
    assert batches.caps(conn, cid)[1] == 12
    assert "lots of code exercises" in batches.wishes(conn, cid)
    scope.set_settings(conn, cid, {"lesson_minutes": 0})
    assert scope.lesson_minutes(conn, cid) == 40, "0 goes back to the default"


class Talk:
    """The Coach in the plan conversation, answering with a prepared scope and settings."""

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        self.prompts.append(prompt)
        a = {"done": True, "reply": "Okay.", "plan": {"goal": "MPI", "materials": {}}} | self.answer
        return ChatResult(json.dumps(a), a)


def test_the_student_says_what_to_learn_and_the_coach_sets_it(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, fid = _book(conn, tmp_path)
    lessons.plan(conn, cid, None, "English")
    coach = Talk(
        {
            "scope": {
                "change": True,
                "parts": [
                    {"file": f"f{fid}", "from": 101, "to": 200, "depth": "deep"},
                    {"file": "f999", "from": 1, "to": 2, "depth": "normal"},
                ],
            },
            "settings": {
                "change": True,
                "lesson_minutes": 30,
                "max_lessons": 0,
                "questions_per_lesson": 0,
                "notes": "explain with examples",
            },
        }
    )
    got = plan.say(conn, cid, "Focus on memory in detail, 30-minute lessons, skip chapter 1", coach, "English")
    assert "[in scope, normal]" in coach.prompts[0] and "Chapter 2 Memory" in coach.prompts[0], (
        "the Coach sees the index"
    )
    assert got["scope"] and got["recut"] and "no file 999" in got["reply"], "what could not be done is said"
    assert [(r["page_from"], r["depth"]) for r in scope.rows(conn, cid)] == [(101, "deep")]
    assert scope.settings(conn, cid)["notes"] == "explain with examples"
    lessons.plan(conn, cid, None, "English", asked=got["recut"])
    assert {u["first"] >= 101 and u["last"] <= 200 for u in _units(conn, cid)} == {True}


def test_ticking_chapters_in_the_index(client: TestClient, ctx: services.Context) -> None:
    from linja.selfcourse import folders
    from linja.selfcourse import service as self_service

    conn = ctx.connect()
    made = self_service.new_course(ctx, conn, "Parallel")
    row = conn.execute("SELECT * FROM course WHERE id = ?", (made["id"],)).fetchone()
    chapter_book(folders(row)["materials"] / "book.pdf", CHAPTERS, 300)
    self_service.refresh(ctx, int(made["id"]))
    shown = client.get(f"/api/self-courses/{made['id']}", headers=H).json()
    chapters = shown["index"][0]["chapters"]
    assert [c["in_scope"] for c in chapters] == [True, False, False] and shown["study"]["lesson_minutes"] == 0
    fid = shown["index"][0]["file_id"]
    r = client.put(
        f"/api/self-courses/{made['id']}/scope",
        json={
            "parts": [
                {"file_id": fid, "from": 1, "to": 100},
                {"file_id": fid, "from": 201, "to": 300, "depth": "light"},
            ]
        },
        headers=H,
    )
    assert r.status_code == 200 and r.json()["problems"] == []
    chapters = client.get(f"/api/self-courses/{made['id']}", headers=H).json()["index"][0]["chapters"]
    assert [(c["in_scope"], c["depth"]) for c in chapters] == [(True, "normal"), (False, "normal"), (True, "light")]
    lasts = [u["last"] for u in _units(conn, int(made["id"])) if u["last"]]  # the book's lessons
    assert max(lasts) == 300 and not [x for x in lasts if 100 < x <= 200], "chapter 3 cut in the background, 2 not"


def test_a_course_cut_before_keeps_its_lessons(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, _ = _book(conn, tmp_path)
    old = lessons.by_rules(lessons.materials(conn, cid), 40)
    lessons.store(conn, cid, old, [], "cut")  # as cut before scopes existed
    ids = [u["id"] for u in _units(conn, cid)]
    how = lessons.plan(conn, cid, None, "English")
    assert [u["id"] for u in _units(conn, cid)] == ids and how["new"] == 0
    assert [r["chosen_by"] for r in scope.rows(conn, cid)] == ["coach"]


def test_the_opening_of_a_course_cut_before_does_not_say_it_just_started(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    cid, _ = _book(conn, tmp_path)
    lessons.store(conn, cid, lessons.by_rules(lessons.materials(conn, cid), 40), [], "cut")
    lessons.plan(conn, cid, None, "English")
    text = plan.state(conn, cid)["talk"][0]["text"]
    assert "Chapter 2 Memory" in text and "So that you can start now" not in text
