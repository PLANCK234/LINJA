"""Sync against a fake Canvas client (method-level fake; HTTP is covered in test_canvas_api)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from linja.core import todos
from linja.scheduler.sync import SyncAuthError, sync_all
from linja.sources.canvas_api import CanvasError, ErrorKind

ORIGIN = "https://canvas.example.edu"
DESC = (
    '<p>Write an essay.</p><a href="/courses/11/files/77" '
    'data-api-endpoint="https://canvas.example.edu/api/v1/courses/11/files/77" data-api-returntype="File">brief.pdf</a>'
)


class FakeClient:
    origin = ORIGIN

    def __init__(self) -> None:
        self.assignments: list[dict[str, Any]] = [
            {"id": 501, "name": "Essay 1", "description": DESC, "due_at": "2099-12-01T15:59:59Z",
             "submission_types": ["online_upload"], "allowed_attempts": -1, "html_url": f"{ORIGIN}/a/501"},
            {"id": 502, "name": "In-class test", "description": "", "submission_types": ["on_paper"]},
            {"id": 503, "name": "Quiz", "description": '<p>Do it <a href="https://quiz.example.org/q">here</a>.</p>',
             "submission_types": ["external_tool"]},
        ]  # fmt: skip
        self.files_list: list[dict[str, Any]] = [
            {"id": 900, "display_name": "Course Syllabus.pdf", "folder_id": 1, "updated_at": "2026-09-01T00:00:00Z",
             "url": f"{ORIGIN}/dl/900", "size": 10, "content-type": "application/pdf"},
            {"id": 901, "display_name": "Lecture 1.pdf", "folder_id": 2, "updated_at": "2026-09-01T00:00:00Z",
             "url": f"{ORIGIN}/dl/901", "size": 10, "content-type": "application/pdf"},
        ]  # fmt: skip
        self.folders_list: list[dict[str, Any]] = [
            {"id": 1, "full_name": "course files"},
            {"id": 2, "full_name": "course files/Week 1"},
        ]
        self.pages_list: list[dict[str, Any]] = []
        self.announcements_list: list[dict[str, Any]] = []
        self.announcement_calls: list[tuple[str, str]] = []
        self.file_bytes: dict[str, bytes] = {}
        self.fail_files_with: CanvasError | None = None
        self.auth_fail = False
        self.downloads: list[str] = []

    def is_own_origin(self, url: str) -> bool:
        return url.startswith(ORIGIN)

    def list_courses(self) -> list[dict[str, Any]]:
        if self.auth_fail:
            raise CanvasError(ErrorKind.AUTH, "HTTP 401")
        return [{"id": 11, "name": "Intro", "course_code": "CS101 (L01)", "term": {"name": "2026 Fall"}}]

    def list_past_courses(self) -> list[dict[str, Any]]:
        return list(getattr(self, "past_courses", []))

    def course_with_syllabus(self, cid: str) -> dict[str, Any]:
        return {"syllabus_body": "<p>Generative AI must be disclosed.</p>"}

    def front_page(self, cid: str) -> None:
        return None

    def modules(self, cid: str) -> list[dict[str, Any]]:
        return [{"name": "Course Info", "items": [{"type": "File", "title": "grading rubric", "content_id": 902}]}]

    def files(self, cid: str) -> list[dict[str, Any]]:
        if self.fail_files_with:
            raise self.fail_files_with
        return self.files_list

    def list_assignments(self, cid: str) -> list[dict[str, Any]]:
        return self.assignments

    def folders(self, cid: str) -> list[dict[str, Any]]:
        return self.folders_list

    def pages(self, cid: str) -> list[dict[str, Any]]:
        return self.pages_list

    def page(self, cid: str, url: str) -> dict[str, Any]:
        raise CanvasError(ErrorKind.NOT_FOUND, "HTTP 404")

    def announcements(self, cid: str, start: str, end: str) -> list[dict[str, Any]]:
        self.announcement_calls.append((start, end))
        return self.announcements_list

    def get_file(self, ref: str) -> dict[str, Any]:
        fid = ref.rsplit("/", 1)[-1]
        return {"id": fid, "display_name": f"file-{fid}.pdf", "url": f"{ORIGIN}/dl/{fid}", "updated_at": "2026-09-01"}

    def download(self, obj: dict[str, Any], dest: Path) -> Path:
        dest.mkdir(parents=True, exist_ok=True)
        p = dest / obj["display_name"]
        p.write_bytes(self.file_bytes.get(str(obj["id"]), b"%PDF-fake " + str(obj["id"]).encode()))
        self.downloads.append(str(obj["id"]))
        return p


def run_sync(conn: sqlite3.Connection, tmp_path: Path, client: FakeClient, trigger: str = "ask") -> Any:
    return sync_all(conn, client, tmp_path / "ws", trigger)  # type: ignore[arg-type]


def test_first_sync_discovers_and_files_everything(conn, tmp_path) -> None:
    client = FakeClient()
    rep = run_sync(conn, tmp_path, client)
    assert (rep.courses, rep.new, rep.changed, rep.unchanged) == (1, 3, 0, 0)
    rows = {r["external_id"]: r for r in conn.execute("SELECT * FROM assignment")}
    assert {r["state"] for r in rows.values()} == {"AWAITING_GO"}
    adir = Path(rows["501"]["dir"])
    assert adir.parent.name == "CS101-L01-11" and adir.parent.parent.name == "2026-Fall"
    md = (adir / "source" / "assignment.md").read_text("utf-8")
    assert "Essay 1" in md and "Write an essay." in md and "2099-12-01T15:59:59Z" in md
    assert (adir / "source" / "attachments" / "file-77.pdf").exists()
    for sub in ("ai", "mine", "learn", "submit", ".linja"):
        assert (adir / sub).is_dir()
    course_dir = adir.parent / "_course"
    assert "Generative AI must be disclosed." in (course_dir / "syllabus.md").read_text("utf-8")
    # The course library takes everything (REQUIREMENTS §4.9): listed files, the module
    # file and the file linked from the assignment.
    # Without Main, PDFs are placed as slides for now (downloaded); the assignment's own
    # attachment goes to source/.
    assert {"901", "77"} <= set(client.downloads)


def test_rule_based_todos(conn, tmp_path) -> None:
    run_sync(conn, tmp_path, FakeClient())
    by_ext = {
        r["external_id"]: [(t["kind"], t["level"]) for t in todos.open_todos(conn, r["id"])]
        for r in conn.execute("SELECT * FROM assignment")
    }
    assert by_ext["501"] == []
    assert by_ext["502"] == []  # offline-only: not handled at all (REQUIREMENTS §4.6.1)
    assert by_ext["503"] == [("external_platform", "blocking")]


def test_manual_trigger_goes_idle(conn, tmp_path) -> None:
    run_sync(conn, tmp_path, FakeClient(), trigger="manual")
    assert {r["state"] for r in conn.execute("SELECT state FROM assignment")} == {"IDLE"}


def test_resync_unchanged_does_nothing(conn, tmp_path) -> None:
    client = FakeClient()
    run_sync(conn, tmp_path, client)
    rep = run_sync(conn, tmp_path, client)
    assert (rep.new, rep.changed, rep.unchanged) == (0, 0, 3)
    assert conn.execute("SELECT COUNT(*) FROM todo").fetchone()[0] == 1  # no duplicate rule TODOs


def test_change_archives_old_source_and_keeps_state(conn, tmp_path) -> None:
    client = FakeClient()
    run_sync(conn, tmp_path, client)
    conn.execute("UPDATE assignment SET state = 'READY' WHERE external_id = '501'")
    client.assignments[0]["due_at"] = "2099-12-08T15:59:59Z"
    rep = run_sync(conn, tmp_path, client)
    assert rep.changed == 1
    row = conn.execute("SELECT * FROM assignment WHERE external_id = '501'").fetchone()
    assert row["state"] == "READY"  # notify only, never auto re-run
    adir = Path(row["dir"])
    assert "2099-12-08" in (adir / "source" / "assignment.md").read_text("utf-8")
    [old] = list((adir / ".linja" / "source-history").iterdir())
    assert "2099-12-01" in (old / "assignment.md").read_text("utf-8")
    events = [r["type"] for r in conn.execute("SELECT type FROM event")]
    assert "assignment_changed" in events


def test_optional_endpoint_failure_does_not_stop_sync(conn, tmp_path) -> None:
    client = FakeClient()
    client.fail_files_with = CanvasError(ErrorKind.FORBIDDEN, "HTTP 403")
    rep = run_sync(conn, tmp_path, client)
    assert rep.new == 3
    assert any(p.startswith("files:") for p in rep.problems)


def test_auth_failure_raises_connection_todo_then_clears(conn, tmp_path) -> None:
    client = FakeClient()
    client.auth_fail = True
    with pytest.raises(SyncAuthError):
        run_sync(conn, tmp_path, client)
    with pytest.raises(SyncAuthError):
        run_sync(conn, tmp_path, client)
    open_conn = [r for r in todos.open_todos(conn) if r["kind"] == "connection"]
    assert len(open_conn) == 1 and open_conn[0]["level"] == "blocking"
    # An item added under older wording is not repeated next to the new one.
    conn.execute("UPDATE todo SET body = 'Canvas login expired (old wording)' WHERE kind = 'connection'")
    with pytest.raises(SyncAuthError):
        run_sync(conn, tmp_path, client)
    assert len([r for r in todos.open_todos(conn) if r["kind"] == "connection"]) == 1
    client.auth_fail = False
    run_sync(conn, tmp_path, client)
    assert [r for r in todos.open_todos(conn) if r["kind"] == "connection"] == []


def test_auth_failure_inside_optional_endpoint_still_aborts(conn, tmp_path) -> None:
    client = FakeClient()
    client.fail_files_with = CanvasError(ErrorKind.AUTH, "HTTP 401")
    with pytest.raises(SyncAuthError):
        run_sync(conn, tmp_path, client)


def test_history_courses_are_listed_and_can_come_back(conn, tmp_path) -> None:
    """DESIGN 课程列表的交互 (owner, 2026-11-21): earlier terms in history; add one back,
    hide one, reorder the list."""
    from linja import services
    from linja.scheduler.sync import LibraryOptions

    client = FakeClient()
    client.past_courses = [  # type: ignore[attr-defined]
        {"id": 7, "name": "Old Course", "course_code": "OLD100 (L01)", "term": {"name": "2025 Spring"}}
    ]
    sync_all(conn, client, tmp_path / "ws", "ask", library=LibraryOptions(enabled=False))  # type: ignore[arg-type]
    current = [c["code"] for c in services.courses(conn)]
    history = [c["code"] for c in services.courses(conn, history=True)]
    assert current == ["CS101 (L01)"] and history == ["OLD100 (L01)"]
    old = services.courses(conn, history=True)[0]["id"]
    # Past courses bring no assignments.
    assert conn.execute("SELECT COUNT(*) FROM assignment WHERE course_id = ?", (old,)).fetchone()[0] == 0

    lists = services.set_course_flag(conn, old, "pinned", True)
    assert [c["code"] for c in lists["current"]] == ["CS101 (L01)", "OLD100 (L01)"] and lists["history"] == []
    cs101 = lists["current"][0]["id"]
    assert [c["code"] for c in services.order_courses(conn, [old, cs101])] == ["OLD100 (L01)", "CS101 (L01)"]
    lists = services.set_course_flag(conn, cs101, "hidden", True)
    assert [c["code"] for c in lists["current"]] == ["OLD100 (L01)"]
    assert [c["code"] for c in lists["history"]] == ["CS101 (L01)"]
    # Still an earlier-term course after the next sync: being added back sticks.
    sync_all(conn, client, tmp_path / "ws", "ask", library=LibraryOptions(enabled=False))  # type: ignore[arg-type]
    assert "OLD100 (L01)" in [c["code"] for c in services.courses(conn)]
    with pytest.raises(ValueError):
        services.order_courses(conn, [old, old])
    with pytest.raises(ValueError):
        services.set_course_flag(conn, old, "current", True)


def test_history_listing_failure_does_not_fail_the_sync(conn, tmp_path) -> None:
    from linja.scheduler.sync import LibraryOptions

    client = FakeClient()

    def broken() -> list[dict[str, Any]]:
        raise CanvasError(ErrorKind.PROTOCOL, "HTTP 500")

    client.list_past_courses = broken  # type: ignore[method-assign]
    rep = sync_all(conn, client, tmp_path / "ws", "ask", library=LibraryOptions(enabled=False))  # type: ignore[arg-type]
    assert rep.courses == 1 and any("history courses" in p for p in rep.problems)


# ------------------------------------------------------- the first download (REQUIREMENTS §8.3)


def test_first_download_is_asked_for_and_then_reported(ctx: Any, client: Any, tmp_path: Path) -> None:
    from linja import services
    from linja.settings import config as cfgmod
    from tests.conftest import H

    services._LAST_SYNC.clear()
    status = client.get("/api/sync/status", headers=H).json()
    assert status["first"] and not status["logged_in"]
    assert client.post("/api/sync/start", json={}, headers=H).status_code == 412  # Canvas is not connected
    cfg = cfgmod.load()
    cfg.canvas.base_url = ORIGIN
    cfgmod.save(cfg)
    status = client.get("/api/sync/status", headers=H).json()
    assert status["logged_in"] and status["choices"] and not cfgmod.load().downloads_agreed

    place = tmp_path / "other drive" / "LINJA"
    assert client.post("/api/sync/start", json={"workspace": "relative"}, headers=H).status_code == 422
    (tmp_path / "file").write_text("x")
    assert client.post("/api/sync/start", json={"workspace": str(tmp_path / "file")}, headers=H).status_code == 422
    r = client.post("/api/sync/start", json={"workspace": str(place)}, headers=H)
    assert r.status_code == 202
    done = r.json()
    assert not done["first"] and done["last"]["ok"] and done["choices"] == []
    assert done["progress"]["files"] > 0 and done["progress"]["bytes"] > 0 and done["progress"]["total"] == 1
    assert cfgmod.load().workspace == str(place) and cfgmod.load().downloads_agreed
    assert not (place / ".linja-write-test").exists() and list(place.rglob("Lecture 1.pdf"))
    # Later the courses must not end up in two places.
    r = client.post("/api/sync/start", json={"workspace": str(tmp_path / "third")}, headers=H)
    assert r.status_code == 409 and not (tmp_path / "third").exists()


def test_a_failed_first_download_says_why_and_can_be_repeated(ctx: Any, client: Any) -> None:
    from linja import services
    from linja.settings import config as cfgmod
    from tests.conftest import H

    cfg = cfgmod.load()
    cfg.canvas.base_url = ORIGIN
    cfgmod.save(cfg)
    canvas = ctx.canvas_factory(cfg)
    canvas.auth_fail = True
    r = client.post("/api/sync/start", json={}, headers=H).json()
    assert r["first"] and r["last"]["ok"] is False and r["last"]["auth"] is True
    canvas.auth_fail = False
    assert client.post("/api/sync/start", json={}, headers=H).json()["last"]["ok"] is True
    services._LAST_SYNC.clear()
