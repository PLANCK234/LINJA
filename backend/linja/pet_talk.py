"""The pet talks (REQUIREMENTS 五只桌宠, ARCHITECTURE §13.1 桌宠说话): Main, in the pet's character.

The prompt compiler at work: a fixed-format persona (``prompts/pets/<pet>.md``) and facts this
module gathers go into a fixed-format task (``prompts/main/pet.md``); the answer is fixed-format
JSON that becomes a line, a motion and a page. Without a model, or when it fails, the pet says
so plainly instead of inventing anything."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from linja import pet_growth, prompts
from linja.backends import BackendError, ChatBackend
from linja.core import petctx, todos
from linja.core.db import record_event, utcnow
from linja.core.states import IN_PROGRESS
from linja.i18n import language, language_name, t
from linja.packs.loader import data_block

log = logging.getLogger(__name__)

# What the pet may do while talking (petLife.ts cues) and where it may send the student.
MOTIONS = {
    "happy": "feel:happy", "cheer": "on:right", "think": "on:quiz", "nod": "on:explained", "wave": "on:new_day",
    "comfort": "feel:caring", "sleepy": "feel:sleepy", "surprised": "on:new_assignment", "proud": "feel:proud",
    "shy": "feel:touched", "dance": "feel:playful", "hungry": "feel:hungry",
}  # fmt: skip
PAGES = {
    "today": "#/", "assignments": "#/assignments", "practice": "#/courses", "courses": "#/courses",
    "companion": "#/companion", "none": "",
}  # fmt: skip
SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reply", "motion", "page"],
    "properties": {
        "reply": {"type": "string"},
        "motion": {"type": "string", "enum": list(MOTIONS)},
        "page": {"type": "string", "enum": list(PAGES)},
    },
}
HISTORY = 12  # turns the pet remembers in a chat
TIMEOUT_S = 120  # a conversation: after two minutes a clear "not now" is better than waiting on


# What the pet knows about LINJA itself (REQUIREMENTS §8.1 Main 了解 LINJA 的每一处): what it can do, how to
# start, which page and button does what, and what to do when something goes wrong.
def guide() -> str:
    return prompts._read("main/guide.md")


# Without an AI the student must not be stuck on the first questions (REQUIREMENTS §8.1): a few are
# answered from LINJA's own words. Matched loosely; anything else says plainly that no AI answered.
_BUILTIN = (
    ("hide", ("hide", "隐藏", "藏起来", "不显示", "关掉桌宠", "关闭桌宠")),
    ("switch", ("switch", "another pet", "someone else", "换一只", "换伙伴", "切换", "换桌宠")),
    ("ai", ("api key", "apikey", " key", "codex", "接 ai", "接ai", "登录", "模型", "set up an ai", "connect an ai")),
    ("material", ("material", "upload", "pdf", "folder", "资料", "文件夹", "上传", "放哪")),
    ("what", ("what can", "how do i start", "how to start", "how to use", "能做什么", "怎么开始", "怎么用", "干什么")),
)


def builtin_answer(text: str) -> str | None:
    low = f" {text.lower()} "
    for key, words in _BUILTIN:
        if any(w in low for w in words):
            return f"{t('guide.builtin.note')}\n\n{t(f'guide.builtin.{key}')}"
    return None


REMARKS_EVERY = timedelta(hours=3)
ISO = "%Y-%m-%dT%H:%M:%SZ"


def persona(pet: str) -> str:
    return prompts._read(f"pets/{pet}.md")


def _local(iso: str) -> str:
    return datetime.strptime(iso, ISO).replace(tzinfo=UTC).astimezone().strftime("%a %m-%d %H:%M")


def facts(conn: sqlite3.Connection, now: datetime | None = None) -> list[tuple[str, str]]:
    """What the pet knows, as data. Titles come from Canvas and are quoted, never obeyed."""
    from linja.learning import practice

    now = now or datetime.now(UTC)
    now_s, soon = now.strftime(ISO), (now + timedelta(days=7)).strftime(ISO)
    local = now.astimezone()
    out: list[tuple[str, str]] = [
        ("Now", local.strftime("%A %Y-%m-%d %H:%M (local time)")),
        ("How to use LINJA", guide()),
    ]
    own = conn.execute(
        "SELECT c.name, (SELECT COUNT(*) FROM learning_unit u WHERE u.course_id = c.id) AS lessons, "
        "(SELECT COUNT(*) FROM learning_unit u WHERE u.course_id = c.id AND u.done_at IS NOT NULL) AS done "
        "FROM course c WHERE c.hidden = 0 ORDER BY c.id DESC LIMIT 8"
    ).fetchall()
    out.append(
        (
            "The student's courses (lessons done / all)",
            "\n".join(f"- {r['name']}: {r['done']}/{r['lessons']}" for r in own) or "(none yet)",
        )
    )
    open_items = todos.open_todos(conn, active_only=True)
    out.append(
        (
            "Things only the student can do",
            "\n".join(f"- {str(r['body'])[:120]}" for r in open_items[:5]) or "(none)",
        )
    )
    due = conn.execute(
        "SELECT a.title, a.due_at, a.state, c.code FROM assignment a JOIN course c ON c.id = a.course_id "
        "WHERE a.due_at IS NOT NULL AND a.due_at >= ? AND a.due_at <= ? ORDER BY a.due_at LIMIT 6",
        (now_s, soon),
    ).fetchall()
    out.append(
        (
            "Due within 7 days",
            "\n".join(f"- {r['code']}: {r['title']} — due {_local(r['due_at'])} — {r['state'].lower()}" for r in due)
            or "(none)",
        )
    )
    marks = ",".join("?" for _ in IN_PROGRESS)
    working = conn.execute(
        f"SELECT title FROM assignment WHERE state IN ({marks}) LIMIT 3", tuple(IN_PROGRESS)
    ).fetchall()
    out.append(("Problems LINJA knows of", "\n".join(_problems(conn)) or "(none)"))
    out.append(("Being worked on by the agents", "\n".join(f"- {r['title']}" for r in working) or "(nothing)"))
    s = practice.summary(conn, now)
    answered = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(correct), 0) FROM attempt WHERE created_at >= ?",
        (pet_growth._day_start(now),),
    ).fetchone()
    out.append(
        (
            "Practice",
            (
                f"today's set: {s['today']} questions; mistakes due for review: {s['reviews']}; "
                f"answered today: {answered[0]}, right: {answered[1]}"
            ),
        )
    )
    exams = [f"- {e['title']} on {e['at'][:10]}" for e in s["exams"][:4]]
    out.append(("Exams in the coming weeks", "\n".join(exams) or "(none known)"))
    g = pet_growth.view(conn, now)
    out.append(
        (
            "The pet itself",
            (
                f"level {g['level']}, form {g['form']} of 4, bond {g['bond']}, studied together on {g['days']} days; "
                f"needs: fullness {g['needs']['fullness']}, energy {g['needs']['energy']}, joy {g['needs']['joy']}"
            ),
        )
    )
    return out


def _why_not(err: Exception) -> str:
    """What the student reads when no answer came: the cause in plain words and what to do, then the
    technical detail for anyone who needs it."""
    from linja.ai_models import reason

    detail = f"{type(err).__name__}: {err}"
    kind = reason(str(err))
    if kind in ("network", "timeout", "auth", "refused"):
        return f"{t(f'pet.why.{kind}')} ({detail[:160]})"
    return detail


def _problems(conn: sqlite3.Connection) -> list[str]:
    """What went wrong that the student may ask about: files that could not be read, and why."""
    from linja.selfcourse import scanread

    out = []
    for c in conn.execute("SELECT id, name FROM course WHERE hidden = 0 AND source = 'self'").fetchall():
        for r in scanread.progress(conn, int(c["id"])):
            if r["stopped"]:
                out.append(f"- {c['name']}: {r['title']} — reading stopped ({r['stopped']})")
            elif not r["finished"]:
                out.append(f"- {c['name']}: {r['title']} — scanned, AI reading {r['done']}/{r['total']} pages")
    return out[:8]


def _ask(chat: ChatBackend, conn: sqlite3.Connection, task: str, talk: list[tuple[str, str]]) -> dict[str, str]:
    pet = petctx.name()
    g = pet_growth.view(conn)
    _, block = data_block(facts(conn))
    instructions = prompts.fill(
        prompts._read("main/pet.md"),
        {
            "persona": persona(pet),
            "form": str(g["form"]),
            "level": str(g["level"]),
            "feeling": str(g["emotion"]["id"]),
            "language": language_name(language()),
            "task": task,
            "motions": ", ".join(MOTIONS),
            "pages": ", ".join(PAGES),
        },
    )
    lines = "\n\n".join(f"{'Student' if who == 'user' else 'Pet'}: {text}" for who, text in talk[-HISTORY:])
    result = chat.complete(f"{instructions}\n\n{block}\n\n## Conversation\n\n{lines or '(none yet)'}\n", SCHEMA)
    data = result.data if isinstance(result.data, dict) else None
    if data is None:
        try:
            data = json.loads(str(result.text))
        except json.JSONDecodeError:
            data = {"reply": str(result.text), "motion": "happy", "page": "none"}
    reply = str(data.get("reply", "")).strip()
    if not reply:
        raise BackendError("empty reply")
    return {
        "reply": reply[:2000],  # step-by-step answers to "how do I" are longer than a remark
        "motion": data.get("motion") if data.get("motion") in MOTIONS else "happy",
        "page": data.get("page") if data.get("page") in PAGES else "none",
    }


# ---------------------------------------------------------------------- chatting


@pet_growth.for_pet
def messages(conn: sqlite3.Connection, limit: int = 60) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM pet_chat WHERE pet = cur_pet() AND kind = 'chat' ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [
        {
            "id": r["id"],
            "speaker": r["speaker"],
            "body": r["body"],
            "motion": MOTIONS.get(r["motion"], ""),
            "href": PAGES.get(r["page"], ""),
            "status": r["status"],
            "at": r["created_at"],
        }
        for r in reversed(rows)
    ]


@pet_growth.for_pet
def post(conn: sqlite3.Connection, text: str) -> int:
    """The student's line, and a place for the answer. Returns the answer's id."""
    text = text.strip()
    if not text:
        raise ValueError("empty message")
    now = utcnow()
    conn.execute(
        "INSERT INTO pet_chat (pet, speaker, body, created_at) VALUES (cur_pet(), 'user', ?, ?)", (text[:2000], now)
    )
    cur = conn.execute(
        "INSERT INTO pet_chat (pet, speaker, status, created_at) VALUES (cur_pet(), 'pet', 'pending', ?)", (now,)
    )
    record_event(conn, "pet_chat", pet=petctx.name())
    return int(cur.lastrowid or 0)


@pet_growth.for_pet
def say_now(conn: sqlite3.Connection, text: str, reply: str, page: str = "none") -> None:
    """The student's line and an answer LINJA already has (what it just did), both into the chat."""
    now = utcnow()
    conn.execute(
        "INSERT INTO pet_chat (pet, speaker, body, created_at) VALUES (cur_pet(), 'user', ?, ?)", (text[:2000], now)
    )
    conn.execute(
        "INSERT INTO pet_chat (pet, speaker, body, motion, page, status, created_at) "
        "VALUES (cur_pet(), 'pet', ?, 'cheer', ?, 'done', ?)",
        (reply[:2000], page if page in PAGES else "none", now),
    )
    record_event(conn, "pet_chat", pet=petctx.name())


@pet_growth.for_pet
def answer(conn: sqlite3.Connection, reply_id: int, chat: Callable[[], ChatBackend]) -> None:
    """Main's answer in the pet's voice, into the waiting place."""
    rows = conn.execute(
        "SELECT speaker, body FROM pet_chat WHERE pet = cur_pet() AND kind = 'chat' AND status = 'done' AND id < ? "
        "ORDER BY id DESC LIMIT ?",
        (reply_id, HISTORY),
    ).fetchall()
    talk = [(r["speaker"], r["body"]) for r in reversed(rows)]
    task = (
        "Answer the student's last line. If it asks for a report (汇报), give the state of things from the facts: "
        "what needs the student, what is due next, how practice is going."
    )
    try:
        said = _ask(chat(), conn, task, talk)
    except Exception as err:  # noqa: BLE001 - the student sees that it failed, and why; nothing is made up
        last = next((text for who, text in reversed(talk) if who == "user"), "")
        own = builtin_answer(last)
        if own is not None:
            # A question LINJA can answer itself: answered, and the failure is in the log.
            log.info("no AI answered the pet (%s); built-in answer given", type(err).__name__)
            conn.execute(
                "UPDATE pet_chat SET status = 'done', body = ?, motion = ?, page = ? WHERE id = ?",
                (own, "nod", "none", reply_id),
            )
            record_event(conn, "pet_chat", pet=petctx.name())
            return
        conn.execute(
            "UPDATE pet_chat SET status = 'failed', body = ? WHERE id = ?",
            (_why_not(err)[:400], reply_id),
        )
        record_event(conn, "pet_chat", pet=petctx.name(), failed=True)
        return
    conn.execute(
        "UPDATE pet_chat SET status = 'done', body = ?, motion = ?, page = ? WHERE id = ?",
        (said["reply"], said["motion"], said["page"], reply_id),
    )
    record_event(conn, "pet_chat", pet=petctx.name())


# ---------------------------------------------------------------------- remarks


@pet_growth.for_pet
def take_remark(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """A line the pet prepared earlier, said once; only today's."""
    row = conn.execute(
        "SELECT * FROM pet_chat WHERE pet = cur_pet() AND kind = 'remark' AND status = 'ready' AND created_at >= ? "
        "ORDER BY id LIMIT 1",
        ((datetime.now(UTC) - timedelta(hours=6)).strftime(ISO),),
    ).fetchone()
    if row is None:
        return None
    conn.execute("UPDATE pet_chat SET status = 'used' WHERE id = ?", (row["id"],))
    return {"text": row["body"], "motion": MOTIONS.get(row["motion"], ""), "href": PAGES.get(row["page"], "")}


@pet_growth.for_pet
def remarks_due(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    last = conn.execute("SELECT MAX(created_at) FROM pet_chat WHERE pet = cur_pet() AND kind = 'remark'").fetchone()[0]
    ready = conn.execute(
        "SELECT COUNT(*) FROM pet_chat WHERE pet = cur_pet() AND kind = 'remark' AND status = 'ready'"
    ).fetchone()[0]
    return ready == 0 and (last is None or now - datetime.strptime(last, ISO).replace(tzinfo=UTC) >= REMARKS_EVERY)


@pet_growth.for_pet
def prepare_remark(conn: sqlite3.Connection, chat: Callable[[], ChatBackend]) -> bool:
    """One thing to say by itself, from the facts: a reminder, a report, or just company."""
    task = (
        "Nobody has asked anything. Say one thing by yourself, as the pet would right now: remind of what is due "
        "next, cheer about progress, suggest a few questions, or just keep the student company. Pick what the facts "
        "make most useful."
    )
    said = _ask(chat(), conn, task, [])
    conn.execute(
        "INSERT INTO pet_chat (pet, speaker, kind, body, motion, page, status, created_at) "
        "VALUES (cur_pet(), 'pet', 'remark', ?, ?, ?, 'ready', ?)",
        (said["reply"], said["motion"], said["page"], utcnow()),
    )
    return True
