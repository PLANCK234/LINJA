"""Finding an assignment's files wherever the course keeps them (REQUIREMENTS §4.9.1 找齐作业文件,
ARCHITECTURE §6).

Teachers often leave the assignment page bare and put the files elsewhere: a zip in a
"03_Courseworks" folder of Files, a module, a page (2026-11-27: a project with no attachment and no
description failed for want of its files). The program gathers likely candidates from the whole
course library by name, folder, kind and what the description and the announcements say; Main
judges which belong to this assignment; the program downloads them and copies them next to the
assignment's attachments. The course library's own files are never changed."""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from linja import prompts
from linja.core.db import record_event
from linja.packs.loader import data_block

log = logging.getLogger(__name__)

MAX_CANDIDATES = 30
MAX_FILES = 8
ANNOUNCEMENTS = 5
ANNOUNCEMENT_CHARS = 1500
DESCRIPTION_CHARS = 6000
FOLDER_WORDS = re.compile(r"coursework|assignment|homework|\bhw|project|\blab|作业|项目|任务|实验", re.IGNORECASE)
WORK_FILES = {".zip", ".tar", ".gz", ".tgz", ".7z", ".rar", ".ipynb", ".py", ".c", ".cpp", ".h", ".java", ".m",
              ".r", ".csv", ".json", ".txt", ".tex"}  # fmt: skip
DOCUMENTS = {".pdf", ".docx", ".doc", ".md", ".html"}
_STOP = {"the", "a", "an", "of", "and", "to", "for", "in", "on", "with", "assignment", "submission", "due", "part"}
_STOP |= {"i", "ii", "iii", "iv", "v", "vi"}  # "Project Atlas II": the part, not a word of the file's name

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["files", "missing"],
    "properties": {
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "why"],
                "properties": {"id": {"type": "integer"}, "why": {"type": "string"}},
            },
        },
        "missing": {"type": "array", "items": {"type": "string"}},
    },
}


def _loose(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def title_tokens(title: str) -> list[str]:
    """The words of a title that a file name may carry: "Coursework 1: Model audit" gives
    coursework, coursework1, model, audit."""
    words = re.findall(r"[a-z]+|\d+|[一-鿿]+", title.casefold())
    out: list[str] = []
    for i, w in enumerate(words):
        if w in _STOP or (len(w) < 2 and not w.isdigit()):
            continue
        if w.isdigit():
            if i and words[i - 1].isalpha() and words[i - 1] not in _STOP:
                out.append(words[i - 1] + w)  # "coursework" "1" -> "coursework1"
            continue
        out.append(w)
    return list(dict.fromkeys(out))


@dataclass
class Candidate:
    id: int
    title: str
    location: str
    size: int
    updated: str
    path: str | None
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)

    @property
    def shown(self) -> str:
        return f"{self.location}/{self.title}" if self.location else self.title


def _text(html_or_md: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_or_md))).strip()


def related_announcements(conn: sqlite3.Connection, course_id: int, title: str) -> list[tuple[str, str]]:
    """Announcements that speak of this assignment: (title, text), newest first."""
    whole = _loose(title)
    tokens = title_tokens(title)
    out: list[tuple[str, str]] = []
    for r in conn.execute(
        "SELECT title, path FROM course_file WHERE course_id = ? AND kind = 'announcement' AND path IS NOT NULL "
        "ORDER BY title DESC",
        (course_id,),
    ):
        try:
            body = _text(Path(r["path"]).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        hay = _loose(f"{r['title']} {body}")
        # "Coursework 2" in an announcement is enough: a numbered word names one assignment.
        numbered = [t for t in tokens if any(ch.isdigit() for ch in t)]
        if (
            (len(whole) >= 6 and whole[:24] in hay)
            or (numbered and any(t in hay for t in numbered))
            or (not numbered and tokens and all(t in hay for t in tokens))
        ):
            out.append((str(r["title"]), body[:ANNOUNCEMENT_CHARS]))
        if len(out) >= ANNOUNCEMENTS:
            break
    return out


def candidates(
    conn: sqlite3.Connection, course_id: int, title: str, description: str, announcements: list[tuple[str, str]]
) -> list[Candidate]:
    """The course's files most likely to be this assignment's, best first."""
    tokens = title_tokens(title)
    said = _loose(description)
    told = _loose(" ".join(f"{t} {b}" for t, b in announcements))
    out: list[Candidate] = []
    for r in conn.execute(
        "SELECT id, title, location, size, remote_updated_at, path, category FROM course_file WHERE course_id = ? "
        "AND kind IN ('file', 'assignment_file', 'page')",
        (course_id,),
    ):
        name, where = str(r["title"]), str(r["location"] or "")
        # The whole name, extension too: "model.py" is not named by every "model" in a description.
        key = _loose(name)
        hay = _loose(f"{name} {where}")
        c = Candidate(int(r["id"]), name, where, int(r["size"] or 0), str(r["remote_updated_at"] or ""), r["path"])
        hits = [t for t in tokens if t in hay]
        if hits:
            c.score += 2 * len(hits)
            c.reasons.append("title words: " + ", ".join(hits))
        if FOLDER_WORDS.search(f"{where} {name}"):
            c.score += 1
            c.reasons.append("in a folder for coursework")
        suffix = Path(name).suffix.lower()
        c.score += 1 if suffix in WORK_FILES else 0.5 if suffix in DOCUMENTS else 0
        if len(key) >= 4 and key in said:
            c.score += 4
            c.reasons.append("named in the description")
        if len(key) >= 4 and key in told:
            c.score += 3
            c.reasons.append("named in an announcement")
        if r["category"] == "slides":
            c.score -= 1
        if c.score >= 2:
            out.append(c)
    out.sort(key=lambda c: (-c.score, c.shown))
    return out[:MAX_CANDIDATES]


def _by_rules(cands: list[Candidate], title: str) -> list[tuple[Candidate, str]]:
    """Without Main: one candidate only, every title word in its name or folder, clearly ahead."""
    tokens = title_tokens(title)
    if not cands or not tokens:
        return []
    top = cands[0]
    hay = _loose(f"{top.title} {top.location}")
    clear = len(cands) == 1 or top.score > cands[1].score
    if clear and all(t in hay for t in tokens):
        return [(top, "every word of the title is in its name or folder")]
    return []


def ask_main(
    chat: Any, title: str, description: str, announcements: list[tuple[str, str]], cands: list[Candidate], language: str
) -> tuple[list[tuple[Candidate, str]], list[str]]:
    listing = "\n".join(f"{c.id} | {c.shown} | {c.size // 1024} KB | updated {c.updated[:10] or '?'}" for c in cands)
    sections = [
        ("Assignment", f"{title}\n\n{description[:DESCRIPTION_CHARS] or '(no description)'}"),
        ("Announcements about it", "\n\n".join(f"{t}\n{b}" for t, b in announcements) or "(none)"),
        ("Course files that may belong to it (id | folder/name | size | updated)", listing),
    ]
    _, block = data_block(sections)
    result = chat.complete(f"{prompts.main('assignment_files', language=language)}\n\n{block}\n", SCHEMA)
    answer = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
    by_id = {c.id: c for c in cands}
    picked: list[tuple[Candidate, str]] = []
    for item in answer.get("files") or []:
        c = by_id.get(int(item.get("id") or 0))
        if c is not None and all(c.id != p.id for p, _ in picked):
            picked.append((c, str(item.get("why") or "").strip()[:300]))
    missing = [str(m).strip()[:200] for m in answer.get("missing") or [] if str(m).strip()][:10]
    return picked[:MAX_FILES], missing


def find(
    conn: sqlite3.Connection,
    assignment: sqlite3.Row,
    adir: Path,
    description: str,
    chat: Any | None,
    fetch_library: Callable[[int], object] | None,
    language: str = "English",
) -> list[dict[str, str]]:
    """Find, fetch and copy this assignment's files into ``source/attachments``. Returns what was
    brought in ({name, where, why}); asked again only when the assignment or the candidates change."""
    aid, course_id, title = int(assignment["id"]), int(assignment["course_id"]), str(assignment["title"])
    anns = related_announcements(conn, course_id, title)
    cands = candidates(conn, course_id, title, description, anns)
    if not cands:
        return []
    mark = f"assignment-files:{aid}"
    digest = hashlib.sha256(
        json.dumps([str(assignment["content_hash"] or ""), [c.id for c in cands]]).encode()
    ).hexdigest()
    row = conn.execute("SELECT fired_at FROM job_mark WHERE key = ?", (mark,)).fetchone()
    if row is not None and row[0] == digest:
        return []
    picked: list[tuple[Candidate, str]] = []
    asked = False
    if chat is not None:
        try:
            picked, _ = ask_main(chat, title, description, anns, cands, language)
            asked = True
        except Exception as err:  # noqa: BLE001 - the rule below stands in; the to-dos still list what is missing
            log.info("Main could not pick the assignment's files: %s", f"{type(err).__name__}: {err}"[:300])
    if not asked:
        picked = _by_rules(cands, title)
    att = adir / "source" / "attachments"
    have = {p.name.casefold() for p in att.glob("*")} if att.is_dir() else set()
    brought: list[dict[str, str]] = []
    for c, why in picked:
        if c.title.casefold() in have:
            continue
        path = c.path
        if not path and fetch_library is not None:
            try:
                fetch_library(c.id)
            except Exception as err:  # noqa: BLE001 - said in the event; the to-do lists the file as missing
                record_event(conn, "assignment_file_failed", "assignment", aid, file_id=c.id, error=type(err).__name__)
                continue
            path = conn.execute("SELECT path FROM course_file WHERE id = ?", (c.id,)).fetchone()["path"]
        if not path or not Path(path).is_file():
            continue
        att.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, att / Path(path).name)
        have.add(Path(path).name.casefold())
        brought.append({"name": Path(path).name, "where": c.location, "why": why})
    if brought:
        record_event(conn, "assignment_files_found", "assignment", aid, files=brought, by="main" if asked else "rule")
    conn.execute(
        "INSERT INTO job_mark (key, fired_at) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET fired_at = excluded.fired_at",
        (mark, digest),
    )
    return brought
