"""How material is understood before it is cut, and long material cut stage by stage
(REQUIREMENTS §4.15 拆成一节一节的课, ARCHITECTURE §7 结构与时长、两层拆课)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from linja.backends import ChatResult
from linja.selfcourse import create, folders, lessons, scan, scanread, structure
from linja.selfcourse import service as self_service
from linja.workspace import scans
from tests.test_selfcourse import WORDS, everything, text_pdf


class Coach:
    """A Coach that answers by the kind of question (the schema) with the given functions."""

    def __init__(self, survey: Any = None, stages: Any = None, lessons_for: Any = None) -> None:
        self.survey, self.stages, self.lessons_for = survey, stages, lessons_for
        self.prompts: list[str] = []

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        self.prompts.append(prompt)
        props = (schema or {}).get("properties", {})
        if "files" in props:
            a = self.survey(prompt)
        elif "lessons" not in props:
            a = self.stages(prompt)
        else:
            a = self.lessons_for(prompt)
        return ChatResult(json.dumps(a), a)


def chapter_book(path: Path, chapters: list[tuple[str, int]], pages: int) -> Path:
    """A book without bookmarks whose chapters start with a heading on its own line at the top of the page."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    starts = {p: t for t, p in chapters}
    w = PdfWriter()
    font = w._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    for n in range(1, pages + 1):
        page = w.add_blank_page(width=600, height=200)
        head = f"({starts[n]}) Tj 0 -20 Td " if n in starts else ""
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 4 Tf 5 150 Td {head}({WORDS}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = w._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        w.write(f)
    return path


def test_minutes_follow_the_kind_of_material_within_limits() -> None:
    page = "x" * 400  # half a minute of reading
    assert structure.page_minutes([page], "textbook", 1.0) == [2.0], "a book page takes at least 2 minutes"
    assert structure.page_minutes([page], "slides", 1.0) == [0.7]
    assert structure.page_minutes([""], "textbook", 1.0) == [structure.FIGURE_PAGE], "a figure or blank page"
    assert structure.page_minutes([""], "textbook", 1.0, unknown={1}) == [2.0], "a page not read counts in full"
    dense = "并行" * 1500  # 3000 Chinese characters
    assert structure.page_minutes([dense], "textbook", 9.0) == [8.0], "difficulty is kept within the kind's top"
    maths = "$a_i = b_i$ " * 12
    assert (
        structure.page_minutes([maths], "notes", 1.0)[0] > structure.page_minutes(["a" * len(maths)], "notes", 1.0)[0]
    )
    assert structure.guess_kind(".pptx", ["a"]) == "slides"
    assert structure.guess_kind(".pdf", [WORDS] * 80) == "textbook"


def test_headings_are_found_at_the_top_of_pages_once_each() -> None:
    pages = [
        "目录\n第1章 为什么要并行计算 1\n1.1 a 2\n1.2 b 3\n1.3 c 4\n1.4 d 5\n1.5 e 6",
        "第1章 为什么要并行计算\n正文",
        "第1章 为什么要并行计算 3\n正文",  # the running head of the next page
        "1.2 为什么需要编写并行程序 4\n正文",
        "Chapter 3\nMemory",
    ]
    got = [(e.level, e.title, e.page) for e in structure.headings(pages)]
    assert got == [(1, "第1章 为什么要并行计算", 2), (2, "1.2 为什么需要编写并行程序", 4), (1, "Chapter 3", 5)]


def test_the_coachs_chapters_are_checked_against_the_pages() -> None:
    pages = ["front"] * 3 + ["1 Threads and races " + WORDS] + [WORDS] * 5 + ["2 Memory " + WORDS] + [WORDS] * 5
    pages += ["Locks and how they fail " + WORDS] + [WORDS] * 3 + ["3 Caches " + WORDS]
    told = [
        structure.Entry(1, "1 Threads and races", 4),
        structure.Entry(1, "2 Memory", 11),  # one page off: found on p. 10
        structure.Entry(2, "Locks and how they fail", 16),
        structure.Entry(1, "3 Caches", 20),
        structure.Entry(1, "4 A chapter that is not there", 7),
    ]
    got = structure.verify(told, pages, len(pages))
    assert [(e.title, e.page) for e in got] == [
        ("1 Threads and races", 4), ("2 Memory", 10), ("Locks and how they fail", 16), ("3 Caches", 20)
    ]  # fmt: skip
    assert structure.verify(told[4:] + [structure.Entry(1, "Nowhere", 2)] * 3, pages, len(pages)) == [], (
        "a table that does not match the pages is not used at all"
    )


def test_the_survey_is_asked_once_and_bookmarks_come_first(tmp_path: Path) -> None:
    cdir = tmp_path / "course"
    plain = chapter_book(
        tmp_path / "plain.pdf", [("Chapter 1 Threads", 3), ("Chapter 2 Memory", 13), ("Chapter 3 Caches", 17)], 20
    )
    marked = text_pdf(tmp_path / "marked.pdf", [WORDS] * 10, [("Intro", 1, 1), ("Body", 5, 1)])
    files = [
        structure.Paged("f1", 1, "plain.pdf", plain, lessons.read_pages(plain), 20),
        structure.Paged("f2", 2, "marked.pdf", marked, lessons.read_pages(marked), 10),
    ]

    def survey(prompt: str) -> dict[str, Any]:
        assert "[p. 13] Chapter 2 Memory" in prompt, "the Coach sees the first words of every page"
        assert "Has bookmarks" in prompt
        return {"files": [
            {"file": "f1", "kind": "textbook", "pace": 1.2, "entries": [
                {"level": 1, "title": "Chapter 1 Threads", "page": 3}, {"level": 1, "title": "Chapter 2 Memory", "page": 13},
                {"level": 2, "title": "Chapter 2 Memory", "page": 14}]},
            {"file": "f2", "kind": "slides", "pace": 1.0, "entries": []},
        ]}  # fmt: skip

    coach = Coach(survey=survey)
    got = structure.survey(cdir, files, coach, "Parallel", "English")
    assert (got[1].kind, got[1].pace, got[1].source) == ("textbook", 1.2, "contents")
    assert [e.page for e in got[1].entries] == [3, 13, 13]
    assert (got[2].kind, got[2].source, [e.title for e in got[2].entries]) == ("slides", "bookmarks", ["Intro", "Body"])
    assert structure.survey(cdir, files, coach, "Parallel", "English")[1].kind == "textbook"
    assert len(coach.prompts) == 1, "asked again only when the text changes"
    alone = structure.survey(tmp_path / "other", files[:1], None, "Parallel", "English")[1]
    assert (alone.kind, alone.source, len(alone.entries)) == ("notes", "headings", 3)


def _course_with(conn: sqlite3.Connection, tmp_path: Path, name: str) -> tuple[int, Path, Path]:
    cid = create(conn, tmp_path / "ws", name)
    row = conn.execute("SELECT * FROM course WHERE id = ?", (cid,)).fetchone()
    mats = folders(row)["materials"]
    mats.mkdir(parents=True, exist_ok=True)
    return cid, mats, Path(row["dir"])


CHAPTERS = [("Chapter 1 Threads", 1), ("Chapter 2 Memory", 101), ("Chapter 3 Messages", 201)]


def test_a_long_book_is_divided_into_stages_and_each_is_cut_on_its_own(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """The two-level cut a Canvas course's long material gets (a course of one's own is cut by its
    scope, chapter by chapter: test_scope.py)."""
    cid, mats, _ = _course_with(conn, tmp_path, "Parallel")
    chapter_book(mats / "book.pdf", CHAPTERS, 300)
    scan(conn, cid)
    conn.execute("UPDATE course SET source = 'canvas' WHERE id = ?", (cid,))
    fid = conn.execute("SELECT id FROM course_file WHERE course_id = ?", (cid,)).fetchone()[0]

    def survey(prompt: str) -> dict[str, Any]:
        return {"files": [{"file": f"f{fid}", "kind": "textbook", "pace": 1.0, "entries": [
            {"level": 1, "title": t, "page": p} for t, p in CHAPTERS]}]}  # fmt: skip

    def stages(prompt: str) -> dict[str, Any]:
        assert "p. 101-200: Chapter 2 Memory (~200 min)" in prompt
        assert "[p. 5]" not in prompt, "the stage plan sees chapters, not every page"
        return {"stages": [
            {"title": t.split(" ", 2)[2], "parts": [{"file": f"f{fid}", "from": p, "to": p + 99}]} for t, p in CHAPTERS
        ], "skip": []}  # fmt: skip

    def lessons_for(prompt: str) -> dict[str, Any]:
        first, last = map(int, re.search(r"this part is pages (\d+)-(\d+)", prompt).groups())  # type: ignore[union-attr]
        assert f"[p. {first + 1}]" in prompt, "one stage's pages, each with its first words"
        if first == 101:
            return {"stages": [], "lessons": [], "skip": []}  # a stage the Coach gets wrong three times
        return {"stages": [], "skip": [], "lessons": [
            {"title": f"Topic from p. {a}", "stage": 1, "goals": ["a", "b"], "parts": [{"file": f"f{fid}", "from": a,
             "to": a + 19}]} for a in range(first, last + 1, 20)
        ]}  # fmt: skip

    coach = Coach(survey, stages, lessons_for)
    how = lessons.plan(conn, cid, coach, "English")
    assert how["by"] == "coach" and how["stages"] == 3 and how["files"][0]["source"] == "contents"
    assert any(p.startswith("Memory: ") for p in how["problems"]), "what went wrong is said"
    units = conn.execute("SELECT * FROM learning_unit WHERE course_id = ? ORDER BY position", (cid,)).fetchall()
    assert len(units) == how["lessons"] >= 14, "a 300-page book is many lessons"
    by_stage = {u["stage_title"]: [] for u in units}
    for u in units:
        by_stage[u["stage_title"]].append(u)
    assert list(by_stage) == ["Threads", "Memory", "Messages"]
    assert {u["planned_by"] for u in by_stage["Memory"]} == {"cut"}, "the stage the Coach got wrong is cut by rules"
    assert {u["planned_by"] for u in by_stage["Threads"]} == {"coach"}
    assert len(coach.prompts) == 1 + 1 + 1 + 3 + 1, "survey, stages, then each stage (one asked three times)"


def test_without_the_coach_a_long_book_is_cut_by_its_chapters(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, mats, _ = _course_with(conn, tmp_path, "Parallel")
    chapter_book(mats / "book.pdf", CHAPTERS, 300)
    scan(conn, cid)
    everything(conn, cid)
    how = lessons.plan(conn, cid, None, "English")
    assert how["by"] == "cut" and how["files"][0]["source"] == "headings"
    units = conn.execute("SELECT * FROM learning_unit WHERE course_id = ? ORDER BY position", (cid,)).fetchall()
    assert list(dict.fromkeys(u["stage_title"] for u in units)) == [t for t, _ in CHAPTERS]
    assert len(units) >= 12 and all(u["minutes"] <= 56 for u in units)


def test_a_book_still_being_read_is_cut_as_far_as_it_is_read(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, mats, cdir = _course_with(conn, tmp_path, "Scanned")
    text_pdf(mats / "scan.pdf", [""] * 40)
    scan(conn, cid)
    row = conn.execute("SELECT * FROM course_file WHERE course_id = ?", (cid,)).fetchone()
    fid = int(row["id"])
    lessons.store_pages(cdir, fid, [WORDS] * 30 + [""] * 10)
    state = {"hash": row["content_hash"], "read": list(range(1, 31)), "total": 40, "pictures": list(range(1, 41)),
             "failed": {}}  # fmt: skip
    scanread._save_state(cdir, fid, state)
    coach = Coach()  # would fail if asked: the Coach cuts once the book is read
    how = lessons.plan(conn, cid, coach, "English")
    assert coach.prompts == [] and how["by"] == "cut"
    asked = Coach(survey=lambda _: {"files": []}, lessons_for=lambda _: {})
    lessons.plan(conn, cid, asked, "English", asked=True)
    assert asked.prompts, "the student asked: the Coach cuts what is read so far"
    assert how["waiting"] == [{"title": "scan.pdf", "pages": 10, "whole": False}]
    last = conn.execute("SELECT MAX(page_to) FROM unit_part WHERE course_file_id = ?", (fid,)).fetchone()[0]
    assert last == 30, "pages not read yet are not cut"
    shown = self_service.details(conn, cid)["lessons"]["how"]
    assert shown["waiting"] == [{"title": "scan.pdf", "pages": 10, "whole": False}]
    scanread._save_state(cdir, fid, state | {"read": list(range(1, 39)), "failed": {"39": "x", "40": "x"},
                                             "finished": True, "stopped": "part_failed",
                                             "tried_with": scans.method()})  # fmt: skip
    how = lessons.plan(conn, cid, None, "English")
    assert how["waiting"] == []
    last = conn.execute("SELECT MAX(page_to) FROM unit_part WHERE course_file_id = ?", (fid,)).fetchone()[0]
    assert last == 40, "pages that could not be read are still in a lesson"


def test_pages_that_failed_the_old_way_are_still_to_be_read(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """The case of 2026-11-27: 116 pages had failed as JBIG2 before PDFium; the Coach cut the whole
    book every ten minutes because they looked given up, not waiting to be read again."""
    cid, mats, cdir = _course_with(conn, tmp_path, "Scanned")
    text_pdf(mats / "scan.pdf", [""] * 40)
    scan(conn, cid)
    row = conn.execute("SELECT * FROM course_file WHERE course_id = ?", (cid,)).fetchone()
    fid = int(row["id"])
    lessons.store_pages(cdir, fid, [WORDS] * 30 + [""] * 10)
    old = {"hash": row["content_hash"], "read": list(range(1, 31)), "total": 40, "pictures": list(range(1, 41)),
           "failed": {str(n): "the page picture is JBIG2" for n in range(31, 41)}}  # fmt: skip
    for st in (old, old | {"finished": True, "stopped": "part_failed", "tried_with": "pypdf"}):
        scanread._save_state(cdir, fid, st)
        coach = Coach()  # would fail if asked
        how = lessons.plan(conn, cid, coach, "English")
        assert coach.prompts == [] and how["waiting"] == [{"title": "scan.pdf", "pages": 10, "whole": False}]


def test_nothing_read_yet_cuts_nothing_and_says_so(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid, mats, _ = _course_with(conn, tmp_path, "Scanned")
    text_pdf(mats / "scan.pdf", [""] * 20)
    scan(conn, cid)
    how = lessons.plan(conn, cid, None, "English")
    assert (how["lessons"], how["waiting"]) == (0, [{"title": "scan.pdf", "pages": 20, "whole": False}])


def test_a_course_of_ones_own_keeps_what_matters_most_in_at_most_its_lessons(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """Owner, 2026-11-28: at most 20 lessons (lessons.max); more material is condensed to what matters."""
    from linja import params

    cid, mats, _ = _course_with(conn, tmp_path, "Parallel")
    chapter_book(mats / "book.pdf", CHAPTERS, 300)
    scan(conn, cid)
    fid = conn.execute("SELECT id FROM course_file WHERE course_id = ?", (cid,)).fetchone()[0]
    params.set_value(conn, "lessons.max", 6, "user")  # 300 pages are about 15 lessons: condense to 6
    everything(conn, cid)

    def survey(prompt: str) -> dict[str, Any]:
        return {"files": [{"file": f"f{fid}", "kind": "textbook", "pace": 1.0, "entries": [
            {"level": 1, "title": t, "page": p} for t, p in CHAPTERS]}]}  # fmt: skip

    def lessons_for(prompt: str) -> dict[str, Any]:
        # One call may carry several chapters: the lessons are shared out, the rest of each is skipped.
        windows = [tuple(map(int, w)) for w in re.findall(r"this part is pages (\d+)-(\d+)", prompt)]
        n = int(re.search(r"At most (\d+) lessons", prompt).group(1))  # type: ignore[union-attr]
        assert "Condense" in prompt
        keep, skip = [], []
        for i, (first, last) in enumerate(windows):
            k = n // len(windows) + (1 if i < n % len(windows) else 0)
            keep += [{"title": f"Key topic from p. {a}", "stage": 1, "goals": ["a", "b"], "weight": "core",
                      "parts": [{"file": f"f{fid}", "from": a, "to": a + 19}]} for a in range(first, first + 20 * k, 20)]  # fmt: skip
            skip.append({"file": f"f{fid}", "from": first + 20 * k, "to": last, "why": "condensed: background"})
        return {"stages": [], "lessons": keep, "skip": skip}

    coach = Coach(survey, None, lessons_for)
    how = lessons.plan(conn, cid, coach, "English")
    assert (how["lessons"], how["most"], how["problems"]) == (6, 6, [])
    assert how["condensed"] > 300, "what was left out is said"
    assert len(coach.prompts) == 1 + 2, "the survey, then the chapters in two calls (no stage plan)"
    units = conn.execute("SELECT * FROM learning_unit WHERE course_id = ? ORDER BY position", (cid,)).fetchall()
    assert [u["stage_title"] for u in units] == [t for t, _ in CHAPTERS for _ in range(2)]


def test_the_check_holds_the_lesson_count_and_what_a_condensed_cut_keeps() -> None:
    m = lessons.Material("f1", 1, "book.pdf", 100, [2.0] * 100, [(1, "Chapter 1", 1)], "textbook", "contents")

    def answer(spans: list[tuple[int, int]], skip: tuple[int, int] | None = None) -> dict[str, Any]:
        return {"stages": [], "lessons": [
            {"title": f"T{a}", "stage": 1, "goals": ["a", "b"], "parts": [{"file": "f1", "from": a, "to": b}]}
            for a, b in spans
        ], "skip": [{"file": "f1", "from": skip[0], "to": skip[1], "why": "condensed"}] if skip else []}  # fmt: skip

    five = [(a, a + 19) for a in range(1, 101, 20)]
    assert lessons.check(answer(five), [m], 40)[1] == []
    problems = lessons._check(answer(five), [m], 40, most=3)[1]
    assert any("at most 3" in p for p in problems), "200 min in 3 lessons: condense"
    kept = lessons._check(answer(five[:3], (61, 100)), [m], 40, most=3)[1]
    assert kept == [], "a condensed cut may skip more than a fifth"
    little = lessons._check(answer(five[:1], (21, 100)), [m], 40, most=3)[1]
    assert any("keep at least" in p for p in little), "but not keep almost nothing"


def test_without_the_coach_lessons_are_joined_down_to_the_cap(conn: sqlite3.Connection, tmp_path: Path) -> None:
    from linja import params

    cid, mats, _ = _course_with(conn, tmp_path, "Parallel")
    chapter_book(mats / "book.pdf", CHAPTERS, 300)
    scan(conn, cid)
    params.set_value(conn, "lessons.max", 6, "user")
    everything(conn, cid)
    how = lessons.plan(conn, cid, None, "English")
    units = conn.execute("SELECT * FROM learning_unit WHERE course_id = ?", (cid,)).fetchall()
    assert len(units) == 6 and any("joined into 2" in p for p in how["problems"])
    covered = conn.execute("SELECT MIN(page_from), MAX(page_to) FROM unit_part").fetchone()
    assert tuple(covered) == (1, 300), "the rules leave nothing out: they cannot tell what matters"
