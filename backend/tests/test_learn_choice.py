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


def test_the_choice_can_be_changed_and_organising_stopped(conn: sqlite3.Connection, tmp_path: Path) -> None:
    a = make_course(conn, tmp_path, "31")
    services.choose_learning(conn, [int(a["id"])], [int(a["id"])])
    listed = {c["id"]: c for c in services.learn_choice(conn)["courses"]}
    assert listed[a["id"]]["learn"] == 1 and listed[a["id"]]["working"] is True
    conn.execute("UPDATE learning_batch SET status = 'running' WHERE course_id = ?", (a["id"],))
    services.request_learning(conn, int(a["id"]))  # one more waiting behind it
    services.stop_learning(conn, int(a["id"]))
    rows = conn.execute("SELECT id, status, error FROM learning_batch WHERE course_id = ?", (a["id"],)).fetchall()
    assert {(r["status"], r["error"]) for r in rows} == {("running", batches.STOPPED), ("partial", batches.STOPPED)}, (
        "the waiting one ends now; the running one ends after its piece"
    )
    assert batches.stopped(conn, int(rows[0]["id"])) or batches.stopped(conn, int(rows[1]["id"]))
    assert batches.next_pending(conn) is None
    assert services.learn_choice(conn)["courses"][0]["learn"] == 0
    batches.request(conn, int(a["id"]), "assignment_distilled", [])
    assert batches.next_pending(conn) is None, "stopped means stopped, also for an assignment's material"


def test_unticking_a_course_stops_it(conn: sqlite3.Connection, tmp_path: Path) -> None:
    a = make_course(conn, tmp_path, "41")
    services.choose_learning(conn, [int(a["id"])], [int(a["id"])])
    services.choose_learning(conn, [], [int(a["id"])])
    assert batches.next_pending(conn) is None


def test_a_batch_waiting_for_a_course_not_chosen_is_not_shown_as_working(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    a = make_course(conn, tmp_path, "51")
    batches.request(conn, int(a["id"]), "materials_changed", [])
    assert services.learn_choice(conn)["courses"][0]["working"] is False
    services.choose_learning(conn, [int(a["id"])], [int(a["id"])])
    assert services.learn_choice(conn)["courses"][0]["working"] is True
