"""Teacher review of any version on request, typically the student's own
(REQUIREMENTS §3.8: "可请 Teacher 批改"). Requests are queued in ``review_request`` and
processed by the background executor, so the API never blocks on an AI call.

The review uses the grading criteria Main quoted in the latest run, when there is one.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from linja.backends import BackendError, ChatBackend
from linja.core.db import record_event, utcnow
from linja.packs import loader
from linja.roles import teacher as teacher_role
from linja.roles.orchestrator import deliverable_sections, manifest_of


class ReviewRequestError(Exception):
    pass


def request(conn: sqlite3.Connection, artifact_id: int) -> int:
    if conn.execute("SELECT 1 FROM artifact WHERE id = ?", (artifact_id,)).fetchone() is None:
        raise ReviewRequestError(f"version {artifact_id} not found")
    pending = conn.execute(
        "SELECT id FROM review_request WHERE artifact_id = ? AND status = 'pending'", (artifact_id,)
    ).fetchone()
    if pending is not None:
        return int(pending["id"])  # one pending request per version is enough
    cur = conn.execute(
        "INSERT INTO review_request (artifact_id, status, requested_at) VALUES (?, 'pending', ?)",
        (artifact_id, utcnow()),
    )
    rid = int(cur.lastrowid or 0)
    record_event(conn, "review_requested", "artifact", artifact_id, request_id=rid)
    return rid


def process_one(conn: sqlite3.Connection, chat: ChatBackend, packs_dir: Path) -> int | None:
    """Handle the oldest pending request. Returns its id, or None if there was none."""
    req = conn.execute("SELECT * FROM review_request WHERE status = 'pending' ORDER BY id LIMIT 1").fetchone()
    if req is None:
        return None
    try:
        _review(conn, chat, packs_dir, int(req["artifact_id"]))
        conn.execute("UPDATE review_request SET status = 'done', finished_at = ? WHERE id = ?", (utcnow(), req["id"]))
    except (BackendError, loader.PackError, OSError, ReviewRequestError) as err:
        conn.execute(
            "UPDATE review_request SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
            (f"{type(err).__name__}: {err}"[:300], utcnow(), req["id"]),
        )
        record_event(conn, "review_failed", "artifact", req["artifact_id"], error=str(err)[:300])
    return int(req["id"])


def _review(conn: sqlite3.Connection, chat: ChatBackend, packs_dir: Path, artifact_id: int) -> None:
    art = conn.execute(
        "SELECT ar.*, a.dir FROM artifact ar JOIN assignment a ON a.id = ar.assignment_id WHERE ar.id = ?",
        (artifact_id,),
    ).fetchone()
    if art is None:
        raise ReviewRequestError(f"version {artifact_id} disappeared")
    adir, vdir = Path(art["dir"]), Path(art["path"])
    if not vdir.is_dir():
        raise ReviewRequestError(f"version folder missing: {vdir}")

    last_run = conn.execute(
        "SELECT id, pack_id FROM run WHERE assignment_id = ? AND pack_id IS NOT NULL ORDER BY id DESC LIMIT 1",
        (art["assignment_id"],),
    ).fetchone()
    criteria = ""
    if last_run is not None:
        analysis = adir / ".linja" / "runs" / str(last_run["id"]) / "analysis.json"
        if analysis.is_file():
            quotes = json.loads(analysis.read_text("utf-8")).get("rubric_excerpts", [])
            criteria = "\n\n".join(q["quote"] for q in quotes)
    available = loader.available(packs_dir)
    pack_id = last_run["pack_id"] if last_run is not None and last_run["pack_id"] in available else "general"
    pack = loader.load(packs_dir, pack_id)

    sections = [("Assignment", (adir / "source" / "assignment.md").read_text("utf-8", errors="replace"))]
    if criteria:
        sections.append(("Grading criteria", criteria))
    sections.append(("Files in the submission draft", "\n".join(str(m["path"]) for m in manifest_of(vdir))))
    sections += deliverable_sections(vdir)

    result = teacher_role.review(chat, sections, pack.review)
    rounds = conn.execute("SELECT COUNT(*) FROM review WHERE artifact_id = ?", (artifact_id,)).fetchone()[0]
    conn.execute(
        "INSERT INTO review (artifact_id, run_id, round, estimated_score, needs_revision, summary, issues_json, "
        "created_at) VALUES (?, NULL, ?, ?, ?, ?, ?, ?)",
        (
            artifact_id,
            int(rounds) + 1,
            result.estimated_score,
            int(result.needs_revision),
            result.summary,
            json.dumps(result.issues, ensure_ascii=False),
            utcnow(),
        ),
    )
    record_event(conn, "teacher_reviewed", "artifact", artifact_id, origin=art["origin"], user_request=True)
