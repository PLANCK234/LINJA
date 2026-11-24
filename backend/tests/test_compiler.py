"""The prompt compiler (ARCHITECTURE 9.1, owner 2026-11-23): soft decisions by prompts with
fixed-format answers, hard facts in the database, rules when the model fails. Fictional data."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import prompts
from linja.backends import BackendError, ChatResult
from linja.core import db
from linja.learning import compiler, units
from tests.conftest import H
from tests.test_units import _course, _file


class Scripted:
    """A ChatBackend that answers from a function of the prompt and records the prompts."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        self.prompts.append(prompt)
        out = self.answer(prompt, schema) if callable(self.answer) else self.answer
        if isinstance(out, Exception):
            raise out
        return ChatResult(
            text=out if isinstance(out, str) else json.dumps(out), data=None if isinstance(out, str) else out
        )


@pytest.fixture()
def conn(tmp_path: Path) -> sqlite3.Connection:
    return db.connect(tmp_path / "t.db")


def test_the_similarity_search_finds_the_subject() -> None:
    assert prompts.subject_candidates("Quantum programming: qubits, gates and circuits", 1)[0][0] == "quantum_computing"
    assert prompts.subject_candidates("人口、迁移与婚姻 population migration", 1)[0][0] == "sociology"
    assert prompts.subject_candidates("Probabilistic graphical models and Bayesian inference", 1)[0][0] == (
        "probability_statistics"
    )
    ids = {s["id"] for s in prompts.subjects()}
    assert len(ids) == len(prompts.subjects()) >= 110  # unique ids, a broad library


@pytest.mark.parametrize(
    ("course", "subject"),
    [
        ("Physical Education: Wushu", "sports_physical_education"),
        ("Academic English for University Studies", "english_academic"),
        ("Introduction to Artificial Intelligence", "artificial_intelligence"),
        ("Introduction to Modern Social Theories", "social_theory"),
        ("Cybersecurity and cryptography", "cybersecurity"),
        ("Nursing care of adults", "nursing"),
        ("Civil engineering: reinforced concrete", "civil_engineering"),
        ("Principles of accounting", "accounting"),
        ("思想政治 马克思主义基本原理", "ideological_political"),
        ("日语", "foreign_language_asian"),
        ("书法", "arts_design"),
        ("Introduction to Computer Science", "programming"),
        ("Public health epidemiology", "public_health"),
    ],
)
def test_the_library_covers_university_courses(course: str, subject: str) -> None:
    assert prompts.subject_candidates(course, 1)[0][0] == subject


def test_every_subject_is_complete_and_in_an_area() -> None:
    for s in prompts.subjects():
        assert s["area"] in prompts.areas()
        for name in ("en", "zh", "keywords", "distill", "questions", "pitfalls"):
            assert s[name].strip(), (s["id"], name)
        assert len(s["distill"]) > 50 and len(s["questions"]) > 50, s["id"]


def test_a_course_that_matches_nothing_gets_no_subject(conn, tmp_path) -> None:
    """It used to become calculus, the first of the list (2026-11-24)."""
    assert prompts.subject_candidates("1428 zzz") == []
    cid = _course(conn, tmp_path, "1428 1428")
    view = compiler.ensure_subject(conn, cid, lambda: Scripted(BackendError("quota")))
    assert view == {"subject": None, "secondary": [], "by": None}
    # Main may choose any subject of the library, also one the search did not find.
    main = Scripted(lambda p, s: {"subject": "astronomy", "secondary": [], "reason": "telescopes"})
    assert compiler.ensure_subject(conn, cid, lambda: main)["subject"] == "astronomy"
    assert "All other subjects" in main.prompts[0] and "astronomy: Astronomy" in main.prompts[0]


def test_an_unknown_subject_from_main_is_not_taken(conn, tmp_path) -> None:
    cid = _course(conn, tmp_path, "QC1000 Quantum Programming")
    main = Scripted(lambda p, s: {"subject": "alchemy", "secondary": [], "reason": ""})
    view = compiler.ensure_subject(conn, cid, lambda: main)
    assert view["subject"] == "quantum_computing" and view["by"] == "similarity"


def test_main_picks_among_the_candidates_and_the_student_has_the_last_word(conn, tmp_path) -> None:
    cid = _course(conn, tmp_path, "QC1000 Quantum Programming")
    main = Scripted(
        lambda p, s: {
            "subject": s["properties"]["subject"]["enum"][0],
            "secondary": ["programming"],
            "reason": "qubits",
        }
    )
    view = compiler.ensure_subject(conn, cid, lambda: main)
    assert view == {"subject": "quantum_computing", "secondary": ["programming"], "by": "main"}
    assert "Candidates (id: name)" in main.prompts[0] and "quantum_computing" in main.prompts[0]

    compiler.set_subject(conn, cid, "physics", [])
    assert compiler.ensure_subject(conn, cid, lambda: main, force=True)["subject"] == "physics"  # kept
    with pytest.raises(ValueError):
        compiler.set_subject(conn, cid, "astrology", [])


def test_without_a_model_the_search_decides(conn, tmp_path) -> None:
    cid = _course(conn, tmp_path, "SOC1000 Population and Migration")
    view = compiler.ensure_subject(conn, cid, lambda: Scripted(BackendError("quota")))
    assert view["subject"] == "sociology" and view["by"] == "similarity"


def test_the_subject_guidance_reaches_the_coach_prompt() -> None:
    guide = prompts.subject_guidance("questions", "quantum_computing", ["programming"])
    task = prompts.coach("questions", subject=guide, language="English", friction="")
    assert "Subject of this course: Quantum Computing" in task and "measurement probabilities" in task
    assert task.index("Subject of this course") < task.index("Task: write practice questions")
    assert prompts.subject_guidance("points", None) == ""


def test_main_orders_the_material_and_the_units_follow(conn, tmp_path) -> None:
    cid = _course(conn, tmp_path)
    notes = _file(conn, cid, "Course-Notes.pdf")
    w2 = _file(conn, cid, "Graphs-and-trees.pdf")  # no week in the name: only Main can tell
    w1 = _file(conn, cid, "Sorting.pdf")
    lab = _file(conn, cid, "lab_sort.py", category="other")
    syl = _file(conn, cid, "Syllabus.pdf", category="syllabus")
    roles = {
        notes: ("course_notes", 0, 2),
        w1: ("lecture", 1, 3),
        lab: ("lab", 1, 4),
        w2: ("lecture", 2, 5),
        syl: ("admin", 0, 1),
    }

    def answer(prompt: str, schema: Any) -> dict[str, Any]:
        return {"items": [{"key": str(k), "role": r, "lecture": n, "order": o} for k, (r, n, o) in roles.items()]}

    assert compiler.organize(conn, cid, lambda: Scripted(answer)) == "main"
    order = [
        r[0] for r in conn.execute("SELECT title FROM course_file WHERE course_id = ? ORDER BY learn_order", (cid,))
    ]
    assert order == ["Syllabus.pdf", "Course-Notes.pdf", "Sorting.pdf", "lab_sort.py", "Graphs-and-trees.pdf"]
    titles = [u["title"] for u in units.listing(conn, cid)["units"]]
    assert titles[:2] == ["第 1 讲 · Sorting", "第 2 讲 · Graphs trees"]

    # Without a model the rules order things, and nothing is left without a place.
    assert compiler.organize(conn, cid, lambda: Scripted(BackendError("offline"))) == "rules"
    assert conn.execute("SELECT COUNT(*) FROM course_file WHERE learn_order IS NULL").fetchone()[0] == 0


def test_the_coach_describes_labs_once(conn, tmp_path) -> None:
    cid = _course(conn, tmp_path)
    readme = _file(conn, cid, "README.md", category="other")
    code = _file(conn, cid, "sort.py", category="other")
    conn.execute("UPDATE course_file SET location = 'Lab1', material_role = 'lab' WHERE id IN (?, ?)", (readme, code))
    coach = Scripted("**Goal**: implement merge sort.")
    assert compiler.write_lab_briefs(conn, cid, coach, "English") == 1
    assert compiler.write_lab_briefs(conn, cid, coach, "English") == 0  # already described
    assert "Lab folder" in coach.prompts[0] and "README" in coach.prompts[0]
    assert compiler.lab_briefs(conn, cid)[0]["folder"] == "Lab1"


def test_subject_api(client: TestClient, ctx) -> None:
    conn = ctx.connect()
    cid = _course(conn, Path(ctx.data_dir))
    listed = client.get("/api/subjects", headers=H).json()
    assert any(s["id"] == "algorithms" and s["zh"] and s["area_en"] == "Computing and AI" for s in listed)
    r = client.patch(
        f"/api/courses/{cid}/subject", json={"subject": "algorithms", "secondary": ["programming"]}, headers=H
    )
    assert r.status_code == 200 and r.json() == {"subject": "algorithms", "secondary": ["programming"], "by": "user"}
    assert client.patch(f"/api/courses/{cid}/subject", json={"subject": "nope"}, headers=H).status_code == 422
    assert client.get("/api/courses/9999/subject", headers=H).status_code == 404
    assert client.get(f"/api/courses/{cid}/labs", headers=H).json() == []
