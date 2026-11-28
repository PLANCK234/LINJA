"""Scanned books and photographed notes become text (REQUIREMENTS §4.15 资料的读取): the picture of
each page is taken out, Main reads it, the text is kept per page and the lessons are cut from it."""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfWriter

from linja.backends import BackendError, ChatResult
from linja.selfcourse import create, folders, lessons, scan, scanread
from linja.workspace import scans


def _page(text: str, size: tuple[int, int] = (800, 1000)) -> Image.Image:
    im = Image.new("L", size, 255)
    ImageDraw.Draw(im).text((60, 80), text, fill=0)
    return im


def _scanned_pdf(path: Path, pages: int = 2, mode: str = "L") -> Path:
    """Like a scanner's output: one picture per page and no text layer."""
    ims = [_page(f"page {n}").convert(mode) for n in range(1, pages + 1)]
    ims[0].save(path, "PDF", save_all=True, append_images=ims[1:], resolution=100)
    return path


@pytest.fixture(autouse=True)
def three_a_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests count calls by batches of three pages; the batch size itself is a tuning (BATCH)."""
    monkeypatch.setattr(scanread, "BATCH", 3)


class Seeing:
    """A model that can see: it writes down the page numbers it was shown."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[list[Path]] = []

    def complete(self, prompt: str, schema: dict[str, Any] | None = None, images: list[Path] | None = None) -> Any:
        assert images, "the pictures go with the prompt"
        self.calls.append(list(images))
        for img in images:
            Image.open(img).verify()  # a real picture a model can take
        first = int(prompt.split("pages ")[1].split(" to ")[0])
        body = "\n".join(
            f"=== page {first + i} ===\nText of page {first + i} with $u_t = a^2 u_{{xx}}$" for i in range(len(images))
        )
        return ChatResult(body, None)


class Blind:
    name = "blind"

    def complete(self, prompt: str, schema: dict[str, Any] | None = None, images: list[Path] | None = None) -> Any:
        raise BackendError("400 this model does not support image input")


@pytest.fixture
def course(conn: sqlite3.Connection, tmp_path: Path) -> tuple[int, Path, Path]:
    cid = create(conn, tmp_path / "ws", "PDE")
    row = conn.execute("SELECT * FROM course WHERE id = ?", (cid,)).fetchone()
    mats = folders(row)["materials"]
    mats.mkdir(parents=True, exist_ok=True)
    return cid, mats, Path(row["dir"])


def test_a_scan_is_found_and_its_pictures_are_taken_out(tmp_path: Path) -> None:
    pdf = _scanned_pdf(tmp_path / "scan.pdf", 3)
    pages, problem = lessons.read_pages_checked(pdf)
    assert problem == "" and scans.is_scan(pages) and scans.needs_reading(pages) == [1, 2, 3]
    for mode in ("L", "RGB", "1"):
        pic = scans.picture(_scanned_pdf(tmp_path / f"{mode}.pdf", 1, mode), 1)
        Image.open(io.BytesIO(pic.data)).verify()


def test_raw_pixels_become_a_png_without_pillow() -> None:
    data = bytes(range(256)) * 4  # 32 x 32 grey
    png = scans._png(32, 32, 8, 1, data)
    assert Image.open(io.BytesIO(png)).size == (32, 32)
    one_bit = scans._png(16, 2, 1, 1, b"\xf0\x0f\x0f\xf0")
    assert Image.open(io.BytesIO(one_bit)).mode == "1"


def test_a_locked_pdf_says_so_and_an_owner_lock_alone_opens(tmp_path: Path) -> None:
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.encrypt(user_password="secret", owner_password="o", algorithm="AES-256")
    w.write(tmp_path / "locked.pdf")
    assert lessons.read_pages_checked(tmp_path / "locked.pdf") == ([], "password")
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.encrypt(user_password="", owner_password="o", algorithm="AES-256")  # common: no printing, no copying
    w.write(tmp_path / "owner.pdf")
    pages, problem = lessons.read_pages_checked(tmp_path / "owner.pdf")
    assert problem == "" and len(pages) == 1
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.4 not really")
    assert lessons.read_pages_checked(tmp_path / "broken.pdf")[1] == "damaged"


def test_main_reads_the_pages_and_the_text_is_kept_page_by_page(
    conn: sqlite3.Connection, course: tuple[int, Path, Path], tmp_path: Path
) -> None:
    cid, mats, cdir = course
    _scanned_pdf(mats / "偏微分方程_20260913.pdf", 4)
    scan(conn, cid)
    row = scanread.candidates(conn, cid)[0]
    assert row["text_chars"] == 0
    eye = Seeing()
    scratch = tmp_path / "pics"
    scratch.mkdir()
    n, why = scanread.read_file(conn, cdir, row, eye, lambda: None, scratch)
    assert (n, why) == (4, "")
    assert [len(c) for c in eye.calls] == [3, 1]  # a few pages per call
    pages = lessons.pages_of(cdir, int(row["id"]))
    assert pages[0].startswith("Text of page 1") and "a^2" in pages[3]
    assert conn.execute("SELECT text_chars FROM course_file WHERE id = ?", (row["id"],)).fetchone()[0] > 0
    assert scanread.candidates(conn, cid) == [], "read once: never paid for twice"
    assert scanread.progress(conn, cid)[0] | {"title": ""} == {
        "id": row["id"], "title": "", "done": 4, "total": 4, "failed": 0, "finished": True, "stopped": "", "later": 0
    }  # fmt: skip
    scan(conn, cid)  # the folder is looked at again: nothing changed, nothing read again
    assert scanread.candidates(conn, cid) == []


def test_a_limit_stops_the_reading_and_the_next_pass_goes_on(
    conn: sqlite3.Connection, course: tuple[int, Path, Path], tmp_path: Path
) -> None:
    cid, mats, cdir = course
    _scanned_pdf(mats / "book.pdf", 5)
    scan(conn, cid)
    row = scanread.candidates(conn, cid)[0]
    calls = iter([None, "daily_limit"])
    n, why = scanread.read_file(conn, cdir, row, Seeing(), lambda: next(calls), tmp_path)
    assert (n, why) == (3, "daily_limit")
    assert scanread.candidates(conn, cid), "comes back on the next look"
    n, why = scanread.read_file(conn, cdir, scanread.candidates(conn, cid)[0], Seeing(), lambda: None, tmp_path)
    assert (n, why) == (2, "")


def test_reading_again_starts_over_and_a_changed_file_is_read_again(
    conn: sqlite3.Connection, course: tuple[int, Path, Path], tmp_path: Path
) -> None:
    cid, mats, cdir = course
    pdf = _scanned_pdf(mats / "notes.pdf", 1)
    scan(conn, cid)
    row = scanread.candidates(conn, cid)[0]
    scanread.read_file(conn, cdir, row, Seeing(), lambda: None, tmp_path)
    scanread.reset(cdir, int(row["id"]))
    assert scanread.candidates(conn, cid), "read again on request"
    _scanned_pdf(pdf, 2)
    scan(conn, cid)
    assert scanread.state(cdir, int(row["id"])) == {}, "a new version starts afresh"


def test_photos_of_notes_are_read_too(conn: sqlite3.Connection, course: tuple[int, Path, Path], tmp_path: Path) -> None:
    cid, mats, cdir = course
    _page("my notes").save(mats / "board.jpg")
    scan(conn, cid)
    row = scanread.candidates(conn, cid)[0]
    assert scanread.read_file(conn, cdir, row, Seeing(), lambda: None, tmp_path) == (1, "")


def test_the_whole_way_from_the_folder_to_lessons(ctx: Any, tmp_path: Path) -> None:
    """Put a scan into the folder: it is found, read in the background, and cut into lessons;
    "read again" reads it once more."""
    from linja import services
    from linja.selfcourse import service as self_service

    eye = Seeing()

    class Main(Seeing):
        def complete(self, prompt: str, schema: dict[str, Any] | None = None, images: list[Path] | None = None) -> Any:
            if not images:
                raise BackendError("only pictures in this test")  # planning falls back to the rules
            return eye.complete(prompt, schema, images)

    ctx.backend_factory = lambda cfg, scratch: Main()
    conn = ctx.connect()
    made = self_service.new_course(ctx, conn, "PDE")
    row = conn.execute("SELECT * FROM course WHERE id = ?", (made["id"],)).fetchone()
    mats = folders(row)["materials"]
    _scanned_pdf(mats / "scan.pdf", 2)
    self_service.refresh(ctx, made["id"])
    f = self_service.details(conn, made["id"])["files"][0]
    assert f["reading"] == {
        "id": f["id"],
        "title": "scan.pdf",
        "done": 2,
        "total": 2,
        "failed": 0,
        "finished": True,
        "stopped": "",
        "later": 0,
    }
    assert f["chars"] > 0 and not f["unreadable"]
    assert conn.execute("SELECT COUNT(*) FROM learning_unit WHERE course_id = ?", (made["id"],)).fetchone()[0] >= 1
    assert len(eye.calls) == 1
    self_service.reread(ctx, conn, made["id"], f["id"])
    assert len(eye.calls) == 2
    assert f"scan:{made['id']}" not in services._BUSY
    conn.close()


def test_why_no_ai_could_read_is_told() -> None:
    assert scanread.failure_code("'codex' was not found on this computer") == "no_ai"
    assert scanread.failure_code("usage limit reached") == "limit"
    assert scanread.failure_code("400 this model does not support image input") == "cannot_see"


def test_an_ai_that_cannot_see_is_reported_with_the_reason(
    conn: sqlite3.Connection, course: tuple[int, Path, Path], tmp_path: Path
) -> None:
    cid, mats, cdir = course
    _scanned_pdf(mats / "scan.pdf", 1)
    scan(conn, cid)
    row = scanread.candidates(conn, cid)[0]
    with pytest.raises(BackendError):
        scanread.read_file(conn, cdir, row, Blind(), lambda: None, tmp_path)


def test_scanned_slides_of_a_chosen_canvas_course_are_read(conn: sqlite3.Connection, tmp_path: Path) -> None:
    from tests.conftest import make_course

    course = make_course(conn, tmp_path, "77")
    pdf = _scanned_pdf(tmp_path / "Lecture 3 (scan).pdf", 2)
    conn.execute(
        "INSERT INTO course_file (course_id, kind, external_id, title, category, classified_by, path, content_hash, "
        "learned_hash, created_at, updated_at) VALUES (?, 'file', 'c1', 'Lecture 3 (scan).pdf', 'slides', 'rule', ?, "
        "'h1', 'h1', 't', 't')",
        (course["id"], str(pdf)),
    )
    assert scanread.candidates(conn, int(course["id"])) == [], "a course not chosen is not read"
    conn.execute("UPDATE course SET learn = 1 WHERE id = ?", (course["id"],))
    rows = scanread.candidates(conn, int(course["id"]))
    assert [r["title"] for r in rows] == ["Lecture 3 (scan).pdf"]
    n, why = scanread.read_file(conn, Path(course["dir"]), rows[0], Seeing(), lambda: None, tmp_path)
    assert (n, why) == (2, "")


def test_pages_are_drawn_whole_and_without_pdfium_the_picture_is_taken_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PDFium draws the page as it looks, whatever encodes its picture (a JBIG2 book gave no
    picture before, 2026-11-27); where PDFium cannot load, the old way still works."""
    pdf = _scanned_pdf(tmp_path / "scan.pdf", 1, "1")
    assert scans.method() == "pdfium"
    drawn = scans.picture(pdf, 1)
    im = Image.open(io.BytesIO(drawn.data))
    assert drawn.suffix == ".png" and im.mode == "L", "a black and white page goes as grey"
    assert max(im.size) <= scans.MAX_SIDE

    def no_pdfium(path: Path, page: int) -> scans.Picture:
        raise scans._NoRenderer

    monkeypatch.setattr(scans, "_render", no_pdfium)
    taken = scans.picture(pdf, 1)
    Image.open(io.BytesIO(taken.data)).verify()


def test_pages_without_a_picture_are_not_read_and_are_tried_again_with_a_better_way(
    conn: sqlite3.Connection, course: tuple[int, Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, mats, cdir = course
    _scanned_pdf(mats / "book.pdf", 4)
    scan(conn, cid)
    real = scans.picture
    way = {"now": "pypdf"}

    def picture(path: Path, page: int) -> scans.Picture:
        if way["now"] == "pypdf" and page in (2, 3):
            raise scans.NoPicture("the page picture is JBIG2")
        return real(path, page)

    monkeypatch.setattr(scans, "picture", picture)
    monkeypatch.setattr(scans, "method", lambda: way["now"])
    row = scanread.candidates(conn, cid)[0]
    scratch = tmp_path / "pics"
    scratch.mkdir()
    eye = Seeing()
    assert scanread.read_file(conn, cdir, row, eye, lambda: None, scratch) == (2, "")
    got = scanread.progress(conn, cid)[0]
    assert (got["done"], got["failed"], got["stopped"]) == (2, 2, "part_failed"), "said, not shown as done"
    assert scanread.candidates(conn, cid) == [], "the same way would fail again"
    way["now"] = "pdfium"  # this computer can now draw the pages
    row = scanread.candidates(conn, cid)[0]
    assert scanread.read_file(conn, cdir, row, eye, lambda: None, scratch) == (2, "")
    got = scanread.progress(conn, cid)[0]
    assert (got["done"], got["failed"], got["stopped"], got["finished"]) == (4, 0, "", True)
    assert [len(c) for c in eye.calls] == [1, 1, 2], "only the pages that had failed are read the second time"


def test_a_file_whose_failed_pages_were_once_counted_as_read_is_read_again(
    conn: sqlite3.Connection, course: tuple[int, Path, Path], tmp_path: Path
) -> None:
    cid, mats, cdir = course
    _scanned_pdf(mats / "book.pdf", 3)
    scan(conn, cid)
    row = conn.execute("SELECT * FROM course_file WHERE course_id = ?", (cid,)).fetchone()
    old = {"hash": row["content_hash"], "read": [1, 2, 3], "total": 3, "pictures": [1, 2, 3], "finished": True,
           "stopped": "", "failed": {"2": "the page picture is JBIG2", "3": "the page picture is JBIG2"}}  # fmt: skip
    scanread._save_state(cdir, int(row["id"]), old)
    assert scanread.progress(conn, cid)[0]["done"] == 1
    row = scanread.candidates(conn, cid)[0]
    scratch = tmp_path / "pics"
    scratch.mkdir()
    assert scanread.read_file(conn, cdir, row, Seeing(), lambda: None, scratch) == (2, "")
    assert scanread.progress(conn, cid)[0]["done"] == 3


def test_a_long_scan_is_cut_again_while_it_is_read(ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every few dozen pages, not only at the end: the first lessons can be studied meanwhile."""
    from linja.selfcourse import service as self_service

    eye = Seeing()
    ctx.backend_factory = lambda cfg, scratch: eye
    conn = ctx.connect()
    made = self_service.new_course(ctx, conn, "Book")
    row = conn.execute("SELECT * FROM course WHERE id = ?", (made["id"],)).fetchone()
    _scanned_pdf(folders(row)["materials"] / "book.pdf", 7)
    scan(conn, made["id"])
    cuts: list[int] = []
    monkeypatch.setattr(scanread, "RECUT_EVERY", 3)
    monkeypatch.setattr(scanread, "_recut", lambda c, cn, cid: cuts.append(len(eye.calls)))
    assert scanread.read_course(ctx, conn, made["id"])["read"] == 7
    assert cuts == [1, 2, 3], "after each three pages, and once at the end"


def _held_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """The week's allowance for background work is used up; what the student asks for still goes."""
    from linja import usage

    monkeypatch.setattr(
        usage, "blocked", lambda conn, cfg, what, role="coach": "week" if what == "background" else None
    )


def test_a_limit_that_stops_reading_before_any_page_cuts_nothing(
    ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-11-27: every look at the folder during a weekly limit cut the whole book again."""
    from linja.selfcourse import service as self_service

    ctx.backend_factory = lambda cfg, scratch: Seeing()
    conn = ctx.connect()
    made = self_service.new_course(ctx, conn, "Book")
    row = conn.execute("SELECT * FROM course WHERE id = ?", (made["id"],)).fetchone()
    _scanned_pdf(folders(row)["materials"] / "book.pdf", 3)
    scan(conn, made["id"])
    cuts: list[int] = []
    monkeypatch.setattr(scanread, "_recut", lambda c, cn, cid: cuts.append(cid))
    _held_back(monkeypatch)
    assert scanread.read_course(ctx, conn, made["id"]) == {"read": 0, "stopped": "week"}
    assert cuts == []


def _text_course(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[sqlite3.Connection, int, Path, list[Any]]:
    from linja.selfcourse import lessons
    from linja.selfcourse import service as self_service
    from tests.test_selfcourse import WORDS, text_pdf

    conn = ctx.connect()
    made = self_service.new_course(ctx, conn, "Book")
    row = conn.execute("SELECT * FROM course WHERE id = ?", (made["id"],)).fetchone()
    mats = folders(row)["materials"]
    text_pdf(mats / "one.pdf", [WORDS] * 20)
    scan(conn, made["id"])
    plans: list[Any] = []
    real = lessons.plan

    def plan(conn: sqlite3.Connection, cid: int, coach: Any, language: str, asked: bool = False) -> Any:
        plans.append((coach is not None, asked))
        return real(conn, cid, None, language, asked)  # the rules cut; who would have cut is recorded

    monkeypatch.setattr(lessons, "plan", plan)
    return conn, int(made["id"]), mats, plans


def test_background_cutting_gives_way_to_the_limit_and_keeps_the_lessons(
    ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from linja import services
    from tests.test_selfcourse import WORDS, text_pdf

    conn, cid, mats, plans = _text_course(ctx, monkeypatch)
    conn.execute("DELETE FROM unit_part")
    conn.execute("DELETE FROM learning_unit")
    conn.execute("DELETE FROM job_mark WHERE key = ?", (f"lessons:{cid}",))
    _held_back(monkeypatch)
    services.prepare_course(ctx, conn, cid)
    assert plans == [(False, False)], "no lessons yet: the rules cut them, without the Coach"
    before = conn.execute("SELECT COUNT(*) FROM learning_unit WHERE course_id = ?", (cid,)).fetchone()[0]
    assert before
    text_pdf(mats / "two.pdf", [WORDS] * 20)
    scan(conn, cid)
    services.prepare_course(ctx, conn, cid)
    assert plans == [(False, False)], "lessons there: kept until the limit lets go"
    services.prepare_course(ctx, conn, cid, force=True)
    assert plans[-1] == (True, False), "the student asked to organise the course: the Coach cuts"


def test_the_student_asking_for_the_coach_is_not_held_back_by_the_background_allowance(
    ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from linja.selfcourse import service as self_service

    conn, cid, _, plans = _text_course(ctx, monkeypatch)
    _held_back(monkeypatch)
    self_service.replan(ctx, conn, cid)
    assert plans[-1] == (True, True)


def test_the_lesson_folders_follow_every_cut(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-11-28: the 课程 folder still showed an old cut of 4 lessons while LINJA had 32."""
    from linja import services
    from tests.test_selfcourse import WORDS, text_pdf

    conn, cid, mats, _ = _text_course(ctx, monkeypatch)
    root = folders(conn.execute("SELECT * FROM course WHERE id = ?", (cid,)).fetchone())["view"]

    def shown() -> int:
        return sum(1 for p in root.rglob("*") if p.is_dir() and p.parent != root)

    text_pdf(mats / "two.pdf", [WORDS] * 120)
    scan(conn, cid)
    services.prepare_course(ctx, conn, cid)
    units = conn.execute("SELECT COUNT(*) FROM learning_unit WHERE course_id = ?", (cid,)).fetchone()[0]
    assert units > 2 and shown() == units, "one folder per lesson, as LINJA has them now"
