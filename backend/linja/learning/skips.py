"""Skipping a knowledge point (REQUIREMENTS §4.10.2, owner 2026-11-26).

The student says a point is known, unimportant or out of date: its questions leave every
practice and the mistake book, the Coach writes no more of them, and the point is listed in the
library of skipped points until the student restores it. Its questions are kept as
``retired = 2`` (every query for active questions asks for ``retired = 0``), so restoring brings
back exactly those; answers and history stay.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from linja.core.db import record_event, utcnow

REASONS = ("known", "unimportant", "outdated")


class SkipError(ValueError):
    pass


def _point(conn: sqlite3.Connection, point_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM knowledge_point WHERE id = ?", (point_id,)).fetchone()
    if row is None:
        raise LookupError(f"knowledge point {point_id}")
    return row


def skip(conn: sqlite3.Connection, point_id: int, reason: str) -> dict[str, Any]:
    if reason not in REASONS:
        raise SkipError(f"reason must be one of {', '.join(REASONS)}")
    kp = _point(conn, point_id)
    conn.execute(
        "INSERT INTO point_skip (knowledge_point_id, reason, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT (knowledge_point_id) DO UPDATE SET reason = excluded.reason",
        (point_id, reason, utcnow()),
    )
    ids = [int(r[0]) for r in conn.execute("SELECT id FROM question WHERE knowledge_point_id = ?", (point_id,))]
    if ids:
        marks = ",".join("?" for _ in ids)
        conn.execute(f"UPDATE question SET retired = 2 WHERE retired = 0 AND id IN ({marks})", ids)
        # Out of the mistake book too: the student decided not to practise it.
        conn.execute(f"DELETE FROM review_item WHERE question_id IN ({marks})", ids)
    record_event(conn, "point_skipped", "course", int(kp["course_id"]), point=point_id, reason=reason)
    return {"point": point_id, "reason": reason, "questions": len(ids)}


def restore(conn: sqlite3.Connection, point_id: int) -> None:
    kp = _point(conn, point_id)
    conn.execute("DELETE FROM point_skip WHERE knowledge_point_id = ?", (point_id,))
    conn.execute("UPDATE question SET retired = 0 WHERE knowledge_point_id = ? AND retired = 2", (point_id,))
    record_event(conn, "point_skipped", "course", int(kp["course_id"]), point=point_id, restored=True)


def listing(conn: sqlite3.Connection, course_id: int | None = None, q: str = "") -> list[dict[str, Any]]:
    """The library of skipped points, newest first; ``q`` searches titles and bodies."""
    sql = (
        "SELECT s.reason, s.created_at, k.id, k.title, k.chapter, k.body, k.course_id, c.code, c.name, "
        "(SELECT COUNT(*) FROM question x WHERE x.knowledge_point_id = k.id) AS questions "
        "FROM point_skip s JOIN knowledge_point k ON k.id = s.knowledge_point_id JOIN course c ON c.id = k.course_id "
        "WHERE 1 = 1"
    )
    args: list[Any] = []
    if course_id is not None:
        sql += " AND k.course_id = ?"
        args.append(course_id)
    if q.strip():
        sql += " AND (k.title LIKE ? OR k.body LIKE ? OR k.chapter LIKE ?)"
        like = f"%{q.strip()}%"
        args += [like, like, like]
    sql += " ORDER BY s.created_at DESC, k.id DESC LIMIT 500"
    return [
        {
            "point": r["id"],
            "title": r["title"],
            "chapter": r["chapter"],
            "course_id": r["course_id"],
            "course": r["code"] or r["name"],
            "reason": r["reason"],
            "at": r["created_at"],
            "questions": r["questions"],
        }
        for r in conn.execute(sql, args)
    ]


def skipped_ids(conn: sqlite3.Connection, point_ids: list[int]) -> set[int]:
    if not point_ids:
        return set()
    marks = ",".join("?" for _ in point_ids)
    return {
        int(r[0])
        for r in conn.execute(
            f"SELECT knowledge_point_id FROM point_skip WHERE knowledge_point_id IN ({marks})", point_ids
        )
    }
