"""Learning units (REQUIREMENTS §4.10.0, owner 2026-11-23): Main proposes, the student edits;
the student's file categories stay. Fictional course and file names only."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from linja.core import db
from linja.learning import units
from tests.conftest import H


def _pdf(path: Path, pages: int, outline: list[tuple[str, int]] | None = None) -> Path:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    for title, page in outline or []:
        w.add_outline_item(title=title, page_number=page - 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        w.write(f)
    return path


def _course(conn: sqlite3.Connection, tmp_path: Path, code: str = "DEMO2020 (L01)") -> int:
    cur = conn.execute(
        "INSERT INTO course (source, external_id, name, code, dir) VALUES ('canvas', ?, 'Demo Course', ?, ?)",
        (code, code, str(tmp_path / "course")),
    )
    return int(cur.lastrowid or 0)


def _file(
    conn: sqlite3.Connection,
    course_id: int,
    title: str,
    path: Path | None = None,
    category: str = "slides",
    updated: str = "2026-09-01T00:00:00Z",
) -> int:
    cur = conn.execute(
        "INSERT INTO course_file (course_id, kind, external_id, title, category, classified_by, path, "
        "remote_updated_at, created_at, updated_at) VALUES (?, 'file', ?, ?, ?, 'rule', ?, ?, 'x', 'x')",
        (course_id, title, title, category, str(path) if path else None, updated),
    )
    return int(cur.lastrowid or 0)


def _point(
    conn: sqlite3.Connection, course_id: int, title: str, file_id: int | None, hint: str = "", chapter: str = ""
) -> int:
    cur = conn.execute(
        "INSERT INTO knowledge_point (course_id, chapter, title, body, source_file_id, source_hint, created_at, "
        "updated_at) VALUES (?, ?, ?, 'body', ?, ?, 'x', 'x')",
        (course_id, chapter, title, file_id, hint),
    )
    return int(cur.lastrowid or 0)


@pytest.fixture()
def conn(tmp_path: Path) -> sqlite3.Connection:
    return db.connect(tmp_path / "t.db")


def test_names_say_which_lecture_and_which_version() -> None:
    assert units.lecture_number("Week3-2020-slides.pdf") == 3
    assert units.lecture_number("DEMO2020_week01_lecture_teaching.pdf") == 1
    assert units.lecture_number("2_basics.pdf") == 2
    assert units.lecture_number("第 4 讲 递归.pdf") == 4
    assert units.lecture_number("Deep Learning II.pptx") is None
    assert units.version_stem("Notes-Part1-v0908.pdf") == units.version_stem("Notes-Part1-v0901.pdf")
    assert units.version_stem("Week9-Slides-v2(1103).pdf") == units.version_stem("Week9-Slides.pdf")
    assert units.page_of("Surface codes, slide 16 / 100") == 16
    assert units.page_of("1.4 Vector spaces, p. 6") == 6


def test_main_proposes_units_from_the_material(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid = _course(conn, tmp_path)
    _file(conn, cid, "Week1-slides.pdf")
    _file(conn, cid, "Week2-slides.pdf", updated="2026-09-08T00:00:00Z")
    _file(conn, cid, "Week2-slides-v2.pdf", updated="2026-09-10T00:00:00Z")  # the newer version
    _file(conn, cid, "DEMO2020_week03_lecture_preparation.pdf")
    _file(conn, cid, "DEMO2020_week03_lecture_teaching.pdf")
    _file(conn, cid, "Graph Search.pptx")
    _file(conn, cid, "Syllabus.pdf", category="syllabus")  # not material to learn from
    notes = _pdf(tmp_path / "Notes-Part1.pdf", 80, [("Cover", 1), ("Chapter 1 Sets", 3), ("Chapter 2 Logic", 40)])
    _file(conn, cid, "Notes-Part1.pdf", notes)
    deck = _pdf(tmp_path / "Week4-slides.pdf", 70, [(f"Slide {i}", i) for i in range(1, 71)])
    _file(conn, cid, "Week4-slides.pdf", deck)

    proposed = units.propose(conn, cid)
    titles = [u.title for u in proposed]
    assert titles[:4] == ["第 1 周", "第 2 周", "第 3 周", "第 4 周"]
    week2 = proposed[1]
    assert len(week2.parts) == 1  # one version only, the newest
    assert len(proposed[2].parts) == 2  # preparation and teaching are one week
    assert len(proposed[3].parts) == 1 and proposed[3].parts[0].page_from is None  # one lecture: never split
    chapters = [u for u in proposed if u.parts and u.parts[0].page_from is not None]
    assert [(u.title, u.parts[0].page_from, u.parts[0].page_to) for u in chapters] == [
        ("Chapter 1 Sets", 1, 39),  # the two-page cover joins the first chapter
        ("Chapter 2 Logic", 40, 80),
    ]
    assert "Graph Search" in titles and not any("Syllabus" in t for t in titles)


def test_the_students_units_are_kept_when_main_proposes_again(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid = _course(conn, tmp_path)
    w1 = _file(conn, cid, "Week1-slides.pdf")
    _file(conn, cid, "Week2-slides.pdf")
    units.apply_proposal(conn, cid)
    first = units.listing(conn, cid)["units"]
    assert [u["title"] for u in first] == ["第 1 周", "第 2 周"] and not first[0]["edited"]
    units.rename(conn, first[0]["id"], "Sorting basics")
    _file(conn, cid, "Week3-slides.pdf")
    units.apply_proposal(conn, cid)
    again = units.listing(conn, cid)["units"]
    assert again[0]["title"] == "Sorting basics" and again[0]["edited"]
    assert again[0]["parts"][0]["file_id"] == w1
    assert [u["title"] for u in again[1:]] == ["第 2 周", "第 3 周"]  # week 1's file is not proposed twice


def test_points_go_to_the_unit_their_source_is_in(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid = _course(conn, tmp_path)
    notes = _pdf(tmp_path / "Notes-Part1.pdf", 80, [("Chapter 1 Sets", 1), ("Chapter 2 Logic", 40)])
    nid = _file(conn, cid, "Notes-Part1.pdf", notes)
    old = _file(conn, cid, "Week1-slides.pdf", updated="2026-09-01T00:00:00Z")
    _file(conn, cid, "Week1-slides-v2.pdf", updated="2026-09-05T00:00:00Z")
    units.apply_proposal(conn, cid)
    by_title = {u["title"]: u["id"] for u in units.listing(conn, cid)["units"]}
    a = _point(conn, cid, "Sets", nid, "1.2 Subsets, p. 12")
    b = _point(conn, cid, "Logic", nid, "2.1 Implication, p. 55")
    c = _point(conn, cid, "Sorting", old, "slide 3")  # from the older version of week 1
    d = _point(conn, cid, "Hashing", None, chapter="Week1-slides.pdf")  # an older batch: only a chapter
    mapping = units.point_units(conn, cid)
    assert mapping[a] == by_title["Chapter 1 Sets"]
    assert mapping[b] == by_title["Chapter 2 Logic"]
    assert mapping[c] == by_title["第 1 周"] and mapping[d] == by_title["第 1 周"]


def test_units_api_edit_and_practice(client: TestClient, ctx) -> None:
    conn = ctx.connect()
    cid = _course(conn, Path(ctx.data_dir))
    w1 = _file(conn, cid, "Week1-slides.pdf")
    w2 = _file(conn, cid, "Week2-slides.pdf")
    kp = _point(conn, cid, "Merge sort", w1, "slide 2")
    conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, answer, explanation, created_at) "
        "VALUES (?, ?, 'true_false', 'Merge sort is stable.', 'true', '', 'x')",
        (cid, kp),
    )
    listing = client.get(f"/api/courses/{cid}/units", headers=H).json()  # proposed on first open
    u1, u2 = listing["units"]
    assert u1["points"] == 1 and u1["questions"] == 1 and u1["parts"][0]["file_id"] == w1
    assert client.get(f"/api/units/{u1['id']}/knowledge", headers=H).json()["points"][0]["title"] == "Merge sort"

    r = client.post("/api/practice", json={"kind": "chapter", "course_id": cid, "unit_id": u1["id"]}, headers=H)
    assert r.status_code == 201 and len(r.json()["questions"]) == 1
    assert client.post("/api/practice", json={"unit_id": u2["id"]}, headers=H).status_code == 409  # no questions

    # Merge week 2 into week 1, then week 2's empty unit goes.
    parts = [{"file_id": w1}, {"file_id": w2}]
    merged = client.put(f"/api/units/{u1['id']}/parts", json={"parts": parts}, headers=H).json()
    assert merged["units"][0]["edited"] and len(merged["units"][0]["parts"]) == 2
    assert len(client.delete(f"/api/units/{u2['id']}", headers=H).json()["units"]) == 1
    bad = client.put(f"/api/units/{u1['id']}/parts", json={"parts": [{"file_id": w1, "page_from": 5}]}, headers=H)
    assert bad.status_code == 422  # a range needs both ends
    other = _course(conn, Path(ctx.data_dir) / "other", "OTHER1000")
    foreign = _file(conn, other, "Elsewhere.pdf")
    assert (
        client.put(f"/api/units/{u1['id']}/parts", json={"parts": [{"file_id": foreign}]}, headers=H).status_code == 422
    )

    created = client.post(f"/api/courses/{cid}/units", json={"title": "Review"}, headers=H).json()
    ids = [u["id"] for u in created["units"]]
    reordered = client.post(f"/api/courses/{cid}/units/order", json={"ids": ids[::-1]}, headers=H).json()
    assert reordered["units"][0]["title"] == "Review"
    assert client.patch(f"/api/units/{ids[0]}", json={"title": "  "}, headers=H).status_code == 422
    assert client.get("/api/units/99999/knowledge", headers=H).status_code == 404


def test_a_category_the_student_chose_stays(client: TestClient, ctx, tmp_path: Path) -> None:
    from linja.library.sync import reclassify_by_name

    conn = ctx.connect()
    cid = _course(conn, Path(ctx.data_dir))
    fid = _file(conn, cid, "Week1-slides.pdf")
    r = client.patch(f"/api/library/{fid}", json={"category": "other"}, headers=H)
    assert r.status_code == 200 and r.json()["category"] == "other"
    reclassify_by_name(conn, cid, tmp_path / "lib")  # the name says slides; the student said other
    row = conn.execute("SELECT category, user_category FROM course_file WHERE id = ?", (fid,)).fetchone()
    assert row["category"] == "other" and row["user_category"] == 1
    lib = client.get(f"/api/courses/{cid}/library", headers=H).json()
    assert lib["files"][0]["user_category"] is True
    assert client.patch(f"/api/library/{fid}", json={"category": "homework"}, headers=H).status_code == 422
