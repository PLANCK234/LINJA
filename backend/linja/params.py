"""The learning rules as parameters (REQUIREMENTS §4.1 Main 能调控软件, ARCHITECTURE §7 Main 调控).

What used to be constants in the code is listed here with its default and its range. Main may
change these with an ``adjust`` action, the student in the settings; every change is recorded
and can be undone. Main never touches credentials, submission, fallback, Canvas, or loosens the
usage limits: those are not parameters and not on the list of settings it may change.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

from linja.core.db import record_event, utcnow


@dataclass(frozen=True)
class Param:
    default: Any
    kind: str  # "int" | "intlist" | "langs"
    lo: int = 0
    hi: int = 0
    group: str = "learning"


# The code that reads each one says where (grep for the key).
PARAMS: dict[str, Param] = {
    "lesson.minutes": Param(40, "int", 15, 120),  # how long one lesson is meant to take
    "lessons.ahead": Param(6, "int", 1, 60),  # lessons prepared ahead of the student (points, questions)
    "lessons.max": Param(20, "int", 3, 60),  # most lessons a course of one's own is cut into (owner, 2026-11-28)
    # Knowledge points per deck (per lesson of a book): 0, as many as the material teaches (owner,
    # 2026-11-28: "有多少知识点就提取多少"); a number only if Main or the student sets one.
    "points.per_file": Param(0, "int", 0, 60),
    "questions.per_file": Param(30, "int", 5, 100),  # active questions per deck (per lesson)
    "questions.per_point": Param(4, "int", 1, 12),  # active questions per knowledge point
    "review.days": Param([1, 2, 4, 7, 15], "intlist", 1, 120),  # spaced review intervals
    "code.languages": Param(["python", "cpp"], "langs"),  # what code questions are written in by default
    "collect.max_mb": Param(50, "int", 1, 300, "collect"),  # one file the Searcher's finds may be
    "collect.max_files": Param(60, "int", 1, 300, "collect"),  # files fetched for a course at a time
}
LANGS = ("python", "cpp", "c", "java", "javascript")


class ParamError(ValueError):
    pass


def check(key: str, value: Any) -> Any:
    """The value as stored, or ParamError saying what is wrong."""
    spec = PARAMS.get(key)
    if spec is None:
        raise ParamError(f"unknown parameter {key}")
    if spec.kind == "int":
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ParamError(f"{key} must be a number")
        try:
            n = int(float(value))
        except ValueError as err:
            raise ParamError(f"{key} must be a number") from err
        if not spec.lo <= n <= spec.hi:
            raise ParamError(f"{key} must be between {spec.lo} and {spec.hi}")
        return n
    if spec.kind == "intlist":
        if not isinstance(value, list) or not 1 <= len(value) <= 10:
            raise ParamError(f"{key} must be a list of 1 to 10 numbers")
        days = [check_int(key, v, spec) for v in value]
        if days != sorted(days):
            raise ParamError(f"{key} must be in increasing order")
        return days
    if not isinstance(value, list) or not value or any(v not in LANGS for v in value):
        raise ParamError(f"{key} must be a list of: {', '.join(LANGS)}")
    return list(dict.fromkeys(value))


def check_int(key: str, v: Any, spec: Param) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not spec.lo <= v <= spec.hi:
        raise ParamError(f"{key}: each value must be a whole number between {spec.lo} and {spec.hi}")
    return v


def get(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value FROM param WHERE key = ?", (key,)).fetchone()
    if row is None:
        return PARAMS[key].default
    try:
        return check(key, json.loads(row["value"]))
    except (ParamError, json.JSONDecodeError):
        return PARAMS[key].default  # a value from an older LINJA that no longer fits


def set_value(conn: sqlite3.Connection, key: str, value: Any, by: str, why: str = "") -> dict[str, Any]:
    """Change one parameter. ``by``: "main" or "user". Main may not undo the student's choice."""
    value = check(key, value)
    row = conn.execute("SELECT value, set_by FROM param WHERE key = ?", (key,)).fetchone()
    if by == "main" and row is not None and row["set_by"] == "user":
        raise ParamError(f"{key} was set by the student; Main leaves it")
    old = row["value"] if row is not None else None
    new = json.dumps(value)
    now = utcnow()
    conn.execute(
        "INSERT INTO param (key, value, set_by, why, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, set_by = excluded.set_by, why = excluded.why, "
        "updated_at = excluded.updated_at",
        (key, new, by, why[:300], now),
    )
    cur = conn.execute(
        "INSERT INTO param_change (key, old, new, set_by, why, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (key, old, new, by, why[:300], now),
    )
    record_event(conn, "param_changed", key=key, by=by)
    return {"id": int(cur.lastrowid or 0), "key": key, "value": value}


def adjust(conn: sqlite3.Connection, actions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Main's ``adjust`` actions: the ones that pass are applied, the others explained."""
    done: list[dict[str, Any]] = []
    refused: list[str] = []
    for a in actions[:10]:
        key = str(a.get("key", ""))
        try:
            # Fixed-format answers give every value as JSON text: "40", "[1, 3, 7]", "[\"python\"]".
            raw = a.get("value")
            value = json.loads(raw) if isinstance(raw, str) else raw
            done.append(set_value(conn, key, value, "main", str(a.get("why", ""))))
        except (ParamError, json.JSONDecodeError, KeyError) as err:
            refused.append(f"{key}: {err}")
    return done, refused


def undo(conn: sqlite3.Connection, change_id: int) -> None:
    row = conn.execute("SELECT * FROM param_change WHERE id = ?", (change_id,)).fetchone()
    if row is None:
        raise ParamError(f"no change {change_id}")
    if row["undone"]:
        return
    now = utcnow()
    if row["old"] is None:
        conn.execute("DELETE FROM param WHERE key = ?", (row["key"],))
    else:
        conn.execute(
            "UPDATE param SET value = ?, set_by = 'user', why = 'undone', updated_at = ? WHERE key = ?",
            (row["old"], now, row["key"]),
        )
    conn.execute("UPDATE param_change SET undone = 1 WHERE id = ?", (change_id,))
    record_event(conn, "param_changed", key=row["key"], by="user", undone=True)


def listing(conn: sqlite3.Connection) -> dict[str, Any]:
    stored = {r["key"]: r for r in conn.execute("SELECT * FROM param")}
    params = []
    for key, spec in PARAMS.items():
        r = stored.get(key)
        params.append(
            {
                "key": key,
                "group": spec.group,
                "value": get(conn, key),
                "default": spec.default,
                "kind": spec.kind,
                "min": spec.lo,
                "max": spec.hi,
                "by": r["set_by"] if r is not None else "default",
                "why": r["why"] if r is not None else "",
                "at": r["updated_at"] if r is not None else None,
            }
        )
    changes = [
        {
            "id": r["id"],
            "key": r["key"],
            "old": json.loads(r["old"]) if r["old"] is not None else None,
            "new": json.loads(r["new"]),
            "by": r["set_by"],
            "why": r["why"],
            "undone": bool(r["undone"]),
            "at": r["created_at"],
        }
        for r in conn.execute("SELECT * FROM param_change ORDER BY id DESC LIMIT 50")
    ]
    return {"params": params, "changes": changes, "languages": list(LANGS)}


def described(conn: sqlite3.Connection) -> str:
    """The parameters for Main's prompts: key, value, range."""
    lines = []
    for key, spec in PARAMS.items():
        rng = f"{spec.lo}-{spec.hi}" if spec.kind != "langs" else ", ".join(LANGS)
        lines.append(f"- {key} = {json.dumps(get(conn, key))} (allowed: {rng})")
    return "\n".join(lines)
