"""Learning batches (REQUIREMENTS §4.10, ARCHITECTURE §7 "学习循环", §11): when a
course's material changes, an assignment is distilled, or the student asks, the
Coach updates the knowledge base and writes an adaptive number of questions.

Batches are queued in the database and run by the background executor, so a
restart loses nothing. Each batch has a token budget; when it runs out, the most
important material has been handled and the batch ends as ``partial``.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from linja.backends import ChatBackend, Usage
from linja.core.db import record_event, utcnow
from linja.i18n import t
from linja.library.catalog import CATEGORIES
from linja.library.sync import text_of
from linja.roles import coach
from linja.workspace import paths

CHUNK_CHARS = 12_000  # course text per extraction call
POINTS_PER_QUESTION_CALL = 6
# Material that teaches comes first when the budget is short.
_CATEGORY_ORDER = {c: i for i, c in enumerate(("slides", "other", "labs", "syllabus"))}
SKIP_KINDS = {"announcement"}  # administrative; rules already reach Main via the syllabus

Reason = str  # "materials_changed" | "assignment_distilled" | "user"


def request(conn: sqlite3.Connection, course_id: int, reason: Reason, items: list[int | str] | None = None) -> int:
    """Queue work for the Coach. Items are course_file ids or paths of study notes;
    they merge into a batch that has not started yet."""
    pending = conn.execute(
        "SELECT id, files_json FROM learning_batch WHERE course_id = ? AND status = 'pending' ORDER BY id LIMIT 1",
        (course_id,),
    ).fetchone()
    if pending is not None:
        merged = json.loads(pending["files_json"])
        merged += [i for i in items or [] if i not in merged]
        conn.execute("UPDATE learning_batch SET files_json = ? WHERE id = ?", (json.dumps(merged), pending["id"]))
        return int(pending["id"])
    cur = conn.execute(
        "INSERT INTO learning_batch (course_id, reason, status, files_json, created_at) VALUES (?, ?, 'pending', ?, ?)",
        (course_id, reason, json.dumps(items or []), utcnow()),
    )
    record_event(conn, "learning_requested", "course", course_id, reason=reason)
    return int(cur.lastrowid or 0)


def next_pending(conn: sqlite3.Connection) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM learning_batch WHERE status = 'pending' ORDER BY id LIMIT 1"
    ).fetchone()
    return row


def recover_interrupted(conn: sqlite3.Connection) -> None:
    """A batch left 'running' by a crash goes back to the queue (it is idempotent:
    points are upserted by title and files only marked learned at the end)."""
    conn.execute("UPDATE learning_batch SET status = 'pending' WHERE status = 'running'")


def question_target(importance: int, wrong_rate: float, in_assignments: bool) -> int:
    """Adaptive count per knowledge point (ARCHITECTURE §7): 2-5 questions, more for
    important points, points the student gets wrong, and points assignments use."""
    n = 1 + importance  # 2..4
    if wrong_rate >= 0.4 or in_assignments:
        n += 1
    return min(n, 5)


class _Budget:
    def __init__(self, limit: int) -> None:
        self.limit, self.usage = limit, Usage()

    def add(self, u: Usage) -> None:
        self.usage.add(u)

    @property
    def spent(self) -> bool:
        return bool(self.limit) and self.usage.input_tokens + self.usage.output_tokens >= self.limit


def _material(conn: sqlite3.Connection, course: sqlite3.Row, items: list[Any]) -> list[tuple[str, str, int | None]]:
    """(title, text, course_file id) in teaching order; empty texts dropped."""
    cdir = Path(course["dir"])
    out: list[tuple[str, str, int | None, int]] = []
    ids = [int(i) for i in items if isinstance(i, int) or (isinstance(i, str) and i.isdigit())]
    if ids:
        marks = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"SELECT * FROM course_file WHERE id IN ({marks}) AND course_id = ?", (*ids, course["id"])
        ):
            if r["kind"] in SKIP_KINDS:
                continue
            text = text_of(cdir, int(r["id"])).strip()
            if text:
                out.append((r["title"], text, int(r["id"]), _CATEGORY_ORDER.get(r["category"], len(CATEGORIES))))
    for i in items:
        if isinstance(i, str) and not i.isdigit():
            p = Path(i)
            if p.is_file():
                out.append((t("learning.study_source", name=p.parent.parent.name), p.read_text("utf-8"), None, 0))
    out.sort(key=lambda x: x[3])
    return [(a, b, c) for a, b, c, _ in out]


def _chunks(material: list[tuple[str, str, int | None]]) -> list[list[tuple[str, str, int | None]]]:
    chunks: list[list[tuple[str, str, int | None]]] = []
    cur: list[tuple[str, str, int | None]] = []
    size = 0
    for title, text, fid in material:
        for start in range(0, len(text), CHUNK_CHARS):
            piece = text[start : start + CHUNK_CHARS]
            if cur and size + len(piece) > CHUNK_CHARS:
                chunks.append(cur)
                cur, size = [], 0
            cur.append((title if start == 0 else f"{title} ({start // CHUNK_CHARS + 1})", piece, fid))
            size += len(piece)
    if cur:
        chunks.append(cur)
    return chunks


def _upsert_point(conn: sqlite3.Connection, course_id: int, batch_id: int, p: dict[str, Any], fid: int | None) -> int:
    now = utcnow()
    title = p["title"].strip()[:200]
    row = conn.execute(
        "SELECT id FROM knowledge_point WHERE course_id = ? AND title = ?", (course_id, title)
    ).fetchone()
    if row is not None:
        conn.execute(
            "UPDATE knowledge_point SET chapter = ?, body = ?, importance = ?, source_hint = ?, batch_id = ?, "
            "updated_at = ? WHERE id = ?",
            (p["chapter"][:120], p["body"], p["importance"], p["source"][:300], batch_id, now, row["id"]),
        )
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO knowledge_point (course_id, chapter, title, body, importance, source_file_id, source_hint, "
        "batch_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (course_id, p["chapter"][:120], title, p["body"], p["importance"], fid, p["source"][:300], batch_id, now, now),
    )
    return int(cur.lastrowid or 0)


def _wrong_rate(conn: sqlite3.Connection, point_id: int) -> float:
    r = conn.execute(
        "SELECT COUNT(*) AS n, SUM(CASE WHEN at.correct = 0 THEN 1 ELSE 0 END) AS wrong FROM attempt at "
        "JOIN question q ON q.id = at.question_id WHERE q.knowledge_point_id = ? AND at.correct IS NOT NULL",
        (point_id,),
    ).fetchone()
    return (r["wrong"] or 0) / r["n"] if r["n"] else 0.0


def _valid_question(q: dict[str, Any]) -> bool:
    if not q["stem"].strip() or not q["answer"].strip():
        return False
    if q["kind"] == "choice":
        return len(q["options"]) >= 2 and q["answer"].strip() in [o.strip() for o in q["options"]]
    if q["kind"] == "true_false":
        return q["answer"].strip().lower() in ("true", "false")
    return True


def run_batch(
    conn: sqlite3.Connection,
    batch_id: int,
    chat: ChatBackend,
    max_tokens: int = 0,
    language: str | None = None,
    assignment_terms: Callable[[int], str] | None = None,
    should_yield: Callable[[], bool] | None = None,
) -> sqlite3.Row:
    """Run one queued batch with the Coach's backend, a chunk of material at a time.

    Each chunk is finished completely (knowledge points, their questions, files marked
    learned) before the next. Between chunks the batch gives way when ``should_yield``
    says the student is waiting for something (owner, 2026-11-17: the student's
    requests come first); it goes back to 'pending' and later resumes where it left
    off, without redoing finished chunks."""
    language = language or t("ai.output_language")
    batch = conn.execute("SELECT * FROM learning_batch WHERE id = ?", (batch_id,)).fetchone()
    course = conn.execute("SELECT * FROM course WHERE id = ?", (batch["course_id"],)).fetchone()
    course_id = int(course["id"])
    conn.execute("UPDATE learning_batch SET status = 'running' WHERE id = ?", (batch_id,))
    record_event(conn, "learning_started", "course", course_id, batch=batch_id)
    budget = _Budget(max_tokens)
    items = json.loads(batch["files_json"])
    if batch["reason"] == "user" and not items:
        # "Give me more": everything the Coach has not learned yet, else all material.
        rows = (
            conn.execute(
                "SELECT id FROM course_file WHERE course_id = ? AND path IS NOT NULL AND text_chars > 0 "
                "AND (learned_hash IS NULL OR learned_hash != content_hash)",
                (course_id,),
            ).fetchall()
            or conn.execute(
                "SELECT id FROM course_file WHERE course_id = ? AND path IS NOT NULL AND text_chars > 0", (course_id,)
            ).fetchall()
        )
        items = [int(r["id"]) for r in rows]

    status, error = "done", None
    chunks = _chunks(_material(conn, course, items))
    # A long file spans several chunks; it counts as learned only after its last piece.
    pieces_left: dict[int, int] = {}
    for chunk in chunks:
        for _, _, fid in chunk:
            if fid is not None:
                pieces_left[fid] = pieces_left.get(fid, 0) + 1
    try:
        for n, chunk in enumerate(chunks):
            if budget.spent:
                status = "partial"
                break
            if n > 0 and should_yield is not None and should_yield():
                # Give way; the files learned so far are already recorded.
                done = {
                    int(r[0])
                    for r in conn.execute(
                        "SELECT id FROM course_file WHERE course_id = ? AND learned_hash = content_hash", (course_id,)
                    )
                }
                left = [i for i in items if not (isinstance(i, int) or str(i).isdigit()) or int(i) not in done]
                conn.execute(
                    "UPDATE learning_batch SET status = 'pending', files_json = ? WHERE id = ?",
                    (json.dumps(left), batch_id),
                )
                record_event(conn, "learning_paused", "course", course_id, batch=batch_id, left=len(left))
                row: sqlite3.Row = conn.execute("SELECT * FROM learning_batch WHERE id = ?", (batch_id,)).fetchone()
                return row
            titles = [
                r["title"] for r in conn.execute("SELECT title FROM knowledge_point WHERE course_id = ?", (course_id,))
            ]
            points, usage = coach.extract_points(chat, [(a, b) for a, b, _ in chunk], titles, language)
            budget.add(usage)
            fid_of = {a: c for a, _, c in chunk}
            touched: dict[int, None] = {}
            for p in points:
                fid = next((v for k, v in fid_of.items() if k and k in p["source"]), None)
                touched[_upsert_point(conn, course_id, batch_id, p, fid)] = None
            added = 0
            if not budget.spent:
                added = _questions_for(
                    conn, course_id, batch_id, chat, list(touched), language, budget, assignment_terms
                )
            else:
                status = "partial"
            for _, _, fid in chunk:
                if fid is None:
                    continue
                pieces_left[fid] -= 1
                if pieces_left[fid] == 0:
                    conn.execute("UPDATE course_file SET learned_hash = content_hash WHERE id = ?", (fid,))
            conn.execute(
                "UPDATE learning_batch SET points_added = points_added + ?, questions_added = questions_added + ? "
                "WHERE id = ?",
                (len(touched), added, batch_id),
            )
            if status == "partial":
                break
    except Exception as err:  # noqa: BLE001 - recorded on the batch; the executor keeps running
        status, error = "failed", f"{type(err).__name__}: {err}"[:400]

    conn.execute(
        "UPDATE learning_batch SET status = ?, error = ?, usage_json = ?, finished_at = ? WHERE id = ?",
        (status, error, json.dumps(asdict(budget.usage)), utcnow(), batch_id),
    )
    write_knowledge_files(conn, course)
    final: sqlite3.Row = conn.execute("SELECT * FROM learning_batch WHERE id = ?", (batch_id,)).fetchone()
    record_event(
        conn,
        "learning_finished",
        "course",
        course_id,
        batch=batch_id,
        status=status,
        points=final["points_added"],
        questions=final["questions_added"],
    )
    return final


def _questions_for(
    conn: sqlite3.Connection,
    course_id: int,
    batch_id: int,
    chat: ChatBackend,
    point_ids: list[int],
    language: str,
    budget: _Budget,
    assignment_terms: Callable[[int], str] | None,
) -> int:
    """Questions for new or changed points, most important first. Returns how many."""
    order = sorted(
        point_ids,
        key=lambda pid: -conn.execute("SELECT importance FROM knowledge_point WHERE id = ?", (pid,)).fetchone()[0],
    )
    added = 0
    for start in range(0, len(order), POINTS_PER_QUESTION_CALL):
        if budget.spent:
            break
        group = []
        for pid in order[start : start + POINTS_PER_QUESTION_CALL]:
            kp = conn.execute("SELECT * FROM knowledge_point WHERE id = ?", (pid,)).fetchone()
            in_assign = bool(assignment_terms and kp["title"].lower() in assignment_terms(course_id).lower())
            group.append(
                {
                    "id": pid,
                    "title": kp["title"],
                    "body": kp["body"],
                    "count": question_target(kp["importance"], _wrong_rate(conn, pid), in_assign),
                }
            )
        existing = [
            r["stem"][:160]
            for r in conn.execute(
                f"SELECT stem FROM question WHERE knowledge_point_id IN ({','.join('?' for _ in group)})",
                tuple(g["id"] for g in group),
            )
        ]
        questions, usage = coach.make_questions(chat, group, existing, language)
        budget.add(usage)
        by_title = {g["title"]: g for g in group}
        per_point: dict[int, int] = {}
        for q in questions:
            g = by_title.get(q["point"])
            if g is None or not _valid_question(q) or per_point.get(g["id"], 0) >= g["count"]:
                continue
            per_point[g["id"]] = per_point.get(g["id"], 0) + 1
            conn.execute(
                "INSERT INTO question (course_id, knowledge_point_id, kind, stem, options_json, answer, explanation, "
                "difficulty, source_hint, batch_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    course_id,
                    g["id"],
                    q["kind"],
                    q["stem"],
                    json.dumps(q["options"], ensure_ascii=False),
                    q["answer"].strip(),
                    q["explanation"],
                    q["difficulty"],
                    g["title"],
                    batch_id,
                    utcnow(),
                ),
            )
            added += 1
    return added


def write_knowledge_files(conn: sqlite3.Connection, course: sqlite3.Row) -> None:
    """``<course>/知识库/<chapter>.md``: generated, regenerated after every batch (like
    TODO.md). Students keep their own notes elsewhere; this folder is LINJA's view."""
    root = Path(course["dir"]) / t("learning.root")
    points = conn.execute(
        "SELECT kp.*, (SELECT COUNT(*) FROM question q WHERE q.knowledge_point_id = kp.id AND q.retired = 0) AS nq "
        "FROM knowledge_point kp WHERE kp.course_id = ? ORDER BY kp.chapter, kp.importance DESC, kp.title",
        (course["id"],),
    ).fetchall()
    if not points:
        return
    root.mkdir(parents=True, exist_ok=True)
    chapters: dict[str, list[sqlite3.Row]] = {}
    for p in points:
        chapters.setdefault(p["chapter"] or t("learning.no_chapter"), []).append(p)
    for chapter, group in chapters.items():
        lines = [f"# {chapter}", ""]
        for p in group:
            lines += [f"## {p['title']}", "", p["body"].strip(), ""]
            lines.append(f"> {t('learning.md.source', source=p['source_hint'] or '-', n=p['nq'])}")
            lines.append("")
        (root / f"{paths.safe_filename(chapter)}.md").write_text("\n".join(lines), encoding="utf-8")
