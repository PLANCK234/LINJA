"""One login that lasts (REQUIREMENTS §7 登录一次, ARCHITECTURE §6 会话续期): the session is
renewed as long as the computer is used, a doubtful answer is checked before anyone is told, and
a session that is really lost is mentioned once."""

from __future__ import annotations

import sqlite3
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from linja.core import todos
from linja.core.db import record_event, utcnow
from linja.i18n import t

RENEW_EVERY = timedelta(minutes=30)
TELL_AFTER = timedelta(minutes=10)  # the shell tries to get back in on its own first
CHECK_AGAIN_S = 2.0

_LOST = "canvas-session-lost"
_RENEWED = "canvas-session-renewed"
ISO = "%Y-%m-%dT%H:%M:%SZ"


def _mark(conn: sqlite3.Connection, key: str) -> datetime | None:
    row = conn.execute("SELECT fired_at FROM job_mark WHERE key = ?", (key,)).fetchone()
    return datetime.strptime(row[0], ISO).replace(tzinfo=UTC) if row else None


def _set_mark(conn: sqlite3.Connection, key: str, at: datetime) -> None:
    conn.execute(
        "INSERT INTO job_mark (key, fired_at) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET fired_at = excluded.fired_at",
        (key, at.strftime(ISO)),
    )


def lost_since(conn: sqlite3.Connection) -> datetime | None:
    return _mark(conn, _LOST)


def really_lost(client: Any) -> bool:
    """Canvas has refused something: does it no longer know us, or was it something else?"""
    if client.signed_in():
        return False
    time.sleep(CHECK_AGAIN_S)
    return not client.signed_in()


def lost(conn: sqlite3.Connection, detail: str = "", now: datetime | None = None) -> None:
    """Recorded once; the event is what makes the shell try to get back in."""
    if lost_since(conn) is None:
        _set_mark(conn, _LOST, now or datetime.now(UTC))
        record_event(conn, "canvas_session_lost", detail=detail)


def restored(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    """Canvas has answered as it should. True when the session had been lost."""
    _set_mark(conn, _RENEWED, now or datetime.now(UTC))
    was = conn.execute("DELETE FROM job_mark WHERE key = ?", (_LOST,)).rowcount > 0
    conn.execute(
        "UPDATE todo SET status = 'done', resolved_at = ? WHERE kind = ? AND status = 'open'",
        (utcnow(), todos.Kind.CONNECTION),
    )
    if was:
        conn.execute("DELETE FROM job_mark WHERE key = 'sync'")  # what was missed comes now
        record_event(conn, "canvas_session_restored")
    return was


def renewal_due(conn: sqlite3.Connection, now: datetime) -> bool:
    last = _mark(conn, _RENEWED)
    return last is None or not timedelta(0) <= now - last < RENEW_EVERY


def keep(conn: sqlite3.Connection, client: Any, now: datetime) -> str:
    """The regular visit: "kept", "lost", or "" when nothing is due."""
    if not renewal_due(conn, now):
        return ""
    _set_mark(conn, _RENEWED, now)  # first: trouble is not retried every minute
    if client.signed_in() or not really_lost(client):
        restored(conn, now)
        return "kept"
    lost(conn, "renewal", now)
    return "lost"


def tell(conn: sqlite3.Connection, now: datetime) -> bool:
    """One item for the student, once nothing else has helped. Dismissed, it stays away until
    the next time the session is lost."""
    # Earlier versions raised a blocking item at the first 401 and only a good sync closed it:
    # it could stay for days, blocking submissions, after the login was long back or gone.
    # The session's own record decides now; those old items step aside.
    conn.execute(
        "UPDATE todo SET status = 'superseded', resolved_at = ? "
        "WHERE kind = ? AND level = 'blocking' AND status = 'open'",
        (utcnow(), todos.Kind.CONNECTION),
    )
    since = lost_since(conn)
    if since is None or now - since < TELL_AFTER:
        return False
    if conn.execute(
        "SELECT 1 FROM todo WHERE kind = ? AND (status = 'open' OR created_at >= ?)",
        (todos.Kind.CONNECTION, since.strftime(ISO)),
    ).fetchone():
        return False
    todos.add(conn, todos.NewTodo(todos.Kind.CONNECTION, "info", t("todo.connection_expired")))
    return True
