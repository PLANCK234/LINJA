"""The semester folder, its desktop shortcut, and what every "open in folder" button shows
(REQUIREMENTS §4.7.1, ARCHITECTURE §10)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from linja import services
from linja.api.app import create_app
from linja.core import db
from linja.library import sync as library
from linja.workspace import filemanager, term
from tests.conftest import TOKEN, H

NOW = datetime(2026, 10, 1, tzinfo=UTC)
FALL, SPRING = "2026-27 Fall", "2026-27 Spring"


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return db.connect(tmp_path / "data" / "linja.db")


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return tmp_path / "ws"


@pytest.fixture
def desktop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    d = tmp_path / "Desktop"
    d.mkdir()
    monkeypatch.setenv(filemanager.DESKTOP_ENV, str(d))
    return d


def add_course(conn: sqlite3.Connection, ws: Path, n: int, t: str = FALL, start: str | None = "2026-09-01T00:00:00Z",
               name: str = "Intro", code: str | None = None, current: int = 1) -> Path:  # fmt: skip
    code = code or f"DEMO{1000 + n} (L01)"
    cdir = ws / t.replace(" ", "-") / f"c{n}"
    conn.execute(
        "INSERT INTO course (id, source, external_id, name, code, term, dir, start_at, current) "
        "VALUES (?, 'canvas', ?, ?, ?, ?, ?, ?, ?)",
        (n, str(n), f"{code} - {name}", code, t, str(cdir), start, current),
    )
    return cdir


def put(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def add_assignment(conn: sqlite3.Connection, cdir: Path, n: int, course: int, title: str = "Homework 1") -> Path:
    adir = cdir / f"hw-{n}"
    conn.execute(
        "INSERT INTO assignment (id, course_id, source, external_id, title, due_at, submission_types, state, dir, "
        "content_hash, discovered_at, updated_at) "
        "VALUES (?, ?, 'canvas', ?, ?, '2026-12-01T00:00:00Z', '[]', 'READY', ?, '', '', '')",
        (n, course, str(n), title, str(adir)),
    )
    return adir


def add_answer(conn: sqlite3.Connection, adir: Path, n: int, files: list[str], listed: list[str] | None) -> Path:
    version = adir / "ai" / "v1"
    for f in files:
        put(version / f, f"answer {f}")
    conn.execute(
        "INSERT INTO run (id, assignment_id, status, started_at) VALUES (?, ?, 'done', '') ON CONFLICT DO NOTHING",
        (n, n),
    )
    conn.execute(
        "INSERT INTO artifact (assignment_id, run_id, origin, version, path, manifest_json, created_at) "
        "VALUES (?, ?, 'ai', 1, ?, '[]', '')",
        (n, n, str(version)),
    )
    if listed is not None:
        report = {"status": "DONE", "deliverables": [{"path": p} for p in listed]}
        put(adir / ".linja" / "runs" / str(n) / "status.json", json.dumps(report))
    return version


def refresh(conn: sqlite3.Connection, ws: Path, shortcut: bool = True, now: datetime = NOW) -> Path:
    term.refresh(conn, ws.parent / "data", ws, shortcut, 200, now)
    found = term.folder(ws.parent / "data")
    assert found is not None, term.view(ws.parent / "data")
    return found


# -------------------------------------------------------------------- the semester


def test_the_semester_that_started_last(conn: sqlite3.Connection, ws: Path) -> None:
    assert term.current_term(conn, NOW) is None
    for n in (1, 2):
        add_course(conn, ws, n)
    for n in (3, 4):  # next semester, already visible in Canvas
        add_course(conn, ws, n, SPRING, "2027-02-01T00:00:00Z")
    add_course(conn, ws, 5, "Default Term", "2026-09-20T00:00:00Z")  # one orientation site
    add_course(conn, ws, 6, "2025-26 Spring", "2026-02-01T00:00:00Z", current=0)
    assert term.current_term(conn, NOW) == FALL
    assert term.current_term(conn, datetime(2027, 1, 31, tzinfo=UTC)) == FALL
    assert term.current_term(conn, datetime(2027, 2, 2, tzinfo=UTC)) == SPRING


def test_a_semester_without_dates_or_not_begun_still_counts(conn: sqlite3.Connection, ws: Path) -> None:
    add_course(conn, ws, 1, FALL, None)
    assert term.current_term(conn, NOW) == FALL
    add_course(conn, ws, 2, SPRING, "2027-02-01T00:00:00Z")
    assert term.current_term(conn, NOW) == SPRING  # the only one with a date


def test_labels() -> None:
    assert term.course_label("DEMO1001 (L01)", "DEMO1001 (L01) - Intro to AI") == "DEMO1001 Intro to AI"
    assert term.course_label("DEMO1001", "DEMO1001") == "DEMO1001"
    assert term.course_label("local", "Reading group") == "local Reading group"


# ----------------------------------------------------------------------- the folder


def test_courses_show_their_material_and_nothing_of_linjas_own(
    conn: sqlite3.Connection, ws: Path, desktop: Path
) -> None:
    cdir = add_course(conn, ws, 1)
    put(cdir / "资料" / "课件" / "Week 1.pdf")
    put(cdir / "_course" / "modules.json")
    put(cdir / "知识库" / "Chapter 1.md")
    put(cdir / "知识库" / "每周" / "Week 1.md")
    adir = add_assignment(conn, cdir, 1, 1)
    put(adir / "source" / "attachments" / "task.pdf")
    put(adir / ".linja" / "events.jsonl")
    add_answer(conn, adir, 1, ["hw.zip", "hw/answer.pdf", "_deps/lib.py", "explore.py"], ["out/hw.zip", "out/hw"])
    closed = add_assignment(conn, cdir, 2, 1, "In-class test")
    conn.execute("UPDATE assignment SET due_at = '2026-09-02T00:00:00Z' WHERE id = 2")
    put(closed / "TODO.md")

    root = refresh(conn, ws)
    course = root / "DEMO1001 Intro"
    assert sorted(p.name for p in course.iterdir()) == ["作业", "每周学习包", "课件"]
    assert (course / "课件" / "Week 1.pdf").is_file()
    assert (course / "每周学习包" / "Week 1.md").is_file()
    assert [p.name for p in (course / "作业").iterdir()] == ["Homework 1"]
    hw = course / "作业" / "Homework 1"
    assert sorted(p.name for p in hw.iterdir()) == ["AI 作答", "题目与附件"]
    shown = sorted(p.relative_to(hw / "AI 作答").as_posix() for p in (hw / "AI 作答").rglob("*") if p.is_file())
    assert shown == ["hw.zip", "hw/answer.pdf"]
    # Links, not copies: what arrives later is there at once.
    put(cdir / "资料" / "课件" / "Week 2.pdf")
    assert (course / "课件" / "Week 2.pdf").is_file()
    assert term.refresh(conn, ws.parent / "data", ws, True, 200, NOW) is False  # nothing to do


def test_the_students_files_are_never_touched(conn: sqlite3.Connection, ws: Path, desktop: Path) -> None:
    cdir = add_course(conn, ws, 1)
    adir = add_assignment(conn, cdir, 1, 1)
    version = add_answer(conn, adir, 1, ["a.md", "b.md"], ["out/a.md", "out/b.md"])
    mine = put(ws / "学期" / FALL / "DEMO1001 Intro" / "课件" / "my notes.txt", "mine")
    put(cdir / "资料" / "课件" / "Week 1.pdf")
    root = refresh(conn, ws)
    assert mine.read_text() == "mine" and not filemanager.is_link(mine.parent)  # their folder stays a folder

    out = root / "DEMO1001 Intro" / "作业" / "Homework 1" / "AI 作答"
    (out / "a.md").write_text("edited by the student, longer", encoding="utf-8")
    (out / "b.md").unlink()
    refresh(conn, ws)
    assert "edited" in (out / "a.md").read_text() and not (out / "b.md").exists()
    put(version / "a.md", "a second, better answer")
    refresh(conn, ws)
    assert "edited" in (out / "a.md").read_text() and "better" in (out / "a-2.md").read_text()
    assert not (out / "b.md").exists()

    put(version / "c.md", "new")
    report = {"deliverables": [{"path": "out/c.md"}]}
    put(adir / ".linja" / "runs" / "1" / "status.json", json.dumps(report))
    refresh(conn, ws)
    assert (out / "c.md").read_text() == "new" and "edited" in (out / "a.md").read_text()


def test_an_unchanged_copy_follows_the_answer(conn: sqlite3.Connection, ws: Path, desktop: Path) -> None:
    cdir = add_course(conn, ws, 1)
    adir = add_assignment(conn, cdir, 1, 1)
    version = add_answer(conn, adir, 1, ["a.md", "old.md"], ["out/a.md", "out/old.md"])
    root = refresh(conn, ws)
    out = root / "DEMO1001 Intro" / "作业" / "Homework 1" / "AI 作答"
    put(version / "a.md", "revised after the chat")
    put(adir / ".linja" / "runs" / "1" / "status.json", json.dumps({"deliverables": [{"path": "a.md"}]}))
    refresh(conn, ws)
    assert (out / "a.md").read_text() == "revised after the chat" and not (out / "old.md").exists()


def test_deliverables_cannot_point_outside(conn: sqlite3.Connection, ws: Path) -> None:
    cdir = add_course(conn, ws, 1)
    adir = add_assignment(conn, cdir, 1, 1)
    put(adir / "source" / "canvas.json")
    version = add_answer(conn, adir, 1, ["a.md", "_log.txt"], ["../../source/canvas.json", "out/../../../source", "."])
    assert term.answer_files(adir, version, 1) == [(version / "a.md").resolve()]  # only the top files are left
    assert term.answer_files(adir, version, None) == [(version / "a.md").resolve()]


def test_a_hidden_course_leaves_and_its_material_stays(conn: sqlite3.Connection, ws: Path, desktop: Path) -> None:
    cdir = add_course(conn, ws, 1)
    slides = put(cdir / "资料" / "课件" / "Week 1.pdf")
    add_course(conn, ws, 2, name="Other")
    root = refresh(conn, ws)
    conn.execute("UPDATE course SET hidden = 1 WHERE id = 1")
    refresh(conn, ws)
    assert [p.name for p in root.iterdir()] == ["DEMO1002 Other"]
    assert slides.is_file()


def test_same_names_do_not_mix(conn: sqlite3.Connection, ws: Path) -> None:
    for n in (1, 2):
        cdir = add_course(conn, ws, n, code="DEMO1001 (L01)")
        put(cdir / "资料" / "课件" / f"course {n}.pdf")
    root = refresh(conn, ws)
    names = sorted(p.name for p in root.iterdir())
    assert names == ["DEMO1001 Intro", "DEMO1001 Intro (2)"]
    assert (root / names[1] / "课件" / "course 2.pdf").is_file()
    conn.execute("UPDATE course SET name = 'DEMO1001 (L01) - Renamed in Canvas' WHERE id = 1")
    assert sorted(p.name for p in refresh(conn, ws).iterdir()) == names  # stable


# --------------------------------------------------------------------- the shortcut


def test_the_shortcut_changes_with_the_semester(conn: sqlite3.Connection, ws: Path, desktop: Path) -> None:
    cdir = add_course(conn, ws, 1)
    slides = put(cdir / "资料" / "课件" / "Week 1.pdf")
    root = refresh(conn, ws)
    link = desktop / filemanager.shortcut_name(FALL)
    assert [p.name for p in desktop.iterdir()] == [link.name]
    assert filemanager.shortcut_target(link) == root

    add_course(conn, ws, 2, SPRING, "2027-02-01T00:00:00Z")
    conn.execute("UPDATE course SET current = 0 WHERE id = 1")
    new = refresh(conn, ws, now=datetime(2027, 2, 3, tzinfo=UTC))
    assert [p.name for p in desktop.iterdir()] == [filemanager.shortcut_name(SPRING)]
    assert new.name == SPRING and (root / "DEMO1001 Intro" / "课件" / "Week 1.pdf").is_file()  # the old one is kept
    assert slides.is_file()
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'term_changed'").fetchone()[0] == 1


def test_a_deleted_shortcut_stays_deleted_until_asked_for(conn: sqlite3.Connection, ws: Path, desktop: Path) -> None:
    add_course(conn, ws, 1)
    refresh(conn, ws)
    link = desktop / filemanager.shortcut_name(FALL)
    link.unlink()
    refresh(conn, ws)
    assert not link.exists()
    refresh(conn, ws, shortcut=False)
    refresh(conn, ws, shortcut=True)
    assert filemanager.shortcut_target(link) is not None
    refresh(conn, ws, shortcut=False)
    assert not any(desktop.iterdir())


def test_something_else_of_that_name_on_the_desktop_is_left_alone(
    conn: sqlite3.Connection, ws: Path, desktop: Path
) -> None:
    other = put(desktop / filemanager.shortcut_name(FALL), "the student's own")
    add_course(conn, ws, 1)
    refresh(conn, ws)
    assert other.read_text() == "the student's own"
    ours = desktop / filemanager.shortcut_name(f"{FALL} (LINJA)")
    assert filemanager.shortcut_target(ours) is not None
    ours.unlink()
    put(ours, "replaced by the student")
    refresh(conn, ws, shortcut=False)
    assert ours.read_text() == "replaced by the student"


def test_no_desktop_is_no_problem(conn: sqlite3.Connection, ws: Path) -> None:
    add_course(conn, ws, 1)
    assert refresh(conn, ws).is_dir()
    assert term.view(ws.parent / "data")["shortcut"] == ""


def test_a_failure_is_reported_once(
    conn: sqlite3.Connection, ws: Path, desktop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_course(conn, ws, 1)

    def broken(link: Path, target: Path) -> None:
        raise filemanager.FileManagerError("no shortcuts today")

    with monkeypatch.context() as m:
        m.setattr(filemanager, "make_shortcut", broken)
        for _ in range(3):
            term.refresh(conn, ws.parent / "data", ws, True, 200, NOW)
        assert "no shortcuts today" in term.view(ws.parent / "data")["error"]
        assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'term_folder_failed'").fetchone()[0] == 1
    refresh(conn, ws)
    assert term.view(ws.parent / "data")["error"] == "" and any(desktop.iterdir())


def test_the_linux_desktop_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert filemanager._xdg_desktop() == tmp_path / "Desktop"
    put(tmp_path / "cfg" / "user-dirs.dirs", '# made by xdg\nXDG_DESKTOP_DIR="$HOME/桌面"\n')
    assert filemanager._xdg_desktop() == tmp_path / "桌面"
    put(tmp_path / "cfg" / "user-dirs.dirs", 'XDG_DESKTOP_DIR="$HOME"\n')
    assert filemanager._xdg_desktop() is None


# ----------------------------------------------------------- open-in-folder buttons


@pytest.fixture
def opened(ctx: services.Context) -> list[Path]:
    found: list[Path] = []
    ctx.reveal = found.append
    return found


def _open(ctx: services.Context, kind: str, item: int, area: str = "folder", rel: str = "") -> None:
    conn = ctx.connect()
    try:
        services.open_folder(ctx, conn, kind, item, area, rel)
    finally:
        conn.close()


def test_every_button_opens_its_own_folder(ctx: services.Context, opened: list[Path], tmp_path: Path) -> None:
    ws = tmp_path / "somewhere"  # not today's workspace: the student moved it later
    conn = ctx.connect()
    cdir = add_course(conn, ws, 1)
    adir = add_assignment(conn, cdir, 1, 1)
    for v in ("v1", "v2", "v10"):
        put(adir / "ai" / v / "a.md")
    put(adir / "ai" / "extra.zip")
    note = put(adir / "learn" / "study, part 1.md")
    lab = put(cdir / "资料" / "其他资源" / "Lab 1" / "src" / "main.py")
    flat = put(cdir / "资料" / "课件" / "Week 1, intro.pdf")
    for n, (path, cat) in enumerate(((lab, "other"), (flat, "slides"), (cdir / "gone.pdf", "slides")), 1):
        conn.execute(
            "INSERT INTO course_file (id, course_id, kind, external_id, title, category, classified_by, path, "
            "created_at, updated_at) VALUES (?, 1, 'file', ?, 't', ?, 'rule', ?, '', '')",
            (n, str(n), cat, str(path)),
        )
    conn.close()
    cases: list[tuple[tuple[str, int, str, str], Path]] = [
        (("assignment", 1, "attachments", ""), adir / "source" / "attachments"),
        (("assignment", 1, "ai", ""), adir / "ai" / "v10"),
        (("assignment", 1, "mine", ""), adir / "mine" / "draft"),
        (("assignment", 1, "learn", ""), adir / "learn"),
        (("assignment", 1, "folder", ""), adir),
        (("assignment", 1, "learn", "study, part 1.md"), note),
        (("assignment", 1, "ai", "v1/a.md"), adir / "ai" / "v1" / "a.md"),
        (("course", 1, "folder", ""), cdir / "资料"),  # the course card's menu
        (("course", 1, "library", ""), cdir / "资料"),
        (("course", 1, "syllabus", ""), cdir / "资料" / "课程大纲"),
        (("course", 1, "slides", ""), cdir / "资料" / "课件"),
        (("course", 1, "other", ""), cdir / "资料" / "其他资源"),
        (("course", 1, "knowledge", ""), cdir / "知识库"),
        (("library", 1, "folder", ""), lab),
        (("library", 1, "top", ""), cdir / "资料" / "其他资源" / "Lab 1"),
        (("library", 2, "top", ""), flat),
    ]
    from linja import i18n

    for language in ("zh", "en"):  # the folders do not depend on the language shown
        i18n.set_language(language)
        for args, want in cases:
            _open(ctx, *args)
            assert opened[-1] == want.resolve(), args
    conn = ctx.connect()
    conn.execute(
        "INSERT INTO artifact (id, assignment_id, origin, version, path, manifest_json, created_at) "
        "VALUES (7, 1, 'ai', 1, ?, '[]', '')",
        (str(adir / "ai" / "v1"),),
    )
    conn.close()
    _open(ctx, "version", 7)
    assert opened[-1] == (adir / "ai" / "v1").resolve(), "a version card opens that very version"


def test_buttons_never_leave_their_assignment_or_course(
    ctx: services.Context, opened: list[Path], tmp_path: Path
) -> None:
    conn = ctx.connect()
    a, b = (add_course(conn, tmp_path / "ws", n) for n in (1, 2))
    first, _other = add_assignment(conn, a, 1, 1), add_assignment(conn, b, 2, 2)
    put(first / "source" / "attachments" / "task.pdf")
    secret = put(b / "hw-2" / "mine" / "draft" / "essay.md")
    filemanager.link_folder(_parent(a / "hw-1" / "learn"), secret.parent)  # as an untrusted run might leave it
    conn.execute(
        "INSERT INTO course_file (id, course_id, kind, external_id, title, category, classified_by, path, created_at, "
        "updated_at) VALUES (1, 1, 'file', '1', 't', 'slides', 'rule', ?, '', ''), "
        "(2, 1, 'file', '2', 't', 'slides', 'rule', ?, '', '')",
        (str(secret), str(a / "gone.pdf")),
    )
    conn.close()
    for args, err in (
        (("assignment", 1, "learn", ""), services.NotFound),
        (("assignment", 1, "attachments", "../../../hw-2/mine/draft/essay.md"), ValueError),
        (("assignment", 1, "attachments", "absent.pdf"), services.NotFound),
        (("assignment", 1, "../..", ""), ValueError),
        (("library", 1, "folder", ""), services.NotFound),  # recorded in another course's folder
        (("library", 2, "folder", ""), services.NotFound),  # gone
        (("library", 2, "elsewhere", ""), services.NotFound),
        (("course", 1, "labs", ""), ValueError),
        (("term", 0, "folder", ""), services.NotFound),
        (("disk", 1, "folder", ""), ValueError),
        (("version", 99, "folder", ""), services.NotFound),
    ):
        with pytest.raises(err):
            _open(ctx, *args)
    assert opened == []


def _parent(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def test_a_refused_folder_is_not_created(ctx: services.Context, opened: list[Path], tmp_path: Path) -> None:
    conn = ctx.connect()
    cdir = add_course(conn, tmp_path / "ws", 1)
    add_assignment(conn, cdir, 1, 1)
    outside = tmp_path / "outside"
    outside.mkdir()
    filemanager.link_folder(_parent(cdir / "hw-1" / "source"), outside)
    conn.close()
    with pytest.raises(services.NotFound):
        _open(ctx, "assignment", 1, "attachments")
    assert list(outside.iterdir()) == []


def test_the_semester_folder_opens_and_the_api_passes_the_file(ctx: services.Context, opened: list[Path]) -> None:
    conn = ctx.connect()
    cdir = add_course(conn, ctx.load_config().workspace_path, 1)
    file = put(add_assignment(conn, cdir, 1, 1) / "ai" / "v1" / "a.md")
    services.refresh_term(ctx, conn, NOW)
    conn.close()
    ctx.local_clients = frozenset({"testclient"})
    client = TestClient(create_app(ctx, TOKEN, run_workers=False))
    for body, want in (
        ({"kind": "term", "id": 0}, term.folder(ctx.data_dir)),
        ({"kind": "assignment", "id": 1, "area": "ai", "path": "v1/a.md"}, file.resolve()),
    ):
        assert client.post("/api/open", json=body, headers=H).status_code == 200
        assert opened[-1] == want
    shown = client.get("/api/settings", headers=H).json()["term"]
    assert shown["term"] == FALL and shown["desktop_shortcut"] is True
    assert client.patch("/api/settings", json={"desktop_shortcut": "no"}, headers=H).status_code == 422
    r = client.patch("/api/settings", json={"desktop_shortcut": False}, headers=H)
    assert r.json()["term"]["desktop_shortcut"] is False


def test_old_places_are_settled_and_changed_files_left(conn: sqlite3.Connection, ws: Path) -> None:
    cdir = add_course(conn, ws, 1)
    lib = cdir / "资料"
    old = put(lib / "公告" / "Hello.md", "hello")
    edited = put(lib / "公告" / "Edited.md", "changed by the student")
    lab = put(lib / "其他资源" / "main.py", "code")
    rows = (
        (1, "announcement", "Hello", "syllabus", "", old, "hello"),
        (2, "announcement", "Edited", "syllabus", "", edited, "as LINJA wrote it"),
        (3, "file", "main.py", "other", "Lab 1/src", lab, "code"),
    )
    for fid, kind, title, cat, loc, path, text in rows:
        conn.execute(
            "INSERT INTO course_file (id, course_id, kind, external_id, title, category, classified_by, location, "
            "path, content_hash, created_at, updated_at) VALUES (?, 1, ?, ?, ?, ?, 'rule', ?, ?, ?, '', '')",
            (fid, kind, str(fid), title, cat, loc, str(path), library._hash_bytes(text.encode())),
        )
    course = conn.execute("SELECT * FROM course").fetchone()
    assert library.settle_places(conn, 1, lib) == 2
    got = {r["id"]: Path(r["path"]) for r in conn.execute("SELECT id, path FROM course_file")}
    assert got[1] == lib / "课程大纲" / "公告" / "Hello.md" and got[1].read_text() == "hello"
    assert got[2] == edited and edited.is_file()
    assert got[3] == lib / "其他资源" / "Lab 1" / "src" / "main.py"
    assert library.settle_places(conn, 1, lib) == 0
    assert course["id"] == 1
