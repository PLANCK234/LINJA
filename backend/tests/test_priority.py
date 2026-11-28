"""A long scan read by priority and lessons weighed for the goal (REQUIREMENTS §4.15 先读目录再按重点读,
分轻重; ARCHITECTURE §7 按重点读、课的轻重). Owner, 2026-11-28: cutting a book cost too much; find
what matters."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from linja import params
from linja.backends import ChatResult
from linja.learning import batches
from linja.selfcourse import create, folders, lessons, plan, scan, scanread, structure
from tests.test_scans import _scanned_pdf
from tests.test_selfcourse import WORDS, everything

PAGES = 100
OFFSET = 10  # the book's page 1 is the file's page 11
CHAPTERS = [("Chapter 1 Threads", 1), ("Chapter 2 Memory", 30), ("Chapter 3 Messages", 60)]


def book_text(n: int) -> str:
    """What is printed on page ``n`` of the file."""
    if n <= 3:
        return f"Front matter page {n}. Preface: how to read this book. " * 3
    if n == 4:
        return "目录\n" + "\n".join(f"{t} ........ {p}" for t, p in CHAPTERS)
    if n <= OFFSET:
        return f"Preface, continued {n}. " * 5
    printed = n - OFFSET
    head = next((t for t, p in CHAPTERS if p == printed), "")
    return (f"{head}\n" if head else f"running head {printed}\n") + WORDS


class Reader:
    """Main reading the pages: writes down what is printed on the pages it was shown, in order."""

    name = "fake"

    def __init__(self) -> None:
        self.seen: list[int] = []

    def complete(self, prompt: str, schema: Any = None, images: list[Path] | None = None) -> ChatResult:
        listed = re.search(r"The pictures are pages ([\d, ]+), in this order", prompt)
        if listed:
            pages = [int(x) for x in listed.group(1).split(",")]
        else:
            first, last = (int(x) for x in re.search(r"pages (\d+) to (\d+)", prompt).groups())  # type: ignore[union-attr]
            pages = list(range(first, last + 1))
        assert len(pages) == len(images or [])
        self.seen += pages
        return ChatResult("\n".join(f"=== page {n} ===\n{book_text(n)}" for n in pages), None)


class Coach:
    """Answers the survey from the contents with printed page numbers; leaves the cut to the rules."""

    def __init__(self) -> None:
        self.surveys: list[str] = []
        self.cuts = 0

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        props = (schema or {}).get("properties", {})
        if "files" in props:
            self.surveys.append(prompt)
            key = re.search(r"\b(f\d+): ", prompt).group(1)  # type: ignore[union-attr]
            entries = [{"level": 1, "title": t, "page": p} for t, p in CHAPTERS]
            a: dict[str, Any] = {"files": [{"file": key, "kind": "textbook", "pace": 1.0, "entries": entries}]}
        else:
            self.cuts += 1
            a = {}  # no usable cut: the rules cut by the chapters it found
        return ChatResult(json.dumps(a), a)


@pytest.fixture
def book(conn: sqlite3.Connection, tmp_path: Path) -> tuple[int, Path, sqlite3.Row]:
    cid = create(conn, tmp_path / "ws", "Parallel")
    course = conn.execute("SELECT * FROM course WHERE id = ?", (cid,)).fetchone()
    mats = folders(course)["materials"]
    mats.mkdir(parents=True, exist_ok=True)
    _scanned_pdf(mats / "book.pdf", PAGES)
    scan(conn, cid)
    return cid, Path(course["dir"]), scanread.candidates(conn, cid)[0]


def test_the_offset_of_printed_page_numbers_is_found_and_checked() -> None:
    pages = [book_text(n) for n in range(1, PAGES + 1)]
    told = [structure.Entry(1, t, p) for t, p in CHAPTERS]
    front = set(range(1, structure.FRONT + 1))
    got = structure.place(told, pages, front)
    assert (got.offset, got.found, got.accepted) == (OFFSET, 1, False), "one chapter is not enough"
    assert [e.page for e in got.unread] == [40, 70]
    probes = structure.probes(got, PAGES)
    assert probes == [39, 40, 41, 69, 70, 71]
    got = structure.place(told, pages, front | set(probes))
    assert got.accepted and [e.page for e in got.entries] == [11, 40, 70]
    contents_only = structure.place(told, pages, {4})
    assert contents_only.found == 0, "a title on the contents page is not where its chapter begins"


def test_a_long_scan_is_read_contents_first_then_cut_whole_then_read_lesson_by_lesson(
    conn: sqlite3.Connection, book: tuple[int, Path, sqlite3.Row], tmp_path: Path
) -> None:
    cid, cdir, row = book
    reader, coach = Reader(), Coach()
    scratch = tmp_path / "pics"
    scratch.mkdir()
    stop = {"after_cut": True}

    def allowed() -> str | None:
        # A limit right after the whole cut, so what follows it can be looked at.
        if stop["after_cut"] and lessons.cut_whole(conn, cid, int(row["id"])):
            stop["after_cut"] = False
            return "window"
        return None

    def restructure() -> None:
        lessons.plan(conn, cid, coach, "English")

    assert scanread.read_file(conn, cdir, row, reader, allowed, scratch, None, restructure)[1] == "window"
    front = list(range(1, structure.FRONT + 1))
    assert reader.seen == [*front, 39, 40, 41, 69, 70, 71], "the front, then two chapters' first pages"
    assert len(coach.surveys) == 1, "asked once: reading on does not make its answer stale"
    assert "only the first 24 pages are shown" in coach.surveys[0] and "[p. 60]" not in coach.surveys[0]
    how = lessons.last_plan(conn, cid)
    assert how is not None and how["files"][0]["whole"] and how["files"][0]["source"] == "contents"
    assert how["waiting"] == [{"title": "book.pdf", "pages": PAGES - 30, "whole": True}]
    assert coach.cuts >= 1, "the cut may use the Coach, once the structure holds"
    span = conn.execute("SELECT MIN(page_from), MAX(page_to) FROM unit_part").fetchone()
    assert tuple(span) == (11, 39), "only the first chapter, to start with (REQUIREMENTS §4.15 学什么拆什么)"
    talk = plan.state(conn, cid)["talk"]
    assert talk and talk[-1]["kind"] == "opening" and "Chapter 2 Memory" in talk[-1]["text"], "and the Coach asks"
    everything(conn, cid)  # the student chose the whole book
    lessons.plan(conn, cid, coach, "English")
    last = conn.execute("SELECT MAX(page_to) FROM unit_part").fetchone()[0]
    assert last == PAGES, "the whole book is in lessons before it is read"

    # Now by the lessons: the next one first, then key lessons, normal ones; an optional one waits.
    units = conn.execute("SELECT id FROM learning_unit WHERE course_id = ? ORDER BY position", (cid,)).fetchall()
    assert len(units) >= 3
    ids = [int(u[0]) for u in units]
    conn.execute("UPDATE learning_unit SET weight = 'minor' WHERE id = ?", (ids[1],))
    conn.execute("UPDATE learning_unit SET weight = 'core' WHERE id = ?", (ids[-1],))
    params.set_value(conn, "lessons.ahead", 1, "user")
    reader.seen.clear()
    surveys, cuts = len(coach.surveys), coach.cuts
    assert scanread.read_file(conn, cdir, row, reader, lambda: None, scratch, None, restructure)[1] == ""
    assert (len(coach.surveys), coach.cuts) == (surveys, cuts), "reading on cuts nothing again"

    def span(uid: int) -> list[int]:
        a, b = conn.execute("SELECT page_from, page_to FROM unit_part WHERE unit_id = ?", (uid,)).fetchone()
        return list(range(a, b + 1))

    read_before = set(range(1, structure.FRONT + 1)) | {39, 40, 41, 69, 70, 71}
    unread_first = [n for n in span(ids[0]) if n not in read_before]
    core = [n for n in span(ids[-1]) if n not in read_before]
    optional = [n for n in span(ids[1]) if n not in read_before]
    assert reader.seen[: len(unread_first)] == unread_first, "the next lesson to study first"
    assert reader.seen[len(unread_first) : len(unread_first) + len(core)] == core, "then the key lesson"
    assert not set(reader.seen) & set(span(ids[1])), "the optional lesson is not read"
    got = scanread.progress(conn, cid)[0]
    assert got["finished"] and got["later"] == len(optional)
    assert lessons.unread_pages(conn, ids[1]) == got["later"]
    assert lessons.next_lesson(conn, cid)["id"] == ids[0]  # type: ignore[index]
    conn.execute("UPDATE learning_unit SET done_at = 't' WHERE id = ?", (ids[0],))
    assert lessons.next_lesson(conn, cid)["id"] == ids[2], "the optional lesson is passed over"  # type: ignore[index]

    # Opened: it is in the path, and its pages are read.
    conn.execute("UPDATE learning_unit SET chosen_at = 't' WHERE id = ?", (ids[1],))
    scanread.wake(cdir, int(row["id"]))
    assert scanread.candidates(conn, cid), "there is reading to do again"
    reader.seen.clear()
    scanread.read_file(conn, cdir, row, reader, lambda: None, scratch, None, restructure)
    assert reader.seen == optional
    assert lessons.unread_pages(conn, ids[1]) == 0
    assert lessons.next_lesson(conn, cid)["id"] == ids[1]  # type: ignore[index]


def test_a_scan_whose_contents_do_not_check_out_is_read_from_its_start(
    conn: sqlite3.Connection, book: tuple[int, Path, sqlite3.Row], tmp_path: Path
) -> None:
    cid, cdir, row = book
    reader = Reader()

    class Wrong(Coach):
        def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
            if "files" in (schema or {}).get("properties", {}):
                self.surveys.append(prompt)
                key = re.search(r"\b(f\d+): ", prompt).group(1)  # type: ignore[union-attr]
                a = {"files": [{"file": key, "kind": "textbook", "pace": 1.0,
                                "entries": [{"level": 1, "title": "Appendix Z Nowhere", "page": 3}]}]}  # fmt: skip
                return ChatResult(json.dumps(a), a)
            return super().complete(prompt, schema)

    coach = Wrong()
    scratch = tmp_path / "pics"
    scratch.mkdir()
    scanread.read_file(
        conn, cdir, row, reader, lambda: None, scratch, None, lambda: lessons.plan(conn, cid, coach, "English")
    )
    assert reader.seen == list(range(1, PAGES + 1)), "from the start, every page"
    assert len(coach.surveys) == 2, "at the front, and once more with the first sixty pages"
    assert not lessons.cut_whole(conn, cid, int(row["id"]))


def test_a_short_scan_is_read_from_its_start(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid = create(conn, tmp_path / "ws", "Short")
    course = conn.execute("SELECT * FROM course WHERE id = ?", (cid,)).fetchone()
    mats = folders(course)["materials"]
    mats.mkdir(parents=True, exist_ok=True)
    _scanned_pdf(mats / "notes.pdf", 12)
    scan(conn, cid)
    row = scanread.candidates(conn, cid)[0]
    st = scanread.state(Path(course["dir"]), int(row["id"])) | {"pictures": list(range(1, 13)), "total": 12}
    order, later, phase, due = scanread.reading_order(conn, Path(course["dir"]), row, st, list(range(1, 13)))
    assert (order, later, phase, due) == (list(range(1, 13)), set(), "sequential", "")


def test_weights_set_how_many_questions_a_point_gets() -> None:
    assert [batches.weighted(i, "core") for i in (1, 2, 3)] == [2, 2, 3]
    assert [batches.weighted(i, "minor") for i in (1, 2, 3)] == [1, 1, 1]
    assert [batches.weighted(i, "normal") for i in (1, 2, 3)] == [1, 2, 3]
    assert batches.weighted("x", "normal") == 2


def test_unread_pages_are_counted_like_the_body_read_so_far() -> None:
    pages = [book_text(n) for n in range(1, 41)] + [""] * 60
    unread = set(range(41, 101))
    got = structure.page_minutes(pages, "textbook", 1.0, set(), unread, body_from=11)
    body = structure.page_minutes(pages[:40], "textbook", 1.0)[10:]
    assert got[50] == sorted(body)[len(body) // 2]
    assert structure.page_minutes([""] * 10, "textbook", 1.0, set(), set(range(1, 11)))[0] == 3.0, "1.5 x the floor"


def test_opening_an_optional_lesson_brings_it_into_the_path_and_reads_its_pages_first(
    ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from linja.selfcourse import service as self_service

    conn = ctx.connect()
    made = self_service.new_course(ctx, conn, "Parallel")
    course = conn.execute("SELECT * FROM course WHERE id = ?", (made["id"],)).fetchone()
    cid, cdir = int(made["id"]), Path(course["dir"])
    mats = folders(course)["materials"]
    _scanned_pdf(mats / "book.pdf", 6)
    scan(conn, cid)
    fid = conn.execute("SELECT id FROM course_file WHERE course_id = ?", (cid,)).fetchone()[0]
    row = conn.execute("SELECT * FROM course_file WHERE id = ?", (fid,)).fetchone()
    scanread._save_state(cdir, fid, {"hash": row["content_hash"], "read": [1, 2, 3], "total": 6,
                                     "pictures": list(range(1, 7)), "failed": {}, "finished": True,
                                     "later": [4, 5, 6], "tried_with": "pdfium"})  # fmt: skip
    a = lessons.Lesson("Threads", 1, ["x", "y"], [(fid, 1, 3)], 40, "coach")
    b = lessons.Lesson("History", 1, ["x", "y"], [(fid, 4, 6)], 40, "coach", weight="minor")
    lessons.store(conn, cid, [a, b], [], "coach")
    uid = conn.execute("SELECT id FROM learning_unit WHERE title = 'History'").fetchone()[0]
    lessons.store_pages(cdir, fid, [WORDS] * 3 + [""] * 3)

    def prepared() -> list[tuple[str, str]]:
        got = batches._lesson_pieces(conn, cdir, row)
        return [(x.title.split(" (")[0], x.focus) for x in got if x.unit is not None]

    assert prepared() == [("Threads", "")], "an optional lesson is not prepared ahead"
    started: list[int] = []
    monkeypatch.setattr(self_service, "read_scans", lambda ctx, conn, c: started.append(c) or True)
    got = self_service.lesson_brief(ctx, conn, uid)
    assert (got["writing"], got["reading"], got["brief"]) == (True, 3, ""), "its pages before its brief"
    assert started == [cid] and not scanread.state(cdir, fid)["finished"], "reading goes on"
    unit = conn.execute("SELECT * FROM learning_unit WHERE id = ?", (uid,)).fetchone()
    assert unit["chosen_at"] is not None
    assert prepared() == [("Threads", "")], "opened, but its pages are not read yet"
    lessons.store_pages(cdir, fid, [WORDS] * 6)
    st = scanread.state(cdir, fid)
    scanread._save_state(cdir, fid, st | {"read": list(range(1, 7)), "later": [], "finished": True})
    assert prepared() == [("Threads", ""), ("History", batches.WEIGHT_FOCUS["minor"])]
    assert conn.execute("SELECT 1 FROM event WHERE type = 'lesson_chosen'").fetchone() is not None
    from linja.learning import units

    listed = {u["title"]: u for u in units.listing(conn, cid)["units"]}
    assert (listed["History"]["weight"], listed["History"]["chosen"]) == ("minor", True)
    assert (listed["Threads"]["weight"], listed["Threads"]["chosen"]) == ("normal", False)
