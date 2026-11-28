"""The Coach's detailed explanation of one question (REQUIREMENTS §4.10 让 Coach 讲详细, owner
2026-11-28: when the explanation that comes with a question is not enough, the Coach explains it
step by step). One explanation per question, the latest kept; written in the background."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from linja import prompts
from linja.backends import ChatBackend
from linja.core.db import record_event, utcnow
from linja.packs.loader import data_block

ASKED_CHARS = 500
TEXT_CHARS = 12_000


def request(conn: sqlite3.Connection, qid: int, asked: str) -> None:
    """Mark the explanation as being written (the page shows the Coach at work)."""
    conn.execute(
        "INSERT INTO question_explain (question_id, status, text, asked, updated_at) VALUES (?, 'pending', '', ?, ?) "
        "ON CONFLICT (question_id) DO UPDATE SET status = 'pending', asked = excluded.asked, "
        "updated_at = excluded.updated_at",
        (qid, asked.strip()[:ASKED_CHARS], utcnow()),
    )


def write(conn: sqlite3.Connection, qid: int, coach: ChatBackend, language: str, practice_id: int | None = None) -> str:
    """Ask the Coach (coach/explain.md) and keep its answer. The question, its answer and the
    material are data; what the student asked is theirs, outside the data."""
    q = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
    if q is None:
        raise LookupError(f"question {qid}")
    asked_row = conn.execute("SELECT asked FROM question_explain WHERE question_id = ?", (qid,)).fetchone()
    asked = str(asked_row["asked"]) if asked_row else ""
    point = conn.execute("SELECT title, body FROM knowledge_point WHERE id = ?", (q["knowledge_point_id"],)).fetchone()
    attempt = conn.execute(
        "SELECT answer, revealed FROM attempt WHERE question_id = ? AND (? IS NULL OR practice_id = ?) "
        "ORDER BY id DESC LIMIT 1",
        (qid, practice_id, practice_id),
    ).fetchone()
    options = json.loads(q["options_json"] or "[]")
    sections = [
        ("Question", q["stem"] + ("\n" + "\n".join(f"{i + 1}. {o}" for i, o in enumerate(options)) if options else "")),
        ("Reference answer", str(q["answer"])),
        ("The explanation it came with", str(q["explanation"] or "(none)")),
    ]
    if point is not None:
        sections.append(("Knowledge point", f"{point['title']}\n{point['body']}"))
    if attempt is not None and str(attempt["answer"]).strip() and not attempt["revealed"]:
        sections.append(("The student's answer", str(attempt["answer"])))
    _, block = data_block(sections)
    told = f"\n\n## What the student asks (trusted)\n\n{asked}\n" if asked else ""
    result = coach.complete(f"{prompts.coach('explain', language=language)}{told}\n\n{block}\n")
    text = str(result.text or "").strip()
    if not text:
        raise ValueError("the explanation came back empty")
    conn.execute(
        "UPDATE question_explain SET status = 'done', text = ?, updated_at = ? WHERE question_id = ?",
        (text[:TEXT_CHARS], utcnow(), qid),
    )
    record_event(conn, "question_explained", "question", qid)
    return text


def fail(conn: sqlite3.Connection, qid: int, error: str) -> None:
    conn.execute(
        "UPDATE question_explain SET status = 'failed', text = ?, updated_at = ? WHERE question_id = ?",
        (error[:300], utcnow(), qid),
    )


def view(conn: sqlite3.Connection, qid: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM question_explain WHERE question_id = ?", (qid,)).fetchone()
    return None if row is None else {"status": row["status"], "text": row["text"], "asked": row["asked"]}
