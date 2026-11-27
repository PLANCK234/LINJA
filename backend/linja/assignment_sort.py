"""What each Canvas "assignment" really is (REQUIREMENTS §4.6.2 作业的软判定, owner 2026-11-27).

Canvas puts notices, exam grades, attendance, peer reviews and real homework in one list. Code does not
decide which is which, and the kinds are not a fixed list: Main reads each entry and says whether it is
work to hand in, what group it belongs to (in its own words), and a due date the text states when Canvas
has none. Kept per assignment with the content it was made for, so an entry is sorted again only when it
changes. Without an AI nothing is sorted and the page shows what Canvas says."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

from linja import prompts
from linja.backends import ChatBackend
from linja.core.db import record_event
from linja.packs.loader import data_block
from linja.sources import html_text

log = logging.getLogger(__name__)

BATCH = 15  # entries per call
MAX_TEXT = 1500  # characters of each description

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "work", "group", "due", "due_quote", "exam_date", "exam_scope", "why"],
                "properties": {
                    "id": {"type": "integer"},
                    "work": {"type": "boolean"},
                    "group": {"type": "string"},
                    "due": {"type": "string"},
                    "due_quote": {"type": "string"},
                    "exam_date": {"type": "string"},
                    "exam_scope": {"type": "string"},
                    "why": {"type": "string"},
                },
            },
        }
    },
}


def unsorted(conn: sqlite3.Connection, limit: int = 200) -> list[sqlite3.Row]:
    """Canvas entries not sorted yet, or changed since; handed-in and hidden ones are left out."""
    return conn.execute(
        "SELECT a.*, c.name AS course_name, c.start_at AS course_start, c.dir AS course_dir FROM assignment a "
        "JOIN course c ON c.id = a.course_id WHERE a.source = 'canvas' AND a.hidden = 0 "
        "AND (a.sort_hash IS NULL OR a.sort_hash != a.content_hash) ORDER BY a.due_at IS NULL, a.due_at LIMIT ?",
        (limit,),
    ).fetchall()


def verdict(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any] | None:
    try:
        raw = row["sort_json"]
    except (KeyError, IndexError):
        return None
    try:
        data = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _entry(r: sqlite3.Row) -> str:
    text = html_text.read_html(r["description_html"] or "", None).text.strip()[:MAX_TEXT]
    return (
        f"### id {r['id']}: {r['title']}\n"
        f"Course: {r['course_name']} (term began {str(r['course_start'] or '?')[:10]})\n"
        f"Canvas due: {r['due_at'] or 'none'}; closes: {r['lock_at'] or 'none'}; "
        f"submission types: {', '.join(json.loads(r['submission_types'] or '[]')) or 'none'}\n"
        f"{text or '(no description)'}"
    )


NEWS_PER_COURSE = 5
NEWS_CHARS = 900


def _announcements(conn: sqlite3.Connection, course_id: int, course_dir: str) -> str:
    """The course's latest announcements: a due date or an exam is often only said there."""
    from pathlib import Path

    from linja.library.sync import text_of

    rows = conn.execute(
        "SELECT id, title FROM course_file WHERE course_id = ? AND kind = 'announcement' "
        "ORDER BY COALESCE(remote_updated_at, updated_at) DESC LIMIT ?",
        (course_id, NEWS_PER_COURSE),
    ).fetchall()
    return "\n\n".join(f"#### {r['title']}\n{text_of(Path(course_dir), int(r['id']))[:NEWS_CHARS]}" for r in rows)


def sort_some(conn: sqlite3.Connection, chat: ChatBackend, language: str) -> int:
    """Sort up to BATCH entries with one call. Returns how many were sorted."""
    rows = unsorted(conn, BATCH)
    if not rows:
        return 0
    news = {
        int(r["course_id"]): (str(r["course_name"]), _announcements(conn, int(r["course_id"]), str(r["course_dir"])))
        for r in rows
    }
    sections = [("Entries", "\n\n".join(_entry(r) for r in rows))]
    sections += [(f"Recent announcements of {name}", text) for name, text in news.values() if text]
    _, block = data_block(sections)
    task = prompts.fill(prompts._read("main/sort_assignments.md"), {"language": language})
    used = groups(conn)
    if used:
        # Entries are sorted a batch at a time; the names already chosen keep the groups one list.
        names = "; ".join(f"{g} ({'work' if w else 'not work'})" for (g, w) in used)
        task += (
            f"\nGroup names already in use: {names}. Use one of them whenever it fits; a new one only for a "
            "kind none of them covers.\n"
        )
    result = chat.complete(f"{task}\n\n{block}\n", SCHEMA)
    items = result.data.get("items", []) if isinstance(result.data, dict) else []
    by_id = {int(r["id"]): r for r in rows}
    done = 0
    for it in items:
        if not isinstance(it, dict) or int(it.get("id", -1)) not in by_id:
            continue
        row = by_id[int(it["id"])]
        due = str(it.get("due") or "").strip()
        quote = str(it.get("due_quote") or "").strip()
        text = html_text.read_html(row["description_html"] or "", None).text
        text += "\n" + news.get(int(row["course_id"]), ("", ""))[1]
        # A date is kept only with its own words found in the entry or an announcement: never invented.
        if not due or row["due_at"] or not quote or " ".join(quote.split()) not in " ".join(text.split()):
            due, quote = "", ""
        exam_date = str(it.get("exam_date") or "").strip()[:10]
        if exam_date:
            from linja.learning.batches import add_exam

            add_exam(conn, int(row["course_id"]), str(row["title"]), exam_date, "main")
        data = {
            "work": bool(it.get("work")),
            "group": str(it.get("group") or "").strip()[:40],
            "due": due[:16],
            "due_quote": quote[:200],
            "exam_date": exam_date,
            "exam_scope": str(it.get("exam_scope") or "").strip()[:600],
            "why": str(it.get("why") or "").strip()[:200],
        }
        conn.execute(
            "UPDATE assignment SET sort_json = ?, sort_hash = content_hash WHERE id = ?",
            (json.dumps(data, ensure_ascii=False), row["id"]),
        )
        done += 1
    if done:
        record_event(conn, "assignments_sorted", count=done)
    return done


def groups(conn: sqlite3.Connection) -> list[tuple[str, bool]]:
    """The group names Main has used, most entries first."""
    count: dict[tuple[str, bool], int] = {}
    for r in conn.execute("SELECT sort_json FROM assignment WHERE sort_json IS NOT NULL"):
        v = verdict(r)
        if v and v.get("group"):
            key = (str(v["group"]), bool(v.get("work")))
            count[key] = count.get(key, 0) + 1
    return sorted(count, key=lambda k: -count[k])


MAX_GROUPS = 6

MERGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups"],
    "properties": {
        "groups": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["old", "new"],
                "properties": {"old": {"type": "string"}, "new": {"type": "string"}},
            },
        }
    },
}


def merge_groups(conn: sqlite3.Connection, chat: ChatBackend, language: str) -> int:
    """When the groups have grown many or overlap ("作业", "课程作业", "写作作业"; "考勤与参与", "出勤与参与"),
    Main maps them onto a few clear ones (at most MAX_GROUPS, work and not work kept apart).
    Returns how many entries changed group."""
    used = groups(conn)
    if len(used) <= 1:
        return 0
    listing = "\n".join(f"- {g} ({'work to hand in' if w else 'not work'})" for g, w in used)
    task = (
        "You are Main of LINJA. Do not run any commands. These are the groups the student's Canvas entries are "
        f"sorted into. Merge groups that mean the same or overlap into one clear name in {language}, so that "
        f"there are at most {MAX_GROUPS} groups and each says plainly what it holds (for example homework, "
        "projects, peer review, exam and grade notices, attendance and participation, notices). Every name "
        f"must be in {language}: rename a group whose name is in another language. Never merge a "
        'work group with a not-work group. Return JSON {"groups": [{"old": name, "new": name}, ...]}, one '
        "item for every group listed, new = old when it stays.\n\n## Groups\n\n" + listing
    )
    result = chat.complete(task, MERGE_SCHEMA)
    rows = result.data.get("groups", []) if isinstance(result.data, dict) else []
    work_of = {g: w for g, w in used}
    mapping: dict[str, str] = {}
    for it in rows:
        old, new = str(it.get("old") or "").strip(), str(it.get("new") or "").strip()[:40]
        if old not in work_of:
            # Main may repeat the listing's note: "Homework (work to hand in)" means "Homework".
            old = re.sub("\\s*[(\uff08][^()\uff08\uff09]*[)\uff09]\\s*$", "", old)
        if old in work_of and new and new != old:
            # A name already used by the other side (work / not work) is not taken: kinds stay apart.
            if any(g == new and w != work_of[old] for g, w in used):
                continue
            mapping[old] = new
    changed = 0
    for r in conn.execute("SELECT id, sort_json FROM assignment WHERE sort_json IS NOT NULL").fetchall():
        v = verdict(r)
        if v and v.get("group") in mapping:
            v["group"] = mapping[v["group"]]
            conn.execute(
                "UPDATE assignment SET sort_json = ? WHERE id = ?", (json.dumps(v, ensure_ascii=False), r["id"])
            )
            changed += 1
    if changed:
        record_event(conn, "assignments_sorted", count=changed, merged=len(mapping))
    return changed


def sort_all(conn: sqlite3.Connection, chat: ChatBackend, language: str, max_calls: int = 10) -> int:
    total = 0
    for _ in range(max_calls):
        n = sort_some(conn, chat, language)
        total += n
        if n == 0:
            break
    if total and len(groups(conn)) > 1:
        try:
            merge_groups(conn, chat, language)
        except Exception as err:  # noqa: BLE001 - the groups stay as sorted; the page still works
            log.info("could not merge the groups: %s", err)
    return total
