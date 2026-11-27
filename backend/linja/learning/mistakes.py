"""Manual saves and Coach explanations, independent of answer grading."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from linja.backends import BackendError, ChatBackend
from linja.core.db import record_event, utcnow
from linja.learning import batches, practice, translate
from linja.roles import coach


def request(conn: sqlite3.Connection, qid: int, pid: int | None = None) -> None:
    q = conn.execute("SELECT id FROM question WHERE id = ?", (qid,)).fetchone()
    if q is None:
        raise LookupError(f"question {qid}")
    if pid is not None:
        p = conn.execute("SELECT * FROM practice WHERE id = ?", (pid,)).fetchone()
        if p is None:
            raise LookupError(f"practice {pid}")
        if qid not in json.loads(p["question_ids_json"]):
            raise practice.PracticeError("question is not part of this practice")
        if p["kind"] == "mock" and p["finished_at"] is None:
            raise practice.PracticeError("hand in the mock exam before saving questions")
    elif not conn.execute("SELECT 1 FROM review_item WHERE question_id = ?", (qid,)).fetchone():
        raise practice.PracticeError("question is not in the mistake book")
    # Grading can finish concurrently; the manual marker and review must become visible together.
    conn.execute("SAVEPOINT manual_mistake")
    try:
        _save(conn, qid, pid)
        conn.execute("RELEASE manual_mistake")
    except Exception:
        conn.execute("ROLLBACK TO manual_mistake")
        conn.execute("RELEASE manual_mistake")
        raise


def _save(conn: sqlite3.Connection, qid: int, pid: int | None) -> None:
    now = utcnow()
    due = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    # A retry must not reset the student's repetition progress.
    if pid is not None:
        conn.execute(
            "INSERT INTO review_item (question_id, stage, due_at, streak, graduated, cause, analysis, updated_at) "
            "VALUES (?, 0, ?, 0, 0, 'misconception', '', ?) ON CONFLICT (question_id) DO UPDATE SET "
            "cause = 'misconception', stage = CASE WHEN graduated THEN 0 ELSE stage END, "
            "streak = CASE WHEN graduated THEN 0 ELSE streak END, "
            "due_at = CASE WHEN graduated THEN excluded.due_at ELSE due_at END, graduated = 0",
            (qid, due, now),
        )
    conn.execute(
        "INSERT INTO mistake_detail (question_id, manual, status, updated_at) VALUES (?, ?, 'pending', ?) "
        "ON CONFLICT (question_id) DO UPDATE SET manual = MAX(manual, excluded.manual), "
        "status = CASE WHEN status = 'failed' THEN 'pending' ELSE status END, error = ''",
        (qid, int(pid is not None), now),
    )
    record_event(conn, "mistake_saved", "question", qid)


def detail(conn: sqlite3.Connection, qid: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM mistake_detail WHERE question_id = ?", (qid,)).fetchone()
    if row is None:
        return None
    return {
        "status": row["status"],
        "manual": bool(row["manual"]),
        "summary": row["summary"],
        "lesson": row["lesson"],
        "variants": json.loads(row["variants_json"]),
        "error": row["error"],
        "tr": translate.mistake_tr(conn, row),
    }


def generate(conn: sqlite3.Connection, qid: int, chat: ChatBackend, language: str, scratch: Path | None) -> None:
    row = conn.execute("SELECT status FROM mistake_detail WHERE question_id = ?", (qid,)).fetchone()
    if row is None or row[0] != "pending":
        return
    try:
        q = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
        sections = [("Original question", json.dumps(practice.question_view(q, reveal=True), ensure_ascii=False))]
        point = conn.execute("SELECT * FROM knowledge_point WHERE id = ?", (q["knowledge_point_id"],)).fetchone()
        if point is not None:
            sections.append(
                ("Course knowledge and source", f"{point['title']}\n{point['body']}\n{point['source_hint']}")
            )
        attempt = conn.execute(
            "SELECT * FROM attempt WHERE question_id = ? ORDER BY id DESC LIMIT 1", (qid,)
        ).fetchone()
        if attempt is not None:
            sections.append(("Latest attempt", json.dumps(practice.check_item(conn, attempt), ensure_ascii=False)))
        data, _ = coach.explain_mistake(chat, sections, language)
        variants = data.get("variants", [])
        if not str(data.get("summary", "")).strip() or not str(data.get("lesson", "")).strip() or len(variants) != 2:
            raise BackendError("Coach must return a summary, a lesson and exactly two variants")
        seen = {str(q["stem"]).strip().casefold()}
        for v in variants:
            keep, verified = batches.valid_question(v, scratch)
            stem = str(v.get("stem", "")).strip().casefold()
            if (
                not keep
                or v.get("kind") not in coach.QUESTION_KINDS
                or not str(v.get("explanation", "")).strip()
                or stem in seen
            ):
                raise BackendError("Coach returned an invalid or duplicate variant; retry the explanation")
            seen.add(stem)
            v["verified"] = verified
        conn.execute(
            "UPDATE mistake_detail SET status = 'done', summary = ?, lesson = ?, variants_json = ?, "
            "error = '', updated_at = ? WHERE question_id = ?",
            (data["summary"], data["lesson"], json.dumps(variants, ensure_ascii=False), utcnow(), qid),
        )
        record_event(conn, "mistake_explained", "question", qid)
    except Exception as err:  # noqa: BLE001 - saving succeeded; retain the failure for an explicit retry
        fail(conn, qid, err)


def fail(conn: sqlite3.Connection, qid: int, err: Exception) -> None:
    error = f"{type(err).__name__}: {err}"[:500]
    conn.execute(
        "UPDATE mistake_detail SET status = 'failed', error = ?, updated_at = ? WHERE question_id = ?",
        (error, utcnow(), qid),
    )
    record_event(conn, "mistake_explanation_failed", "question", qid, error=error)
