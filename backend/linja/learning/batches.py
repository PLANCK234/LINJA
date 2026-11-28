"""Learning batches (REQUIREMENTS §4.10, ARCHITECTURE §7 "学习循环", §11): when a
course's material changes, an assignment is distilled, or the student asks, Main
plans the work and the Coach updates the knowledge base and writes an adaptive
number of questions.

Main's plan (order, focus, skips, question volume, public-course supplements, exam
dates) is advice applied under guard rails here: only listed materials count, the
volume factor is clamped, and without a plan everything is processed in the
default order.

Batches are queued in the database and run by the background executor, so a
restart loses nothing. Each batch has a token budget; when it runs out, the most
important material has been handled and the batch ends as ``partial``.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from linja import params, prompts
from linja.backends import ChatBackend, Usage
from linja.core.db import record_event, utcnow
from linja.i18n import default_language, disk, language_name
from linja.learning import practice, runner
from linja.library.catalog import CATEGORIES
from linja.library.sync import text_of
from linja.roles import coach
from linja.workspace import paths

CHUNK_CHARS = 12_000  # course text per extraction call
POINTS_PER_QUESTION_CALL = 6
# Material that teaches comes first when the budget is short.
_CATEGORY_ORDER = {c: i for i, c in enumerate(("slides", "other", "labs", "syllabus"))}
SKIP_KINDS = {"announcement"}  # administrative; rules already reach Main via the syllabus
# REQUIREMENTS §4.10 每一讲都出题 (owner, 2026-11-21): the Coach learns from slides (and assignment
# notes and supplements); the syllabus and other resources reach Main's plan, not questions.
LEARN_CATEGORIES = {"slides"}
MAX_QUESTIONS_PER_FILE = 30  # owner, 2026-11-22: at most 30 per PPT/PDF unless the student asks
# When the student asks for more (the course chat, "再出一批"), one batch may add this many
# per file and per point on top of what is there; those questions never retire.
ASKED_PER_FILE = 20
ASKED_PER_POINT = 3
_NOT_ASKED = "NOT EXISTS (SELECT 1 FROM learning_batch b WHERE b.id = q.batch_id AND b.reason = 'user')"
MAX_QUESTIONS_PER_POINT = 4  # active questions, earlier batches included


def points_note(cap: int) -> str:
    """What the Coach is told about how many points (owner, 2026-11-28: "有多少知识点就提取多少"; no fixed
    number unless Main or the student set one with points.per_file)."""
    how_many = (
        f"At most {cap} knowledge points per file: the most important ones. "
        if cap
        else "Take every knowledge point the material really teaches, as many as there are: no padding, no "
        "repeats, nothing it only mentions in passing; judge each one's importance honestly. "
    )
    return how_many + (
        "Every lecture gets its own points; do not spend them on course administration (grading, schedule, outcomes)."
    )


SCALE_RANGE = (0.5, 1.5)
MAX_SUPPLEMENTS = 3

Reason = str  # "materials_changed" | "assignment_distilled" | "user"
# (course, materials) -> Main's plan (main.PLAN_SCHEMA) or None. Materials are dicts
# with key, title, category, chars and new.
Planner = Callable[[sqlite3.Row, list[dict[str, Any]]], dict[str, Any] | None]
# (course, supplements) -> ids of external_source rows fetched for them.
Fetcher = Callable[[sqlite3.Row, list[dict[str, str]]], list[int]]


def request(
    conn: sqlite3.Connection,
    course_id: int,
    reason: Reason,
    items: list[int | str] | None = None,
    focus: str = "",
) -> int:
    """Queue work for the Coach. Items are course_file ids or paths of study notes;
    they merge into a batch that has not started yet. ``focus``: what the student
    asked to stress (course chat)."""
    pending = conn.execute(
        "SELECT id, files_json, focus FROM learning_batch WHERE course_id = ? AND status = 'pending' "
        "ORDER BY id LIMIT 1",
        (course_id,),
    ).fetchone()
    if pending is not None:
        merged = json.loads(pending["files_json"])
        merged += [i for i in items or [] if i not in merged]
        joined = "\n".join(x for x in (pending["focus"], focus.strip()) if x)
        conn.execute(
            "UPDATE learning_batch SET files_json = ?, focus = ? WHERE id = ?",
            (json.dumps(merged), joined, pending["id"]),
        )
        return int(pending["id"])
    cur = conn.execute(
        "INSERT INTO learning_batch (course_id, reason, status, files_json, focus, created_at) "
        "VALUES (?, ?, 'pending', ?, ?, ?)",
        (course_id, reason, json.dumps(items or []), focus.strip(), utcnow()),
    )
    record_event(conn, "learning_requested", "course", course_id, reason=reason)
    return int(cur.lastrowid or 0)


STOPPED = "stopped by the student"
HEAD_CHARS = 300  # of each material, shown to Main's learning plan


def stopped(conn: sqlite3.Connection, batch_id: int) -> bool:
    row = conn.execute("SELECT error FROM learning_batch WHERE id = ?", (batch_id,)).fetchone()
    return row is not None and row["error"] == STOPPED


def stop(conn: sqlite3.Connection, course_id: int) -> int:
    """Stop organising a course (REQUIREMENTS §4.10.3 停止): waiting batches end now, a running one
    after the piece it is on (a call already sent cannot be taken back). Returns how many."""
    cur = conn.execute(
        "UPDATE learning_batch SET status = CASE WHEN status = 'pending' THEN 'partial' ELSE status END, "
        "error = ?, finished_at = CASE WHEN status = 'pending' THEN ? ELSE finished_at END "
        "WHERE course_id = ? AND status IN ('pending', 'running')",
        (STOPPED, utcnow(), course_id),
    )
    record_event(conn, "learning_stopped", "course", course_id, batches=cur.rowcount)
    return cur.rowcount


# Work the student asked for, or an assignment needs, runs whatever the course's choice.
ASKED_FOR = ("user", "assignment_distilled")


def next_pending(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """The next batch to run: only for courses the student chose to organise (REQUIREMENTS §4.10
    先问整理哪些课); a course not chosen keeps its batch waiting until it is."""
    marks = ",".join("?" for _ in ASKED_FOR)
    row: sqlite3.Row | None = conn.execute(
        "SELECT b.* FROM learning_batch b JOIN course c ON c.id = b.course_id WHERE b.status = 'pending' "
        f"AND (c.learn = 1 OR (b.reason IN ({marks}) AND COALESCE(c.learn, -1) != 0)) ORDER BY b.id LIMIT 1",
        ASKED_FOR,
    ).fetchone()
    return row


def recover_interrupted(conn: sqlite3.Connection) -> None:
    """A batch left 'running' by a crash goes back to the queue (it is idempotent:
    points are upserted by title and files only marked learned at the end)."""
    conn.execute("UPDATE learning_batch SET status = 'pending' WHERE status = 'running'")


def caps(conn: sqlite3.Connection, course_id: int | None = None) -> tuple[int, int, int]:
    """Points per file, questions per file, questions per point: parameters Main and the student
    may tune (linja/params.py); a course of one's own may have its own questions per lesson
    (REQUIREMENTS §4.15, the course's requirements)."""
    per_file = int(params.get(conn, "questions.per_file"))
    if course_id is not None and _own(conn, course_id):
        from linja.selfcourse import scope

        per_file = scope.questions_per_lesson(conn, course_id)
    return int(params.get(conn, "points.per_file")), per_file, int(params.get(conn, "questions.per_point"))


def _own(conn: sqlite3.Connection, course_id: int) -> bool:
    row = conn.execute("SELECT source FROM course WHERE id = ?", (course_id,)).fetchone()
    return row is not None and row["source"] == "self"


def wishes(conn: sqlite3.Connection, course_id: int) -> str:
    """The student's own words on how to teach a course of their own, for the Coach's points and questions."""
    if not _own(conn, course_id):
        return ""
    from linja.selfcourse import scope

    notes = scope.settings(conn, course_id)["notes"]
    return f"The student asks: {notes}" if notes else ""


def lessons_in(conn: sqlite3.Connection, file_id: int) -> int:
    """How many lessons the Coach cut this file into (REQUIREMENTS §4.15): a book of twenty
    lessons gets twenty lessons' worth of points and questions, not one deck's."""
    n = conn.execute(
        "SELECT COUNT(DISTINCT p.unit_id) FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id "
        "WHERE p.course_file_id = ? AND u.planned_by IN ('coach', 'cut')",
        (file_id,),
    ).fetchone()[0]
    return max(1, int(n))


def skipped_points(conn: sqlite3.Connection, course_id: int) -> set[int]:
    """Points the student skipped (REQUIREMENTS §4.10.2): no more questions on them."""
    return {
        int(r[0])
        for r in conn.execute(
            "SELECT s.knowledge_point_id FROM point_skip s JOIN knowledge_point k ON k.id = s.knowledge_point_id "
            "WHERE k.course_id = ?",
            (course_id,),
        )
    }


def question_target(
    importance: int,
    wrong_rate: float,
    in_assignments: bool,
    scale: float = 1.0,
    per_point: int = MAX_QUESTIONS_PER_POINT,
) -> int:
    """Adaptive count per knowledge point (ARCHITECTURE §7, 2026-11-21): 2 or 3 questions,
    one more for points the student gets wrong or assignments use, times Main's volume
    factor; never more than MAX_QUESTIONS_PER_POINT (earlier batches count against it)."""
    # Owner, 2026-11-27: most questions on what the instructor stresses, one on a minor point.
    n = {1: 1, 2: 2}.get(importance, 4)
    if wrong_rate >= 0.4 or in_assignments:
        n += 1
    return max(1, min(round(n * scale), per_point))


class _Budget:
    def __init__(self, limit: int) -> None:
        self.limit, self.usage = limit, Usage()

    def add(self, u: Usage) -> None:
        self.usage.add(u)

    @property
    def spent(self) -> bool:
        return bool(self.limit) and self.usage.input_tokens + self.usage.output_tokens >= self.limit


@dataclass
class _Piece:
    title: str
    text: str
    fid: int | None = None  # course_file id
    ext_id: int | None = None  # external_source id
    focus: str = ""
    order: int = 0
    unit: int | None = None  # the lesson these pages belong to

    @property
    def origin(self) -> str:
        return "external" if self.ext_id is not None else "course"


def _material(conn: sqlite3.Connection, course: sqlite3.Row, items: list[Any]) -> list[_Piece]:
    """Pieces in teaching order; empty texts dropped."""
    cdir = Path(course["dir"])
    out: list[_Piece] = []
    ids = [int(i) for i in items if isinstance(i, int) or (isinstance(i, str) and i.isdigit())]
    if ids:
        marks = ",".join("?" for _ in ids)
        for r in conn.execute(
            f"SELECT * FROM course_file WHERE id IN ({marks}) AND course_id = ?", (*ids, course["id"])
        ):
            if r["kind"] in SKIP_KINDS or r["category"] not in LEARN_CATEGORIES:
                continue
            lessons = _lesson_pieces(conn, cdir, r)
            if lessons:
                # A book cut into lessons is read lesson by lesson, page numbers marked.
                out += [x for x in lessons if x.text]
                continue
            text = text_of(cdir, int(r["id"])).strip()
            if text:
                out.append(
                    _Piece(
                        r["title"], text, fid=int(r["id"]), order=_CATEGORY_ORDER.get(r["category"], len(CATEGORIES))
                    )
                )
    for i in items:
        if isinstance(i, str) and not i.isdigit():
            p = Path(i)
            if p.is_file():
                out.append(_Piece(disk("learning.study_source", name=p.parent.parent.name), p.read_text("utf-8")))
    out.sort(key=lambda x: x.order)
    return out


# A lesson's weight for the course's goal (REQUIREMENTS §4.15 分轻重): what the Coach is told, and
# the importance its points get at least / at most.
WEIGHT_FOCUS = {
    "core": "This lesson is central to the student's goal: cover its points thoroughly.",
    "minor": "This lesson is optional for the student's goal: only its main points.",
}
WEIGHT_IMPORTANCE = {"core": (2, 3), "normal": (1, 3), "minor": (1, 1)}


def weighted(importance: Any, weight: str) -> int:
    lo, hi = WEIGHT_IMPORTANCE.get(weight, (1, 3))
    try:
        value = int(importance)
    except (TypeError, ValueError):
        value = 2
    return max(lo, min(hi, value))


def _lesson_pieces(conn: sqlite3.Connection, cdir: Path, f: sqlite3.Row) -> list[_Piece]:
    """The pages of a file in the lessons cut from it (REQUIREMENTS §4.15), in lesson order: the
    next ``lessons.ahead`` lessons not prepared yet, so a whole book is not done in one go."""
    from linja.selfcourse import lessons

    course_id = int(f["course_id"])
    # A course of one's own is prepared a few lessons ahead of the student; a Canvas course
    # follows the teacher's pace, so all of it (nobody marks its lessons done).
    own = conn.execute("SELECT source FROM course WHERE id = ?", (course_id,)).fetchone()[0] == "self"
    ahead = {
        int(r[0])
        for r in conn.execute(
            "SELECT id FROM learning_unit WHERE course_id = ? AND planned_by IN ('coach', 'cut') AND learned = 0 "
            "AND (weight != 'minor' OR chosen_at IS NOT NULL) ORDER BY position, id LIMIT ?",
            (course_id, int(params.get(conn, "lessons.ahead")) if own else -1),
        )
    }
    any_lessons = conn.execute(
        "SELECT 1 FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id WHERE p.course_file_id = ? "
        "AND p.page_from IS NOT NULL AND u.planned_by IN ('coach', 'cut') LIMIT 1",
        (f["id"],),
    ).fetchone()
    if any_lessons is None:
        return []
    out = [_Piece("", "", fid=int(f["id"]))]  # a marker: this file is in lessons (dropped below)
    for p in conn.execute(
        "SELECT p.page_from, p.page_to, u.id AS unit, u.title, u.position, u.weight FROM unit_part p "
        "JOIN learning_unit u ON u.id = p.unit_id WHERE p.course_file_id = ? AND p.page_from IS NOT NULL "
        "AND u.planned_by IN ('coach', 'cut') ORDER BY u.position, p.position",
        (f["id"],),
    ):
        if int(p["unit"]) not in ahead or lessons.unread_pages(conn, int(p["unit"])):
            continue  # pages still being read: prepared once all of them are
        text = lessons.page_text(cdir, int(f["id"]), int(p["page_from"]), int(p["page_to"])).strip()
        if text:
            title = f"{p['title']} ({f['title']}, p. {p['page_from']}-{p['page_to']})"
            order = _CATEGORY_ORDER.get(f["category"], len(CATEGORIES))
            focus = WEIGHT_FOCUS.get(str(p["weight"]), "")
            out.append(_Piece(title, text, fid=int(f["id"]), focus=focus, order=order, unit=int(p["unit"])))
    return out


def _external(conn: sqlite3.Connection, course: sqlite3.Row, ids: list[int]) -> list[_Piece]:
    out = []
    for r in conn.execute(
        f"SELECT * FROM external_source WHERE course_id = ? AND id IN ({','.join('?' for _ in ids)}) "
        "AND status = 'fetched'",
        (course["id"], *ids),
    ):
        text = external_text(Path(course["dir"]), int(r["id"]))
        if text.strip():
            label = disk("learning.external_source", course=r["course_name"], title=r["title"] or r["url"])
            out.append(_Piece(label, text, ext_id=int(r["id"]), order=99))
    return out


def external_text(course_dir: Path, source_id: int) -> str:
    p = course_dir / "_course" / "external" / f"{source_id}.txt"
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def _chunks(material: list[_Piece]) -> list[list[_Piece]]:
    chunks: list[list[_Piece]] = []
    cur: list[_Piece] = []
    size = 0
    for piece in material:
        for start in range(0, len(piece.text), CHUNK_CHARS):
            text = piece.text[start : start + CHUNK_CHARS]
            if cur and (size + len(text) > CHUNK_CHARS or cur[-1].origin != piece.origin):
                chunks.append(cur)
                cur, size = [], 0
            title = piece.title if start == 0 else f"{piece.title} ({start // CHUNK_CHARS + 1})"
            cur.append(_Piece(title, text, piece.fid, piece.ext_id, piece.focus, piece.order, piece.unit))
            size += len(text)
    if cur:
        chunks.append(cur)
    return chunks


def _key(p: _Piece, n: int) -> str:
    return f"f{p.fid}" if p.fid is not None else f"n{n}"


def _apply_plan(
    conn: sqlite3.Connection,
    course: sqlite3.Row,
    batch_id: int,
    material: list[_Piece],
    plan: Planner | None,
) -> tuple[list[_Piece], float, list[dict[str, str]]]:
    """Main's plan, under guard rails (ARCHITECTURE §7 "Main 的学习计划"). Returns the
    material to process, the question volume factor and the supplements."""
    if plan is None or not material:
        return material, 1.0, []
    keyed = {_key(p, n): p for n, p in enumerate(material)}
    meta = [{"key": k, "title": p.title, "category": "", "chars": len(p.text), "new": True} for k, p in keyed.items()]
    for m, p in zip(meta, keyed.values(), strict=True):
        if p.fid is not None:
            row = conn.execute(
                "SELECT category, learned_hash, lecture_no FROM course_file WHERE id = ?", (p.fid,)
            ).fetchone()
            m["category"], m["new"], m["lecture"] = row["category"], row["learned_hash"] is None, row["lecture_no"]
        else:
            m["category"] = "study_notes"
        # The opening words, so Main can tell a sample exam or a review sheet by what it says (§4.10).
        m["head"] = " ".join(p.text[:HEAD_CHARS].split())
    try:
        got = plan(course, meta)
    except Exception as err:  # noqa: BLE001 - the default order is a safe plan
        record_event(conn, "learning_plan_failed", "course", course["id"], error=f"{type(err).__name__}: {err}"[:300])
        return material, 1.0, []
    if not got:
        return material, 1.0, []
    conn.execute(
        "UPDATE learning_batch SET plan_json = ? WHERE id = ?", (json.dumps(got, ensure_ascii=False), batch_id)
    )
    skip = {str(k) for k in got.get("skip") or []} & keyed.keys()
    for f in got.get("focus") or []:
        if isinstance(f, dict) and f.get("key") in keyed:
            keyed[f["key"]].focus = str(f.get("focus") or "")[:400]
    # The instructor's emphasis (REQUIREMENTS §4.10 按重点出题, 2026-11-27): every chunk's Coach hears it.
    stressed = emphasis_note(got.get("emphasis"))
    if stressed:
        for p in keyed.values():
            p.focus = (p.focus + "\n" if p.focus else "") + stressed
    ordered = [keyed[k] for k in dict.fromkeys(str(k) for k in got.get("order") or []) if k in keyed and k not in skip]
    ordered += [p for k, p in keyed.items() if k not in skip and p not in ordered]  # nothing silently lost
    try:
        scale = float(got.get("question_scale") or 1.0)
    except (TypeError, ValueError):
        scale = 1.0
    scale = min(max(scale, SCALE_RANGE[0]), SCALE_RANGE[1])
    supplements = [
        {"course": str(s.get("course") or "")[:120], "url": str(s.get("url") or ""), "why": str(s.get("why") or "")}
        for s in got.get("supplements") or []
        if isinstance(s, dict) and str(s.get("url") or "").startswith("https://")
    ][:MAX_SUPPLEMENTS]
    for e in got.get("exams") or []:
        if isinstance(e, dict):
            add_exam(conn, int(course["id"]), str(e.get("title") or ""), str(e.get("date") or ""), "main")
    stage = got.get("stage") if isinstance(got.get("stage"), dict) else {}
    record_event(
        conn,
        "learning_planned",
        "course",
        course["id"],
        batch=batch_id,
        skipped=len(skip),
        scale=scale,
        supplements=len(supplements),
        stage=str(stage.get("stage") or "")[:20],
    )
    for p in material:
        if p.fid is not None and _key(p, material.index(p)) in skip:
            conn.execute("UPDATE course_file SET learned_hash = content_hash WHERE id = ?", (p.fid,))
    return ordered, scale, supplements


def emphasis_note(raw: Any) -> str:
    """Main's stressed topics as an instruction for the Coach's knowledge points."""
    topics = [str(e.get("topic") or "").strip()[:120] for e in raw or [] if isinstance(e, dict)]
    topics = [t for t in topics if t][:12]
    if not topics:
        return ""
    return (
        "The instructor stresses these topics (from sample exams, the syllabus, announcements and assignments): "
        + "; ".join(topics)
        + ". Give importance 3 to points on them, importance 1 to points the material only touches in passing."
    )


def last_emphasis(conn: sqlite3.Connection, course_id: int) -> list[dict[str, str]]:
    """What the latest plan found stressed, so the next plan builds on it."""
    row = conn.execute(
        "SELECT plan_json FROM learning_batch WHERE course_id = ? AND plan_json IS NOT NULL ORDER BY id DESC LIMIT 1",
        (course_id,),
    ).fetchone()
    try:
        data = json.loads(row[0]) if row else {}
    except (TypeError, json.JSONDecodeError):
        return []
    return [e for e in data.get("emphasis") or [] if isinstance(e, dict)][:12]


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def add_exam(conn: sqlite3.Connection, course_id: int, title: str, date: str, source: str) -> int | None:
    """An exam date (REQUIREMENTS §4.10 考前复习). Stored at 09:00 UTC of that day, so it
    falls on the same calendar day everywhere it matters; dates the student deleted
    are not brought back by Main."""
    title = title.strip()[:120]
    if not title or not _DATE.match(date.strip()):
        return None
    from linja.learning.practice import counts_as_exam

    if not counts_as_exam(title, source):
        return None
    at = f"{date.strip()}T09:00:00Z"
    cur = conn.execute(
        "INSERT INTO course_exam (course_id, title, at, source, created_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (course_id, title, at) DO NOTHING",
        (course_id, title, at, source, utcnow()),
    )
    if cur.rowcount:
        record_event(conn, "exam_added", "course", course_id, at=at, source=source)
        return int(cur.lastrowid or 0)
    return None


def run_batch(
    conn: sqlite3.Connection,
    batch_id: int,
    chat: ChatBackend,
    max_tokens: int = 0,
    language: str | None = None,
    assignment_terms: Callable[[int], str] | None = None,
    plan: Planner | None = None,
    fetch_external: Fetcher | None = None,
    scratch: Path | None = None,
) -> sqlite3.Row:
    """Run one queued batch with the Coach's backend, a chunk of material at a time.

    Each chunk is finished completely (knowledge points, their questions, files marked
    learned) before the next. The batch never pauses for assignments: learning has its
    own executor lane (ARCHITECTURE §11, owner 2026-11-19). ``scratch``: where code
    questions are checked against their own tests; None leaves them unverified."""
    batch = conn.execute("SELECT * FROM learning_batch WHERE id = ?", (batch_id,)).fetchone()
    course = conn.execute("SELECT * FROM course WHERE id = ?", (batch["course_id"],)).fetchone()
    course_id = int(course["id"])
    language = language or language_name(default_language())
    conn.execute("UPDATE learning_batch SET status = 'running' WHERE id = ?", (batch_id,))
    record_event(conn, "learning_started", "course", course_id, batch=batch_id)
    budget = _Budget(max_tokens)
    secondary = json.loads(course["subject_secondary"] or "[]")
    guide_points = prompts.subject_guidance("points", course["subject"], secondary)
    guide_questions = prompts.subject_guidance("questions", course["subject"], secondary)
    items = json.loads(batch["files_json"])
    if batch["reason"] == "user" and not items:
        # "Give me more": the slides the Coach has not learned yet, else all slides.
        learnable = f"category IN ({','.join('?' for _ in LEARN_CATEGORIES)})"
        rows = (
            conn.execute(
                "SELECT id FROM course_file WHERE course_id = ? AND path IS NOT NULL AND text_chars > 0 "
                f"AND {learnable} AND (learned_hash IS NULL OR learned_hash != content_hash)",
                (course_id, *sorted(LEARN_CATEGORIES)),
            ).fetchall()
            or conn.execute(
                "SELECT id FROM course_file WHERE course_id = ? AND path IS NOT NULL AND text_chars > 0 "
                f"AND {learnable}",
                (course_id, *sorted(LEARN_CATEGORIES)),
            ).fetchall()
        )
        items = [int(r["id"]) for r in rows]

    status, error = "done", None
    try:
        material = _material(conn, course, items)
        if batch["plan_json"]:  # resumed after giving way: Main already planned this batch
            stored = json.loads(batch["plan_json"])
            plan = lambda _course, _meta: stored  # noqa: E731
        material, scale, supplements = _apply_plan(conn, course, batch_id, material, plan)
        if supplements and fetch_external is not None:
            ext_ids = fetch_external(course, supplements)
            if ext_ids:
                material += [
                    p
                    for p in _external(conn, course, ext_ids)
                    if conn.execute(
                        "SELECT 1 FROM external_source WHERE id = ? AND learned_hash IS content_hash", (p.ext_id,)
                    ).fetchone()
                    is None
                ]
        user_focus = "\n".join(x for x in (str(batch["focus"] or ""), wishes(conn, course_id)) if x)
        chunks = _chunks(material)
    except Exception as err:  # noqa: BLE001 - recorded on the batch; the executor keeps running
        chunks, scale, user_focus = [], 1.0, ""
        status, error = "failed", f"{type(err).__name__}: {err}"[:400]
    # A long file spans several chunks; it counts as learned only after its last piece.
    pieces_left: dict[tuple[str, int], int] = {}
    for chunk in chunks:
        for p in chunk:
            for ref in _refs(p):
                pieces_left[ref] = pieces_left.get(ref, 0) + 1
    try:
        per_file: dict[int, int] = {}
        points_cap, per_file_cap, _ = caps(conn, course_id)
        # A lesson of a book has the caps of one deck (REQUIREMENTS §4.15): counted per lesson,
        # however many chunks its pages take.
        per_unit: dict[int, int] = {}
        unit_questions: dict[int, int] = {}
        for chunk in chunks:
            if budget.spent:
                status = "partial"
                break
            if stopped(conn, batch_id):
                status, error = "partial", STOPPED  # the student's stop: kept as they asked
                break
            titles = [
                r["title"] for r in conn.execute("SELECT title FROM knowledge_point WHERE course_id = ?", (course_id,))
            ]
            focus = "\n".join(x for x in [user_focus, *dict.fromkeys(p.focus for p in chunk if p.focus)] if x)
            focus = "\n".join(x for x in [focus, points_note(points_cap)] if x)
            points, usage = coach.extract_points(
                chat, [(p.title, p.text) for p in chunk], titles, language, focus, guide_points
            )
            points.sort(key=lambda pt: -int(pt.get("importance") or 0))  # the cap keeps the most important
            known = set(titles)
            only_fid = {p.fid for p in chunk} if len({p.fid for p in chunk}) == 1 else set()
            budget.add(usage)
            origin = chunk[0].origin
            touched: dict[int, None] = {}
            for pt in points:
                if (
                    origin == "external"
                    and conn.execute(
                        "SELECT 1 FROM knowledge_point WHERE course_id = ? AND title = ? AND origin = 'course'",
                        (course_id, pt["title"].strip()[:200]),
                    ).fetchone()
                ):
                    continue  # the course's own version of a point always wins over a supplement
                fid = next((p.fid for p in chunk if p.title and p.title in pt["source"]), None)
                if fid is None and only_fid:
                    fid = next(iter(only_fid))
                lesson = next((p.unit for p in chunk if p.unit is not None), None)
                if lesson is not None and pt["title"].strip()[:200] not in known:
                    if points_cap and per_unit.get(lesson, 0) >= points_cap:
                        continue
                    per_unit[lesson] = per_unit.get(lesson, 0) + 1
                elif fid is not None and pt["title"].strip()[:200] not in known:
                    if per_file.get(fid) is None:
                        per_file[fid] = conn.execute(
                            "SELECT COUNT(*) FROM knowledge_point WHERE source_file_id = ?", (fid,)
                        ).fetchone()[0]
                    if points_cap and per_file[fid] >= points_cap * lessons_in(conn, fid):
                        continue  # one lecture must not take the whole batch
                    per_file[fid] += 1
                source = pt["source"] if origin == "course" else f"{chunk[0].title} · {pt['source']}"
                if lesson is not None:
                    w = conn.execute("SELECT weight FROM learning_unit WHERE id = ?", (lesson,)).fetchone()
                    pt = pt | {"importance": weighted(pt.get("importance"), str(w[0]) if w else "normal")}
                touched[_upsert_point(conn, course_id, batch_id, pt | {"source": source}, fid, origin)] = None
            added = 0
            lesson_now = next((p.unit for p in chunk if p.unit is not None), None)
            if not budget.spent:
                added = _questions_for(
                    conn,
                    course_id,
                    batch_id,
                    chat,
                    list(touched),
                    language,
                    budget,
                    assignment_terms,
                    scale,
                    scratch,
                    asked=batch["reason"] == "user",
                    subject=guide_questions,
                    room=None if lesson_now is None else per_file_cap - unit_questions.get(lesson_now, 0),
                )
                if lesson_now is not None:
                    unit_questions[lesson_now] = unit_questions.get(lesson_now, 0) + added
            else:
                status = "partial"
            for p in chunk:
                for ref in _refs(p):
                    pieces_left[ref] -= 1
                    if pieces_left[ref] == 0:
                        if ref[0] == "u":
                            conn.execute("UPDATE learning_unit SET learned = 1 WHERE id = ?", (ref[1],))
                            continue
                        table = "course_file" if ref[0] == "f" else "external_source"
                        conn.execute(f"UPDATE {table} SET learned_hash = content_hash WHERE id = ?", (ref[1],))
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


def _refs(p: _Piece) -> list[tuple[str, int]]:
    if p.unit is not None:
        return [("u", p.unit)]  # the lesson is prepared; the file as a whole is never "learned"
    if p.fid is not None:
        return [("f", p.fid)]
    if p.ext_id is not None:
        return [("e", p.ext_id)]
    return []


def _upsert_point(
    conn: sqlite3.Connection, course_id: int, batch_id: int, p: dict[str, Any], fid: int | None, origin: str
) -> int:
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
        "origin, batch_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (course_id, p["chapter"][:120], title, p["body"], p["importance"], fid, p["source"][:300], origin, batch_id,
         now, now),
    )  # fmt: skip
    return int(cur.lastrowid or 0)


def _wrong_rate(conn: sqlite3.Connection, point_id: int) -> float:
    r = conn.execute(
        "SELECT COUNT(*) AS n, SUM(CASE WHEN at.correct = 0 THEN 1 ELSE 0 END) AS wrong FROM attempt at "
        "JOIN question q ON q.id = at.question_id WHERE q.knowledge_point_id = ? AND at.correct IS NOT NULL "
        "AND COALESCE(at.error_type, '') != 'unanswered'",
        (point_id,),
    ).fetchone()
    return (r["wrong"] or 0) / r["n"] if r["n"] else 0.0


_BLANK = re.compile(r"_{3,}|＿{2,}")  # noqa: RUF001 - full-width blanks are typed on purpose


def valid_question(q: dict[str, Any], scratch: Path | None = None) -> tuple[bool, bool]:
    """(keep, verified). The program's half of quality control (REQUIREMENTS §4.10):
    malformed questions are dropped; a code question is kept only when its reference
    solution passes its own tests here, or, when this machine cannot run the
    language, kept as unverified."""
    stem, answer = str(q.get("stem") or "").strip(), str(q.get("answer") or "").strip()
    if not stem or not answer:
        return False, False
    kind = q["kind"]
    if kind == "choice":
        options = [str(o).strip() for o in q.get("options") or []]
        ok = len(options) >= 2 and answer in options
        return ok, ok
    if kind == "true_false":
        ok = answer.lower() in ("true", "false")
        return ok, ok
    if kind == "fill":
        ok = bool(_BLANK.search(stem))
        return ok, ok
    if kind == "code":
        lang, tests, solution = q.get("language") or "", str(q.get("tests") or ""), str(q.get("solution") or "")
        if lang not in runner.LANGUAGES or not tests.strip() or not solution.strip():
            return False, False
        if scratch is None:
            return True, False
        result = runner.run(lang, solution, tests, scratch)
        if not result.ran:
            return True, False
        return result.all_passed, result.all_passed
    return True, True


def _questions_for(
    conn: sqlite3.Connection,
    course_id: int,
    batch_id: int,
    chat: ChatBackend,
    point_ids: list[int],
    language: str,
    budget: _Budget,
    assignment_terms: Callable[[int], str] | None,
    scale: float = 1.0,
    scratch: Path | None = None,
    asked: bool = False,
    subject: str = "",
    room: int | None = None,
) -> int:
    """Questions for new or changed points, most important first. Returns how many.
    ``asked``: the student asked for more, so the usual caps give way to ASKED_PER_*."""
    order = sorted(
        point_ids,
        key=lambda pid: -conn.execute("SELECT importance FROM knowledge_point WHERE id = ?", (pid,)).fetchone()[0],
    )
    friction = practice.friction_points(conn)
    skipped = skipped_points(conn, course_id)
    _, per_file_cap, per_point_cap = caps(conn, course_id)
    used: set[str] = set()  # languages of the code questions written now
    added = 0
    for start in range(0, len(order), POINTS_PER_QUESTION_CALL):
        if budget.spent:
            break
        group = []
        for pid in order[start : start + POINTS_PER_QUESTION_CALL]:
            if pid in skipped:
                continue  # the student said: no more of these (REQUIREMENTS §4.10.2)
            kp = conn.execute("SELECT * FROM knowledge_point WHERE id = ?", (pid,)).fetchone()
            in_assign = bool(assignment_terms and kp["title"].lower() in assignment_terms(course_id).lower())
            have = conn.execute(
                "SELECT COUNT(*) FROM question WHERE knowledge_point_id = ? AND retired = 0", (pid,)
            ).fetchone()[0]
            fid = kp["source_file_id"]
            in_group = sum(g["count"] for g in group if g.get("file") == fid)
            if room is not None and not asked:
                # One lesson of a book: what is left of the lesson's questions (run_batch counts them).
                file_room = room - added - sum(g["count"] for g in group)
                point_room = per_point_cap - have
            elif asked:
                # Counted against this batch only: the student asked for more than the usual.
                file_room = ASKED_PER_FILE - in_group
                if fid is not None:
                    file_room -= conn.execute(
                        "SELECT COUNT(*) FROM question q JOIN knowledge_point k ON k.id = q.knowledge_point_id "
                        "WHERE k.source_file_id = ? AND q.batch_id = ?",
                        (fid, batch_id),
                    ).fetchone()[0]
                point_room = ASKED_PER_POINT
            else:
                file_room = per_file_cap * (lessons_in(conn, fid) if fid is not None else 1) - in_group
                if fid is not None:
                    file_room -= conn.execute(
                        "SELECT COUNT(*) FROM question q JOIN knowledge_point k ON k.id = q.knowledge_point_id "
                        "WHERE k.source_file_id = ? AND q.retired = 0",
                        (fid,),
                    ).fetchone()[0]
                point_room = per_point_cap - have
            count = min(
                question_target(kp["importance"], _wrong_rate(conn, pid), in_assign, scale, per_point_cap),
                point_room,
                file_room,
            )
            if count <= 0:
                continue  # enough questions on this point already
            group.append(
                {
                    "id": pid,
                    "title": kp["title"],
                    "body": kp["body"],
                    "origin": kp["origin"],
                    "count": count,
                    "file": kp["source_file_id"],
                }
            )
        if not group:
            continue
        existing = [
            r["stem"][:160]
            for r in conn.execute(
                f"SELECT stem FROM question WHERE knowledge_point_id IN ({','.join('?' for _ in group)})",
                tuple(g["id"] for g in group),
            )
        ]
        low = [g["title"] for g in group if g["id"] in friction]
        langs = ", ".join(params.get(conn, "code.languages"))
        questions, usage = coach.make_questions(chat, group, existing, language, low, subject, langs)
        budget.add(usage)
        by_title = {g["title"]: g for g in group}
        per_point: dict[int, int] = {}
        for q in questions:
            g = by_title.get(q["point"])
            if g is None or per_point.get(g["id"], 0) >= g["count"]:
                continue
            keep, verified = valid_question(q, scratch)
            if not keep:
                continue
            per_point[g["id"]] = per_point.get(g["id"], 0) + 1
            answer = q["answer"].strip()
            if q["kind"] == "true_false":
                answer = answer.lower()
            extra: dict[str, Any] = {"accept": [str(a) for a in q.get("accept") or [] if str(a).strip()]}
            if q["kind"] == "code":
                extra |= {
                    k: str(q.get(k) or "") for k in ("language", "variant", "starter", "solution", "tests", "example")
                }
                extra["variant"] = extra["variant"] or "write"
                extra["verified"] = verified
            conn.execute(
                "INSERT INTO question (course_id, knowledge_point_id, kind, stem, options_json, answer, explanation, "
                "difficulty, source_hint, batch_id, created_at, extra_json, origin) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    course_id,
                    g["id"],
                    q["kind"],
                    q["stem"],
                    json.dumps(q.get("options") or [], ensure_ascii=False),
                    answer,
                    q.get("explanation") or "",
                    q.get("difficulty") or 2,
                    g["title"],
                    batch_id,
                    utcnow(),
                    json.dumps(extra, ensure_ascii=False),
                    g["origin"],
                ),
            )
            added += 1
            if q["kind"] == "code" and extra.get("language"):
                used.add(extra["language"])
    if used:
        runner.ask_for_missing(conn, used)
    return added


def write_knowledge_files(conn: sqlite3.Connection, course: sqlite3.Row) -> None:
    """``<course>/知识库/<chapter>.md``: generated, regenerated after every batch (like
    TODO.md). Students keep their own notes elsewhere; this folder is LINJA's view.
    Public-course supplements get files of their own, marked as such."""
    root = Path(course["dir"]) / disk("learning.root")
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
        name = p["chapter"] or disk("learning.no_chapter")
        if p["origin"] == "external":
            name = disk("learning.external_chapter", chapter=name)
        chapters.setdefault(name, []).append(p)
    for chapter, group in chapters.items():
        lines = [f"# {chapter}", ""]
        for p in group:
            lines += [f"## {p['title']}", "", p["body"].strip(), ""]
            lines.append(f"> {disk('learning.md.source', source=p['source_hint'] or '-', n=p['nq'])}")
            lines.append("")
        (root / f"{paths.safe_filename(chapter)}.md").write_text("\n".join(lines), encoding="utf-8")


def retire_extra_questions(conn: sqlite3.Connection, course_id: int) -> int:
    """REQUIREMENTS §4.10 每一讲都出题: retire (never delete) questions on points taken from
    files that are not slides, on points past a file's cap, and over the per-point cap. A question in the
    student's open mistake book stays; attempts and history are untouched. Returns how many."""
    keep_open = "NOT EXISTS (SELECT 1 FROM review_item ri WHERE ri.question_id = q.id AND ri.graduated = 0)"
    points_cap, per_file_cap, per_point_cap = caps(conn, course_id)
    retired = conn.execute(
        "UPDATE question SET retired = 1 WHERE course_id = ? AND retired = 0 AND "
        + keep_open.replace("q.id", "question.id")
        + " AND knowledge_point_id IN (SELECT kp.id FROM knowledge_point kp JOIN course_file f "
        "ON f.id = kp.source_file_id WHERE kp.course_id = ? AND f.category NOT IN ("
        + ",".join("?" for _ in LEARN_CATEGORIES)
        + "))",
        (course_id, course_id, *sorted(LEARN_CATEGORIES)),
    ).rowcount
    # Points past the per-file cap, when one is set (by importance): their questions retire, the points stay.
    for fid, n in (
        []
        if not points_cap
        else conn.execute(
            "SELECT source_file_id, COUNT(*) FROM knowledge_point WHERE course_id = ? AND source_file_id IS NOT NULL "
            "GROUP BY source_file_id",
            (course_id,),
        ).fetchall()
    ):
        cap = points_cap * lessons_in(conn, fid)
        if n <= cap:
            continue
        beyond = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM knowledge_point WHERE source_file_id = ? ORDER BY importance DESC, id",
                (fid,),
            ).fetchall()[cap:]
        ]
        retired += conn.execute(
            "UPDATE question SET retired = 1 WHERE retired = 0 AND "
            + keep_open.replace("q.id", "question.id")
            + f" AND knowledge_point_id IN ({','.join('?' for _ in beyond)})",
            beyond,
        ).rowcount
    for (pid,) in conn.execute(
        "SELECT knowledge_point_id FROM question q WHERE course_id = ? AND retired = 0 AND "
        + _NOT_ASKED
        + " GROUP BY knowledge_point_id HAVING COUNT(*) > ?",
        (course_id, per_point_cap),
    ).fetchall():
        # Keep the ones the student has worked on, then the oldest.
        ids = [
            int(r[0])
            for r in conn.execute(
                "SELECT q.id FROM question q WHERE q.knowledge_point_id = ? AND q.retired = 0 AND "
                + _NOT_ASKED
                + " ORDER BY (SELECT COUNT(*) FROM attempt a WHERE a.question_id = q.id) > 0 DESC, "
                "EXISTS (SELECT 1 FROM review_item ri WHERE ri.question_id = q.id AND ri.graduated = 0) DESC, q.id",
                (pid,),
            )
        ]
        for qid in ids[per_point_cap:]:
            retired += conn.execute(
                "UPDATE question SET retired = 1 WHERE id = ? AND " + keep_open.replace("q.id", "question.id"),
                (qid,),
            ).rowcount
    # At most MAX_QUESTIONS_PER_FILE per file: questions on its least important points, and
    # ones never answered, go first.
    for fid, n in conn.execute(
        "SELECT k.source_file_id, COUNT(*) FROM question q JOIN knowledge_point k ON k.id = q.knowledge_point_id "
        "WHERE q.course_id = ? AND q.retired = 0 AND k.source_file_id IS NOT NULL AND "
        + _NOT_ASKED
        + " GROUP BY k.source_file_id",
        (course_id,),
    ).fetchall():
        cap = per_file_cap * lessons_in(conn, fid)
        if n <= cap:
            continue
        ranked = [
            int(r[0])
            for r in conn.execute(
                "SELECT q.id FROM question q JOIN knowledge_point k ON k.id = q.knowledge_point_id "
                "WHERE k.source_file_id = ? AND q.retired = 0 AND " + _NOT_ASKED + " ORDER BY "
                "EXISTS (SELECT 1 FROM review_item ri WHERE ri.question_id = q.id AND ri.graduated = 0) DESC, "
                "(SELECT COUNT(*) FROM attempt a WHERE a.question_id = q.id) > 0 DESC, k.importance DESC, q.id",
                (fid,),
            )
        ]
        for qid in ranked[cap:]:
            retired += conn.execute(
                "UPDATE question SET retired = 1 WHERE id = ? AND " + keep_open.replace("q.id", "question.id"),
                (qid,),
            ).rowcount
    if retired:
        record_event(conn, "questions_retired", "course", course_id, count=retired)
    return retired
