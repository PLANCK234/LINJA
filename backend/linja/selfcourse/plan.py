"""Planning a course of one's own with the Coach (REQUIREMENTS §4.15 对 Coach 说想学什么).

A short conversation (coach/intake.md, at most three rounds of questions) ends in a plan: goal,
level, time, stages, and the material in three lists: what the folder has, what the Searcher can
find, what the student must find. The last list becomes material to-dos; when a file that is one
of them turns up in the folder, Main says so (main/match.md) and the to-do is done.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from linja import prompts
from linja.backends import ChatBackend
from linja.core import todos
from linja.core.db import record_event, utcnow
from linja.i18n import t
from linja.library.sync import text_of
from linja.packs.loader import data_block

MAX_ROUNDS = 3
HEAD_CHARS = 400

_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["what", "search", "why"],
    "properties": {"what": {"type": "string"}, "search": {"type": "string"}, "why": {"type": "string"}},
}
# What the student wants learned and how (REQUIREMENTS §4.15 学什么拆什么): parts of the index, and the
# course's own requirements; "change" false leaves each as it is.
_SCOPE: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["change", "parts"],
    "properties": {
        "change": {"type": "boolean"},
        "parts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["file", "from", "to", "depth"],
                "properties": {
                    "file": {"type": "string"},
                    "from": {"type": "integer"},
                    "to": {"type": "integer"},
                    "depth": {"type": "string", "enum": ["deep", "normal", "light"]},
                },
            },
        },
    },
}
_SETTINGS: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["change", "lesson_minutes", "max_lessons", "questions_per_lesson", "notes"],
    "properties": {
        "change": {"type": "boolean"},
        "lesson_minutes": {"type": "integer"},
        "max_lessons": {"type": "integer"},
        "questions_per_lesson": {"type": "integer"},
        "notes": {"type": "string"},
    },
}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["done", "reply", "plan", "scope", "settings"],
    "properties": {
        "done": {"type": "boolean"},
        "reply": {"type": "string"},
        "scope": _SCOPE,
        "settings": _SETTINGS,
        "plan": {
            "type": "object",
            "additionalProperties": False,
            "required": ["goal", "level", "hours_per_week", "deadline", "stages", "materials"],
            "properties": {
                "goal": {"type": "string"},
                "level": {"type": "string"},
                "hours_per_week": {"type": "number"},
                "deadline": {"type": "string"},
                "stages": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["title", "covers"],
                        "properties": {"title": {"type": "string"}, "covers": {"type": "string"}},
                    },
                },
                "materials": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["have", "find", "ask_user"],
                    "properties": {
                        "have": {"type": "array", "items": {"type": "string"}},
                        "find": {"type": "array", "items": _ITEM},
                        "ask_user": {"type": "array", "items": _ITEM},
                    },
                },
            },
        },
    },
}


def state(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM course_plan WHERE course_id = ?", (course_id,)).fetchone()
    if row is None:
        return {"status": "none", "plan": {}, "talk": []}
    return {"status": row["status"], "plan": json.loads(row["plan"]), "talk": json.loads(row["talk"])}


def _save(
    conn: sqlite3.Connection, course_id: int, status: str, plan: dict[str, Any], talk: list[dict[str, str]]
) -> None:
    conn.execute(
        "INSERT INTO course_plan (course_id, plan, talk, status, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (course_id) DO UPDATE SET plan = excluded.plan, talk = excluded.talk, status = excluded.status, "
        "updated_at = excluded.updated_at",
        (course_id, json.dumps(plan, ensure_ascii=False), json.dumps(talk, ensure_ascii=False), status, utcnow()),
    )


def _folder_facts(conn: sqlite3.Connection, course: sqlite3.Row) -> str:
    cdir = Path(course["dir"])
    lines = []
    for r in conn.execute(
        "SELECT id, title, text_chars FROM course_file WHERE course_id = ? AND path IS NOT NULL ORDER BY id LIMIT 60",
        (course["id"],),
    ):
        head = " ".join(text_of(cdir, int(r["id"]))[:HEAD_CHARS].split())
        lines.append(f"- {r['title']} ({r['text_chars']} characters): {head}")
    return "\n".join(lines) or "(the folder is empty)"


def say(conn: sqlite3.Connection, course_id: int, text: str, coach: ChatBackend, language: str) -> dict[str, Any]:
    """The student's line and the Coach's answer: more questions, or the plan."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        raise LookupError(f"course {course_id}")
    now = state(conn, course_id)
    talk = list(now["talk"])
    if text.strip():
        talk.append({"who": "user", "text": text.strip()[:2000]})
    rounds = sum(1 for x in talk if x["who"] == "coach" and x.get("kind") != "opening")  # the index is no question
    from linja.selfcourse import scope

    study = scope.settings(conn, course_id)
    sections = [
        ("Course", f"name: {course['name']}\ngoal given: {course['goal'] or '(none)'}"),
        ("Material in the folder", _folder_facts(conn, course)),
        ("Index of the material (what is in the scope is cut into lessons)", scope.describe(conn, course_id)),
        ("The course's requirements now (0: the default)", json.dumps(study, ensure_ascii=False)),
    ]
    _, block = data_block(sections)
    lines = "\n\n".join(f"{'Student' if x['who'] == 'user' else 'Coach'}: {x['text']}" for x in talk[-12:])
    must = "\n\nYou have asked enough: write the plan now (done = true)." if rounds >= MAX_ROUNDS else ""
    result = coach.complete(
        f"{prompts.coach('intake', language=language)}{must}\n\n{block}\n\n"
        f"## Conversation\n\n{lines or '(none yet)'}\n",
        SCHEMA,
    )
    data = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
    reply = str(data.get("reply") or "").strip()
    plan = data.get("plan") if isinstance(data.get("plan"), dict) else {}
    done = bool(data.get("done")) or rounds >= MAX_ROUNDS
    changed = _wishes(conn, course_id, data)
    if changed["problems"]:
        reply += "\n\n" + t("self.scope.problems", items="; ".join(changed["problems"][:5]))
    talk.append({"who": "coach", "text": reply[:3000]})
    first = now["status"] != "planned"
    _save(conn, course_id, "planned" if done else "asking", plan, talk)
    if done:
        apply(conn, course_id, plan)
    record_event(conn, "course_planned" if done else "course_plan_asked", "course", course_id)
    return {"done": done, "reply": reply, "plan": plan, "talk": talk, "first": first, **changed}


def _wishes(conn: sqlite3.Connection, course_id: int, data: dict[str, Any]) -> dict[str, Any]:
    """What the student asked for, through the Coach: the scope and the course's requirements, checked
    by the program (files and pages of this course, numbers in range). Says whether the lessons must be
    cut again: "scope" (only what changed) or "all" (a new lesson length)."""
    from linja.selfcourse import scope

    out: dict[str, Any] = {"scope": False, "recut": False, "problems": []}
    s = data.get("scope") or {}
    if s.get("change"):
        parts = []
        for x in s.get("parts") or []:
            key = str(x.get("file") or "")
            if not key.startswith("f") or not key[1:].isdigit():
                out["problems"].append(f"no file {key}")
                continue
            parts.append(scope.Part(int(key[1:]), int(x.get("from") or 0), int(x.get("to") or 0), str(x.get("depth"))))
        out["problems"] += scope.replace(conn, course_id, parts, "user")
        out["scope"] = True
    w = data.get("settings") or {}
    if w.get("change"):
        before = scope.settings(conn, course_id)
        now, trouble = scope.set_settings(conn, course_id, w)
        out["problems"] += trouble
        out["recut"] = now["lesson_minutes"] != before["lesson_minutes"]
        out["scope"] = out["scope"] or now["max_lessons"] != before["max_lessons"]
    return out


def apply(conn: sqlite3.Connection, course_id: int, plan: dict[str, Any]) -> None:
    """The goal on the course, and a to-do for each piece of material the student must find."""
    goal = str(plan.get("goal") or "").strip()
    if goal:
        conn.execute("UPDATE course SET goal = ? WHERE id = ? AND goal = ''", (goal[:500], course_id))
    asked = (plan.get("materials") or {}).get("ask_user") or []
    for n, item in enumerate(asked[:8], start=1):
        what = str(item.get("what") or "").strip()
        if not what:
            continue
        ref = f"plan:{course_id}:{n}"
        if conn.execute("SELECT 1 FROM todo WHERE source_ref = ? AND status = 'open'", (ref,)).fetchone():
            continue
        body = t("todo.material", what=what[:300], why=str(item.get("why") or "").strip()[:300])
        todos.add(conn, todos.NewTodo(todos.Kind.MATERIAL, "info", body, excerpt=what[:300], source_ref=ref))


def wanted(conn: sqlite3.Connection, course_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM todo WHERE kind = 'material' AND status = 'open' AND source_ref LIKE ?", (f"plan:{course_id}:%",)
    ).fetchall()


MATCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["matches"],
    "properties": {
        "matches": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["item", "file"],
                "properties": {"item": {"type": "string"}, "file": {"type": "string"}},
            },
        }
    },
}


def match_new(conn: sqlite3.Connection, course_id: int, file_ids: list[int], main: ChatBackend) -> list[int]:
    """New files that are material the student was asked to find: those to-dos are done."""
    items = wanted(conn, course_id)
    if not items or not file_ids:
        return []
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    cdir = Path(course["dir"])
    files = conn.execute(
        f"SELECT * FROM course_file WHERE id IN ({','.join('?' for _ in file_ids)}) AND course_id = ?",
        (*file_ids, course_id),
    ).fetchall()
    sections = [
        ("Requested", "\n".join(f"- i{r['id']}: {r['excerpt'] or r['body']}" for r in items)),
        (
            "New files",
            "\n".join(
                f"- f{r['id']}: {r['title']}: {' '.join(text_of(cdir, int(r['id']))[:HEAD_CHARS].split())}"
                for r in files
            ),
        ),
    ]
    _, block = data_block(sections)
    result = main.complete(f"{prompts.main('match')}\n\n{block}\n", MATCH_SCHEMA)
    data = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
    known = {f"i{r['id']}": int(r["id"]) for r in items}
    done = []
    for m in data.get("matches") or []:
        tid = known.get(str(m.get("item")))
        if tid is not None and str(m.get("file")) in {f"f{r['id']}" for r in files}:
            todos.resolve(conn, tid)
            done.append(tid)
    return done
