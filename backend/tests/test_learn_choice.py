"""Which courses get organised is asked, not assumed; an assignment's own material is organised for it
(REQUIREMENTS §4.10.3, owner 2026-11-27)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from linja import services
from linja.learning import batches
from tests.conftest import make_course


def test_the_courses_page_asks_with_nothing_ticked(conn: sqlite3.Connection, tmp_path: Path) -> None:
    a = make_course(conn, tmp_path, "11")
    b = make_course(conn, tmp_path, "12")
    asked = [c["id"] for c in services.learn_choice(conn)["ask"]]
    assert sorted(asked) == sorted([a["id"], b["id"]])
    bid = batches.request(conn, int(a["id"]), "materials_changed", [])
    assert batches.next_pending(conn) is None, "nothing is organised before the student chooses"
    services.choose_learning(conn, [int(a["id"])], asked)
    assert services.learn_choice(conn)["ask"] == [], "asked once"
    got = batches.next_pending(conn)
    assert got is not None and got["course_id"] == a["id"] and got["id"] == bid
    batches.request(conn, int(b["id"]), "materials_changed", [])
    conn.execute("UPDATE learning_batch SET status = 'done' WHERE course_id = ?", (a["id"],))
    assert batches.next_pending(conn) is None, "the course left out stays as it is"
    services.request_learning(conn, int(b["id"]))  # right-click: organise this one after all
    assert batches.next_pending(conn)["course_id"] == b["id"]


def test_an_assignment_gets_the_material_it_needs_and_says_so(conn: sqlite3.Connection, tmp_path: Path) -> None:
    from tests.conftest import make_assignment

    course = make_course(conn, tmp_path, "21")
    aid = make_assignment(conn, course)
    conn.execute(
        "INSERT INTO course_file (course_id, kind, external_id, title, category, classified_by, path, created_at, "
        "updated_at) VALUES (?, 'file', 'f1', 'Lecture 4.pdf', 'slides', 'rule', ?, 't', 't')",
        (course["id"], str(tmp_path / "l4.pdf")),
    )
    fid = conn.execute("SELECT id FROM course_file WHERE external_id = 'f1'").fetchone()[0]
    services._on_materials(conn)(aid, [fid])
    batch = batches.next_pending(conn)
    assert batch is not None and batch["reason"] == "assignment_distilled"
    said = conn.execute("SELECT body FROM course_chat WHERE course_id = ?", (course["id"],)).fetchone()[0]
    assert "Lecture 4.pdf" in said
