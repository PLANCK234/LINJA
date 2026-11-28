"""An assignment's files found wherever the course keeps them (REQUIREMENTS §4.9.1 找齐作业文件)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from linja import assignment_files
from linja.core import todos
from linja.roles.orchestrator import Orchestrator
from tests.conftest import FakeChat, FakeSolver, make_assignment, make_course

DONE = "STATUS: DONE\nSUMMARY: written\nDELIVERABLES:\n- out/essay.md\nUNFINISHED: none\nCONFIDENCE: high"


def _file(
    conn: sqlite3.Connection, cid: int, name: str, where: str, category: str = "other", kind: str = "file"
) -> int:
    cur = conn.execute(
        "INSERT INTO course_file (course_id, kind, external_id, title, category, classified_by, location, size, "
        "skipped_reason, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'rule', ?, 70000, 'on_demand', 't', 't')",
        (cid, kind, f"x-{name}", name, category, where),
    )
    return int(cur.lastrowid or 0)


def _course(
    conn: sqlite3.Connection, tmp_path: Path, title: str, text: str = "", ext: str = "11"
) -> tuple[int, int, Path]:
    course = make_course(conn, tmp_path / "ws", ext)
    aid = make_assignment(conn, course, ext=f"5{ext}", text=text or f"# {title}\n")
    conn.execute("UPDATE assignment SET title = ? WHERE id = ?", (title, aid))
    adir = Path(conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()["dir"])
    for name, where, category in [
        ("ML200_coursework1.zip", "03_Courseworks", "other"),
        ("ML200_coursework2.zip", "03_Courseworks", "other"),
        ("ML200_Project_Atlas.zip", "03_Courseworks", "other"),
        ("ML200_week03_lecture_teaching.pdf", "01_Course_Slides", "slides"),
        ("ML200_Lab4_python_kit.zip", "02_Laboratories/04_Week_04", "other"),
    ]:
        _file(conn, int(course["id"]), name, where, category)
    return int(course["id"]), aid, adir


def _fetcher(conn: sqlite3.Connection, root: Path, got: list[int]):  # type: ignore[no-untyped-def]
    def fetch_library(file_id: int) -> None:
        got.append(file_id)
        name = conn.execute("SELECT title FROM course_file WHERE id = ?", (file_id,)).fetchone()[0]
        stored = root / "library" / name
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(b"PK")
        conn.execute("UPDATE course_file SET path = ? WHERE id = ?", (str(stored), file_id))

    return fetch_library


def test_title_words_a_file_name_may_carry() -> None:
    assert assignment_files.title_tokens("Coursework 1: Model audit") == ["coursework", "coursework1", "model", "audit"]
    assert assignment_files.title_tokens("Project Atlas I") == ["project", "atlas"]
    assert assignment_files.title_tokens("Project Atlas II") == ["project", "atlas"]


def test_the_assignments_own_bundle_is_the_best_candidate(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, _, _ = _course(conn, tmp_path, "Coursework 1: Model audit")
    text = "Download the ML200_coursework1.zip via 03_Courseworks folder in Files."
    got = assignment_files.candidates(conn, cid, "Coursework 1: Model audit", text, [])
    assert got[0].title == "ML200_coursework1.zip"
    assert "named in the description" in got[0].reasons
    assert got[0].score > got[1].score


def test_main_picks_the_files_which_are_fetched_and_copied_into_the_assignment(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """The case of 2026-11-27: no attachment and no description; the bundle sits in 03_Courseworks."""
    _, aid, adir = _course(conn, tmp_path, "Project Atlas I")
    mae = conn.execute("SELECT id FROM course_file WHERE title = 'ML200_Project_Atlas.zip'").fetchone()[0]
    chat = FakeChat()
    chat.files_reply = {"files": [{"id": mae, "why": "在 03_Courseworks 里，名字就是 Project Atlas"}, {"id": 9999, "why": "x"}],
                        "missing": []}  # fmt: skip
    got: list[int] = []
    row = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid,)).fetchone()
    brought = assignment_files.find(conn, row, adir, "", chat, _fetcher(conn, tmp_path, got))
    assert brought == [{"name": "ML200_Project_Atlas.zip", "where": "03_Courseworks", "why": "在 03_Courseworks 里，名字就是 Project Atlas"}]  # fmt: skip
    assert got == [mae], "an id Main made up is not taken"
    assert (adir / "source" / "attachments" / "ML200_Project_Atlas.zip").is_file()
    assert "03_Courseworks/ML200_Project_Atlas.zip" in chat.file_prompts[0]
    assert assignment_files.find(conn, row, adir, "", chat, _fetcher(conn, tmp_path, got)) == []
    assert len(chat.file_prompts) == 1, "asked again only when the assignment or the files change"


def test_without_main_only_a_clear_match_is_taken(conn: sqlite3.Connection, tmp_path: Path) -> None:
    _, aid, adir = _course(conn, tmp_path, "Project Atlas I")
    row = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid,)).fetchone()
    got: list[int] = []
    brought = assignment_files.find(conn, row, adir, "", None, _fetcher(conn, tmp_path, got))
    assert [b["name"] for b in brought] == ["ML200_Project_Atlas.zip"]
    _, aid2, adir2 = _course(conn, tmp_path / "two", "Final report", ext="12")
    row2 = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid2,)).fetchone()
    assert assignment_files.find(conn, row2, adir2, "", None, _fetcher(conn, tmp_path, got)) == [], "no guessing"


def test_an_announcement_that_names_the_file_counts(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, _, _ = _course(conn, tmp_path, "Coursework 2: When a valid method misleads")
    note = tmp_path / "ann.md"
    note.write_text("Coursework 2 is out. Get ML200_coursework2.zip from Files.", encoding="utf-8")
    fid = _file(conn, cid, "2026-10-19 Coursework 2, due Monday", "", "syllabus", "announcement")
    conn.execute("UPDATE course_file SET path = ? WHERE id = ?", (str(note), fid))
    anns = assignment_files.related_announcements(conn, cid, "Coursework 2: When a valid method misleads")
    assert len(anns) == 1
    got = assignment_files.candidates(conn, cid, "Coursework 2: When a valid method misleads", "", anns)
    assert got[0].title == "ML200_coursework2.zip" and "named in an announcement" in got[0].reasons


def test_a_run_finds_the_files_before_main_judges_and_says_so(conn, tmp_path, packs_dir) -> None:  # type: ignore[no-untyped-def]
    _, aid, _ = _course(conn, tmp_path, "Project Atlas I")
    mae = conn.execute("SELECT id FROM course_file WHERE title = 'ML200_Project_Atlas.zip'").fetchone()[0]
    chat = FakeChat()
    chat.files_reply = {"files": [{"id": mae, "why": "the project's bundle"}], "missing": []}
    got: list[int] = []
    solver = FakeSolver(DONE, {"out/essay.md": "x"})
    o = Orchestrator(conn, chat, solver, packs_dir, tmp_path / "scratch", 60, None,
                     fetch_library=_fetcher(conn, tmp_path, got))  # fmt: skip
    o.run(aid)
    assert got == [mae]
    assert "ML200_Project_Atlas.zip" in chat.prompts[0], "Main's analysis sees the file"
    found = conn.execute("SELECT payload FROM event WHERE type = 'assignment_files_found'").fetchone()
    assert found is not None and "the project's bundle" in found[0]
    assert not [r for r in todos.open_todos(conn, aid) if r["kind"] == "attachment_missing"]
