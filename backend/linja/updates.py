"""What the desktop shell knows about new versions (REQUIREMENTS §9.1, ARCHITECTURE §14.1).

The shell looks, downloads and installs; this only passes its word to the pages. In memory:
after a restart the shell says it again."""

from __future__ import annotations

import sqlite3
from typing import Any

from linja import __version__

STATES = frozenset(
    {"unsupported", "idle", "checking", "latest", "available", "downloading", "installing", "failed"}
)  # fmt: skip

_known: dict[str, Any] = {}


def _text(value: Any, limit: int) -> str:
    return str(value or "")[:limit]


def report(data: dict[str, Any]) -> bool:
    """The shell's word. True when the pages should hear of it at once (a new state, not
    another percent)."""
    state = data.get("state")
    if state not in STATES:
        raise ValueError(f"unknown update state {state!r}")
    before = _known.get("state"), _known.get("version")
    percent = data.get("percent")
    _known.clear()
    _known.update(
        state=state,
        version=_text(data.get("version"), 40),
        notes=_text(data.get("notes"), 4000),
        error=_text(data.get("error"), 300),
        repo=_text(data.get("repo"), 120),
        percent=percent if isinstance(percent, int) and 0 <= percent <= 100 else 0,
        can_install=data.get("can_install") is True,
    )
    return before != (state, _known["version"])


def view(conn: sqlite3.Connection) -> dict[str, Any]:
    """For the pages. Without a shell (a browser, a server) there is nothing to update."""
    repo = _known.get("repo", "")
    running = conn.execute("SELECT COUNT(*) FROM run WHERE status = 'running'").fetchone()[0]
    learning = conn.execute("SELECT COUNT(*) FROM learning_batch WHERE status = 'running'").fetchone()[0]
    return {
        "state": "unsupported",
        "version": "",
        "notes": "",
        "error": "",
        "percent": 0,
        "can_install": False,
        **_known,
        "current": __version__,
        "page": f"https://github.com/{repo}/releases/latest" if repo else "",
        "running": int(running) + int(learning),
    }


def forget() -> None:
    _known.clear()
