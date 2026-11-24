"""Weekly study packs (REQUIREMENTS §4.10 每周学习包, ARCHITECTURE §7).

From the semester start, every week and for every course with a knowledge base:
study material written by the Coach from what was new in the past seven days and
from earlier content, plus a test of this week's questions (about 60% new, 25%
earlier, 15% open mistakes). A pack is made at the first chance in a week (local
time, weeks start on Monday), after the course's pending learning batches, so a
student who starts mid-semester gets one from that week on.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

from linja.backends import ChatBackend
from linja.core.db import record_event, utcnow
from linja.i18n import DISK_LOCALE, disk, language_name, locale_of, t
from linja.learning import practice, translate
from linja.roles import coach
from linja.workspace import paths

SET_MIN, SET_MAX = 15, 25
NEW_SHARE, MISTAKE_SHARE = 0.6, 0.15
NEW_WINDOW = timedelta(days=7)


def _local_tz() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    assert tz is not None
    return tz


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def week_start(now: datetime, tz: tzinfo | None = None) -> date:
    local = now.astimezone(tz or _local_tz()).date()
    return local - timedelta(days=local.weekday())


def week_no(course: sqlite3.Row, monday: date, tz: tzinfo | None = None) -> int | None:
    """Week of the semester, counted from the course's start date; None when Canvas
    gave no start date (the pack is then labelled by its dates)."""
    raw = course["start_at"]
    if not raw:
        return None
    try:
        start = datetime.fromisoformat(str(raw)).astimezone(tz or _local_tz()).date()
    except ValueError:
        return None
    n = (monday - (start - timedelta(days=start.weekday()))).days // 7 + 1
    return n if 1 <= n <= 40 else None


def label(course: sqlite3.Row, monday: date, tz: tzinfo | None = None, locale: str | None = None) -> str:
    n = week_no(course, monday, tz)
    if n is not None:
        return t("learning.week_n", locale, n=n)
    return t("learning.week_of", locale, start=monday.isoformat(), end=(monday + timedelta(days=6)).isoformat())


def ensure_current(conn: sqlite3.Connection, now: datetime, tz: tzinfo | None = None) -> list[int]:
    """Queue this week's pack for every course with knowledge points and none yet."""
    monday = week_start(now, tz).isoformat()
    queued = []
    for c in conn.execute(
        "SELECT c.id FROM course c WHERE EXISTS (SELECT 1 FROM knowledge_point k WHERE k.course_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM weekly_pack w WHERE w.course_id = c.id AND w.week_start = ?)",
        (monday,),
    ).fetchall():
        cur = conn.execute(
            "INSERT INTO weekly_pack (course_id, week_start, status, created_at) VALUES (?, ?, 'pending', ?) "
            "ON CONFLICT (course_id, week_start) DO NOTHING",
            (c["id"], monday, utcnow()),
        )
        if cur.rowcount:
            queued.append(int(cur.lastrowid or 0))
            record_event(conn, "weekly_pack_queued", "course", c["id"], week=monday)
    return queued


def next_pending(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """The oldest pending pack whose course has no learning batch waiting: the pack
    should see the material of the week first."""
    row: sqlite3.Row | None = conn.execute(
        "SELECT w.* FROM weekly_pack w WHERE w.status = 'pending' AND NOT EXISTS (SELECT 1 FROM learning_batch b "
        "WHERE b.course_id = w.course_id AND b.status IN ('pending', 'running')) ORDER BY w.id LIMIT 1"
    ).fetchone()
    return row


def recover_interrupted(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE weekly_pack SET status = 'pending' WHERE status = 'running'")


def _points(conn: sqlite3.Connection, course_id: int, since: str) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    new = conn.execute(
        "SELECT * FROM knowledge_point WHERE course_id = ? AND updated_at >= ? ORDER BY importance DESC, title",
        (course_id, since),
    ).fetchall()
    old = conn.execute(
        "SELECT kp.*, (SELECT COUNT(*) FROM attempt a JOIN question q ON q.id = a.question_id "
        " WHERE q.knowledge_point_id = kp.id AND a.correct = 0 AND a.error_type = 'misconception') AS wrong "
        "FROM knowledge_point kp WHERE kp.course_id = ? AND kp.updated_at < ? "
        "ORDER BY wrong DESC, kp.importance DESC, kp.updated_at DESC LIMIT 12",
        (course_id, since),
    ).fetchall()
    return new, old


def _sections(
    conn: sqlite3.Connection, course_id: int, new: list[sqlite3.Row], old: list[sqlite3.Row], now: datetime
) -> list[tuple[str, str]]:
    sections = []
    if new:
        sections.append(
            ("New or changed this week", "\n\n".join(
                f"#### {p['title']} ({p['chapter']}; source: {p['source_hint']})\n{p['body'][:1200]}" for p in new[:15]
            ))
        )  # fmt: skip
    else:
        sections.append(("New or changed this week", "(nothing new this week)"))
    if old:
        sections.append(
            (
                "Important earlier points",
                "\n\n".join(f"#### {p['title']} ({p['chapter']})\n{p['body'][:400]}" for p in old),
            )
        )
    mistakes = conn.execute(
        "SELECT q.stem, q.source_hint, ri.analysis FROM review_item ri JOIN question q ON q.id = ri.question_id "
        "WHERE q.course_id = ? AND ri.graduated = 0 AND ri.cause = 'misconception' ORDER BY ri.updated_at DESC "
        "LIMIT 10",
        (course_id,),
    ).fetchall()
    if mistakes:
        sections.append(
            ("The student's open mistakes", "\n\n".join(
                f"- point: {m['source_hint']}\n  question: {m['stem'][:300]}\n  analysis: {m['analysis'][:400] or '-'}"
                for m in mistakes
            ))
        )  # fmt: skip
    soon = [
        f"- {r['title']}: due {r['due_at']} (UTC)"
        for r in conn.execute(
            "SELECT title, due_at FROM assignment WHERE course_id = ? AND due_at >= ? AND due_at <= ? ORDER BY due_at",
            (course_id, _iso(now), _iso(now + timedelta(days=14))),
        )
    ]
    soon += [
        f"- exam: {e['title']} on {e['at'][:10]}"
        for e in practice.upcoming_exams(conn, now, course_id, days=30)
        if e["source"] != "assignment"
    ]
    sections.append(("Upcoming deadlines and exams", "\n".join(soon) or "(none known)"))
    return sections


def _test_set(conn: sqlite3.Connection, course_id: int, new_ids: list[int], old_ids: list[int]) -> list[int]:
    def questions(point_ids: list[int]) -> list[int]:
        if not point_ids:
            return []
        marks = ",".join("?" for _ in point_ids)
        return [
            int(r[0])
            for r in conn.execute(
                f"SELECT q.id FROM question q WHERE q.retired = 0 AND q.knowledge_point_id IN ({marks}) ORDER BY "
                "EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id), q.difficulty, q.id",
                point_ids,
            )
        ]

    mistakes = [
        int(r[0])
        for r in conn.execute(
            "SELECT q.id FROM review_item ri JOIN question q ON q.id = ri.question_id WHERE q.course_id = ? "
            "AND ri.graduated = 0 AND q.retired = 0 ORDER BY ri.due_at",
            (course_id,),
        )
    ]
    fresh, earlier = questions(new_ids), questions(old_ids)
    total = max(SET_MIN, min(SET_MAX, len(fresh) + len(mistakes) + 5))
    picked: list[int] = []

    def take(pool: list[int], n: int) -> None:
        added = 0
        for q in pool:
            if added >= n:
                break
            if q not in picked:
                picked.append(q)
                added += 1

    take(fresh, round(total * NEW_SHARE))
    take(mistakes, round(total * MISTAKE_SHARE))
    take(earlier, total - len(picked))
    take(fresh + mistakes, total - len(picked))  # fill up when one pool runs short
    return picked


def run_pack(
    conn: sqlite3.Connection,
    pack_id: int,
    chat: ChatBackend,
    language: str | None = None,
    now: datetime | None = None,
    tz: tzinfo | None = None,
) -> sqlite3.Row:
    now = now or datetime.now(UTC)
    pack = conn.execute("SELECT * FROM weekly_pack WHERE id = ?", (pack_id,)).fetchone()
    course = conn.execute("SELECT * FROM course WHERE id = ?", (pack["course_id"],)).fetchone()
    cid = int(course["id"])
    monday = date.fromisoformat(pack["week_start"])
    conn.execute(
        "UPDATE weekly_pack SET status = 'running', week_no = ? WHERE id = ?", (week_no(course, monday, tz), pack_id)
    )
    lang = translate.course_language(conn, cid)
    language = language or language_name(lang)
    name = label(course, monday, tz, locale_of(lang))
    try:
        new, old = _points(conn, cid, _iso(now - NEW_WINDOW))
        if not new and not old:
            conn.execute("UPDATE weekly_pack SET status = 'skipped', finished_at = ? WHERE id = ?", (utcnow(), pack_id))
            return conn.execute("SELECT * FROM weekly_pack WHERE id = ?", (pack_id,)).fetchone()  # type: ignore[no-any-return]
        text, _ = coach.weekly(chat, course["name"], name, _sections(conn, cid, new, old, now), language)
        folder = Path(course["dir"]) / disk("learning.root") / disk("learning.weekly_dir")
        folder.mkdir(parents=True, exist_ok=True)
        file_label = label(course, monday, tz, DISK_LOCALE)
        path = folder / f"{paths.safe_filename(f'{monday.isoformat()} {file_label}')}.md"
        path.write_text(f"# {course['name']} · {name}\n\n{text.strip()}\n", encoding="utf-8")
        ids = _test_set(conn, cid, [int(p["id"]) for p in new], [int(p["id"]) for p in old])
        pid = practice.create(conn, "weekly", cid, ids, name, now=now) if ids else None
        conn.execute(
            "UPDATE weekly_pack SET status = 'done', path = ?, practice_id = ?, new_points = ?, error = NULL, "
            "finished_at = ? WHERE id = ?",
            (str(path), pid, len(new), utcnow(), pack_id),
        )
        record_event(conn, "weekly_pack_ready", "course", cid, pack=pack_id, practice=pid, new_points=len(new))
    except Exception as err:  # noqa: BLE001 - recorded on the pack; the executor keeps running
        conn.execute(
            "UPDATE weekly_pack SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
            (f"{type(err).__name__}: {err}"[:400], utcnow(), pack_id),
        )
        record_event(conn, "weekly_pack_failed", "course", cid, pack=pack_id, error=str(err)[:200])
    row: sqlite3.Row = conn.execute("SELECT * FROM weekly_pack WHERE id = ?", (pack_id,)).fetchone()
    return row


def packs(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    out = []
    for r in conn.execute("SELECT * FROM weekly_pack WHERE course_id = ? ORDER BY week_start DESC", (course_id,)):
        course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
        text = ""
        if r["path"] and Path(r["path"]).is_file():
            text = Path(r["path"]).read_text(encoding="utf-8")
        score = None
        if r["practice_id"]:
            p = conn.execute("SELECT score, finished_at FROM practice WHERE id = ?", (r["practice_id"],)).fetchone()
            score = p["score"] if p is not None and p["finished_at"] else None
        out.append(
            {
                "id": r["id"],
                "week_start": r["week_start"],
                "label": label(course, date.fromisoformat(r["week_start"])),
                "status": r["status"],
                "new_points": r["new_points"],
                "practice_id": r["practice_id"],
                "score": score,
                "path": r["path"],
                "text": text,
                "tr": translate.document_tr(conn, "weekly_pack", int(r["id"]), text),
                "error": r["error"],
            }
        )
    return out
