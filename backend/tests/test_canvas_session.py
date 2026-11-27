"""One login that lasts: renewal, doubtful answers, and telling once (ARCHITECTURE §6 会话续期)."""

import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import canvas_session, pet, services
from linja.core import todos
from linja.scheduler.scheduler import Scheduler
from linja.settings import secrets
from linja.sources.canvas_api import CanvasClient, CanvasError, ErrorKind, Response, renewed_cookie
from tests.conftest import H, LimitedMemoryKeyring

ORIGIN = "https://school.example.edu"
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
JSON = {"content-type": "application/json; charset=utf-8"}
MINUTE = timedelta(minutes=1)


class Server:
    """Answers with what it is told to, and remembers the cookies it was sent."""

    def __init__(self, *answers: Response) -> None:
        self.answers = list(answers)
        self.sent: list[str] = []

    def __call__(self, url: str, headers: dict[str, str]) -> Response:
        self.sent.append(headers.get("Cookie", ""))
        r = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return Response(r.status, r.headers, r.body, r.url or url, r.set_cookies)


def ok(*set_cookies: str, body: bytes = b'{"id": 1}') -> Response:
    return Response(200, JSON, body, "", set_cookies)


REFUSED = Response(401, JSON, b"{}", "", ("canvas_session=anonymous; path=/",))


@pytest.fixture(autouse=True)
def _at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(canvas_session, "CHECK_AGAIN_S", 0)


def test_cookies_are_merged_and_never_taken_away() -> None:
    now = "canvas_session=a=b.c; log_session_id=1; _csrf_token=x"
    got = renewed_cookie(
        now,
        (
            "canvas_session=new.d; path=/; secure; HttpOnly; expires=Fri, 27 Nov 2026 12:00:00 GMT",
            "_csrf_token=y; path=/",
            "log_session_id=; Max-Age=0",
            "other=1; Max-Age=0",
            "broken",
        ),
    )
    assert got == "canvas_session=new.d; log_session_id=1; _csrf_token=y"


def test_the_renewed_session_is_used_and_kept() -> None:
    kept: list[tuple[str, str]] = []
    server = Server(
        ok("_csrf_token=2; path=/"),
        ok("canvas_session=new; path=/", "_csrf_token=3; path=/"),
        ok(),
    )
    c = CanvasClient(ORIGIN, "cookie", "canvas_session=old; _csrf_token=1", server, lambda a, b: kept.append((a, b)))
    for _ in range(3):
        assert c.signed_in()
    # Another CSRF token alone is not worth writing to the keychain.
    assert kept == [("canvas_session=old; _csrf_token=1", "canvas_session=new; _csrf_token=3")]
    assert server.sent[-1] == "canvas_session=new; _csrf_token=3"


@pytest.mark.parametrize(
    "answer",
    [
        REFUSED,
        Response(200, {"content-type": "text/html"}, b"<html>", "", ("canvas_session=anonymous",)),
        Response(200, JSON, b"{}", "https://files.example.org/x", ("canvas_session=theirs",)),
    ],
)
def test_nobody_elses_session_is_taken_over(answer: Response) -> None:
    kept: list[Any] = []
    c = CanvasClient(ORIGIN, "cookie", "canvas_session=mine", Server(answer), lambda a, b: kept.append(b))
    try:
        c.get_json("/api/v1/courses")
    except CanvasError:
        pass
    assert kept == [] and c._secret == "canvas_session=mine"


def test_a_token_is_never_changed() -> None:
    c = CanvasClient(ORIGIN, "token", "secret-token", Server(ok("canvas_session=x")), lambda a, b: pytest.fail("no"))
    assert c.signed_in() and c._secret == "secret-token"


def test_what_is_not_a_lost_login() -> None:
    def client(answer: Response) -> CanvasClient:
        return CanvasClient(ORIGIN, "cookie", "canvas_session=x", Server(answer))

    assert not client(REFUSED).signed_in()
    # The school's login page, somewhere else.
    page = {"content-type": "text/html"}
    assert not client(Response(200, page, b"<html>", "https://sso.example.org/login")).signed_in()
    # Canvas itself answering with a page: maintenance or a fault.
    with pytest.raises(CanvasError) as err:
        client(Response(200, page, b"<html>", "")).signed_in()
    assert err.value.kind is ErrorKind.PROTOCOL
    with pytest.raises(CanvasError):
        client(Response(503, page, b"<html>", "")).signed_in()


def test_replace_keeps_a_newer_login_and_a_logout(fake_keyring: LimitedMemoryKeyring) -> None:
    secrets.set("canvas", "one" * 900)
    assert secrets.replace("canvas", "one" * 900, "two" * 800)
    assert secrets.get("canvas") == "two" * 800
    assert not secrets.replace("canvas", "one" * 900, "three")
    secrets.delete("canvas")
    assert not secrets.replace("canvas", "two" * 800, "three") and secrets.get("canvas") is None


def test_a_reader_never_sees_a_half_written_secret(fake_keyring: LimitedMemoryKeyring) -> None:
    secrets.set("canvas", "a" * 3000)
    stop = threading.Event()
    seen: set[Any] = set()

    def read() -> None:
        while not stop.is_set():
            seen.add(secrets.get("canvas"))

    thread = threading.Thread(target=read)
    thread.start()
    for i in range(200):
        secrets.set("canvas", "ab"[i % 2] * 3000)
    stop.set()
    thread.join()
    assert seen <= {"a" * 3000, "b" * 3000}


# ---------------------------------------------------------------- the scheduler's part


class Fake:
    def __init__(self) -> None:
        self.signed: bool | Exception = True
        self.asked = 0

    def signed_in(self) -> bool:
        self.asked += 1
        if isinstance(self.signed, Exception):
            raise self.signed
        return self.signed


def _connection_items(conn: sqlite3.Connection) -> list[Any]:
    return [r for r in todos.open_todos(conn) if r["kind"] == "connection"]


def test_the_regular_visit(conn: sqlite3.Connection) -> None:
    fake = Fake()
    assert canvas_session.keep(conn, fake, NOW) == "kept"
    assert canvas_session.keep(conn, fake, NOW + 10 * MINUTE) == "" and fake.asked == 1
    assert canvas_session.keep(conn, fake, NOW + 31 * MINUTE) == "kept"
    # A clock that was set back does not stop it.
    assert canvas_session.keep(conn, fake, NOW - timedelta(days=2)) == "kept"


def test_lost_told_once_dismissed_and_restored(conn: sqlite3.Connection) -> None:
    now = datetime.now(UTC)
    fake = Fake()
    fake.signed = False
    assert canvas_session.keep(conn, fake, now) == "lost"
    assert canvas_session.keep(conn, fake, now + 31 * MINUTE) == "lost"
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'canvas_session_lost'").fetchone()[0] == 1
    assert not canvas_session.tell(conn, now + 5 * MINUTE)
    assert canvas_session.tell(conn, now + 11 * MINUTE)
    (item,) = _connection_items(conn)
    assert item["level"] == "info"
    assert not canvas_session.tell(conn, now + 60 * MINUTE)
    todos.resolve(conn, item["id"])
    assert not canvas_session.tell(conn, now + timedelta(hours=9)), "dismissed is dismissed"

    conn.execute("INSERT INTO job_mark (key, fired_at) VALUES ('sync', '2026-11-26T00:00:00Z')")
    fake.signed = True
    assert canvas_session.keep(conn, fake, now + timedelta(hours=10)) == "kept"
    assert canvas_session.lost_since(conn) is None
    assert conn.execute("SELECT 1 FROM job_mark WHERE key = 'sync'").fetchone() is None
    assert conn.execute("SELECT 1 FROM event WHERE type = 'canvas_session_restored'").fetchone()


def test_a_refusal_that_passes_is_not_a_loss(conn: sqlite3.Connection) -> None:
    class Flaky(Fake):
        def signed_in(self) -> bool:
            self.asked += 1
            return self.asked > 1

    assert canvas_session.keep(conn, Flaky(), NOW) == "kept"
    assert canvas_session.lost_since(conn) is None


def test_the_pet_does_not_hold_up_a_sheet_for_it(conn: sqlite3.Connection) -> None:
    todos.add(conn, todos.NewTodo(todos.Kind.CONNECTION, "blocking", "old wording"))
    assert pet.pet_state(conn).state == "idle"


def test_scheduler_renews_and_stops_syncing_while_lost(ctx: services.Context, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = ctx.load_config()
    cfg.canvas.base_url, cfg.canvas.auth, cfg.downloads_agreed = ORIGIN, "cookie", True
    ctx.save_config(cfg)
    fake = Fake()
    ctx.canvas_factory = lambda _: fake  # type: ignore[assignment, return-value]
    synced: list[int] = []
    monkeypatch.setattr(services, "sync", lambda *a, **k: synced.append(1))
    at = [datetime.now(UTC)]
    s = Scheduler(ctx, clock=lambda: at[0])
    assert "session:kept" in s.tick() and synced == [1]

    at[0] += timedelta(hours=7)
    fake.signed = CanvasError(ErrorKind.NETWORK, "no network")
    s.tick()
    with ctx.connect() as conn:
        assert canvas_session.lost_since(conn) is None, "no network says nothing about the login"
    at[0] += timedelta(hours=7)
    fake.signed = False
    n = len(synced)
    assert "session:lost" in s.tick() and len(synced) == n
    at[0] += 11 * MINUTE
    assert "session:told" in s.tick()
    fake.signed = True
    at[0] += 31 * MINUTE
    log = s.tick()
    assert "session:kept" in log and "sync" in log


def test_settings_and_status_say_the_same(client: TestClient, ctx: services.Context) -> None:
    client.put("/api/settings", headers=H, json={"canvas.base_url": ORIGIN, "canvas.auth": "cookie"})
    cfg = ctx.load_config()
    cfg.canvas.base_url = ORIGIN
    ctx.save_config(cfg)
    assert client.get("/api/settings", headers=H).json()["canvas"]["lost"] is False
    with ctx.connect() as conn:
        canvas_session.lost(conn)
    assert client.get("/api/settings", headers=H).json()["canvas"]["lost"] is True
    assert client.get("/api/sync/status", headers=H).json()["lost"] is True


def test_an_old_blocking_login_item_steps_aside(conn: sqlite3.Connection) -> None:
    """Earlier versions raised a blocking item at the first 401; it stayed for days (2026-11-26)."""
    old = todos.add(conn, todos.NewTodo(todos.Kind.CONNECTION, "blocking", "Canvas login expired"))
    canvas_session.tell(conn, datetime.now(UTC))
    assert conn.execute("SELECT status FROM todo WHERE id = ?", (old,)).fetchone()[0] == "superseded"
