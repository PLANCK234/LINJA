"""Translations of learning content, ready before the student asks for them
(REQUIREMENTS §4.10.01, ARCHITECTURE 9.2, owner 2026-11-23).

The original stays the only thing that is answered and graded; a translation changes
what is shown. One that does not keep the original's formulas, code, blanks or options
is not used: a wrong translation teaches the wrong thing."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from linja.backends import ChatBackend
from linja.core.db import record_event, utcnow

POINTS_PER_CALL = 8
QUESTIONS_PER_CALL = 10
DOC_CHARS = 24_000  # longer documents stay in the original language

_HAN = re.compile(r"[一-鿿]")
_WORD = re.compile(r"[A-Za-z]{2,}")
_CODE = re.compile(r"```.*?```|`[^`]*`|\$\$.*?\$\$|\$[^$\n]*\$", re.DOTALL)
_BLANK = re.compile(r"_{3,}")


def language_of(text: str) -> str:
    """``zh`` or ``en``: which of the two a text is written in. Code and formulas say
    nothing about the language."""
    plain = _CODE.sub(" ", text)
    return "zh" if len(_HAN.findall(plain)) > len(_WORD.findall(plain)) * 0.5 else "en"


def other(lang: str) -> str:
    return "zh" if lang == "en" else "en"


def course_language(conn: sqlite3.Connection, course_id: int) -> str:
    """The language the Coach writes a course in: a course that already has Chinese
    points goes on in Chinese, so one course is never half and half."""
    n = {"zh": 0, "en": 0}
    for r in conn.execute("SELECT title, body FROM knowledge_point WHERE course_id = ? LIMIT 200", (course_id,)):
        n[language_of(f"{r['title']} {r['body']}")] += 1
    return "zh" if n["zh"] > n["en"] else "en"


# ------------------------------------------------------------------ sources


def _point(r: sqlite3.Row) -> dict[str, Any]:
    return {"title": r["title"], "chapter": r["chapter"], "body": r["body"]}


def _question(r: sqlite3.Row) -> dict[str, Any]:
    # A choice answer is one of the options and a true/false answer is a keyword: neither
    # is translated by itself, so it can never drift from what is graded.
    answer = "" if r["kind"] in ("choice", "true_false") else r["answer"]
    return {
        "stem": r["stem"],
        "options": [str(o) for o in json.loads(r["options_json"] or "[]")],
        "answer": answer,
        "explanation": r["explanation"],
    }


def source_hash(data: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _language(data: dict[str, Any]) -> str:
    return language_of(" ".join(str(v) for k, v in data.items() if k in ("title", "body", "stem", "text")))


# ------------------------------------------------------------------ checking


def faithful(src: str, dst: str) -> bool:
    """Same formulas, code fences and blanks (their number), and not empty."""
    if bool(src.strip()) != bool(dst.strip()):
        return False
    return (
        src.count("$") == dst.count("$")
        and src.count("```") == dst.count("```")
        and len(_BLANK.findall(src)) == len(_BLANK.findall(dst))
    )


def accept(src: dict[str, Any], got: dict[str, Any], target: str) -> dict[str, Any] | None:
    """The translated fields, or None when they do not keep to the original."""
    out: dict[str, Any] = {}
    for key, value in src.items():
        new = got.get(key)
        if isinstance(value, list):
            if not isinstance(new, list) or len(new) != len(value):
                return None
            new = [str(x) for x in new]
            if not all(faithful(a, b) for a, b in zip(value, new, strict=True)):
                return None
        else:
            new = str(new or "")
            if not faithful(value, new):
                return None
        out[key] = new
    longest = max((v for v in out.values() if isinstance(v, str)), key=len, default="")
    original = max((v for v in src.values() if isinstance(v, str)), key=len, default="")
    # A short term ("SVM") may look the same in both languages; a whole text may not.
    if len(_WORD.findall(_CODE.sub(" ", original))) > 12 and target == "zh" and language_of(longest) != "zh":
        return None
    if len(_HAN.findall(original)) > 20 and target == "en" and language_of(longest) != "en":
        return None
    return out


def save(
    conn: sqlite3.Connection, entity: str, entity_id: int, lang: str, src: dict[str, Any], data: dict[str, Any] | None
) -> None:
    """``data`` None: the translation was not usable; remembered, so the same text is
    not sent again and again."""
    conn.execute(
        "INSERT INTO translation (entity, entity_id, lang, source_hash, status, data_json, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(entity, entity_id, lang) DO UPDATE SET "
        "source_hash = excluded.source_hash, status = excluded.status, data_json = excluded.data_json, "
        "updated_at = excluded.updated_at",
        (
            entity,
            entity_id,
            lang,
            source_hash(src),
            "failed" if data is None else "done",
            json.dumps(data or {}, ensure_ascii=False),
            utcnow(),
        ),
    )


# ------------------------------------------------------------------ reading


def stored(
    conn: sqlite3.Connection, entity: str, sources: dict[int, dict[str, Any]]
) -> dict[int, tuple[str, dict[str, Any]]]:
    """Usable translations of ``sources`` (id -> original fields): id -> (lang, fields).
    A translation of an older text is not shown."""
    if not sources:
        return {}
    out: dict[int, tuple[str, dict[str, Any]]] = {}
    ids = list(sources)
    for start in range(0, len(ids), 400):
        group = ids[start : start + 400]
        marks = ",".join("?" for _ in group)
        for r in conn.execute(
            f"SELECT * FROM translation WHERE entity = ? AND status = 'done' AND entity_id IN ({marks})",
            (entity, *group),
        ):
            src = sources[int(r["entity_id"])]
            if r["source_hash"] == source_hash(src):
                out[int(r["entity_id"])] = (r["lang"], json.loads(r["data_json"]))
    return out


def point_translations(conn: sqlite3.Connection, rows: Iterable[sqlite3.Row]) -> dict[int, dict[str, Any]]:
    """Knowledge point id -> ``tr`` as the API gives it."""
    found = stored(conn, "knowledge_point", {int(r["id"]): _point(r) for r in rows})
    return {i: {"lang": lang, **data} for i, (lang, data) in found.items()}


def add_question_tr(conn: sqlite3.Connection, views: list[dict[str, Any]], key: str = "id") -> list[dict[str, Any]]:
    """Put ``tr`` on question views. Answer and explanation only where the view itself
    gives them, so a translation never reveals what the original hides."""
    ids = [int(v[key]) for v in views]
    rows: dict[int, sqlite3.Row] = {}
    for start in range(0, len(ids), 400):
        group = ids[start : start + 400]
        for r in conn.execute(f"SELECT * FROM question WHERE id IN ({','.join('?' for _ in group)})", group):
            rows[int(r["id"])] = r
    found = stored(conn, "question", {i: _question(r) for i, r in rows.items()})
    titles = _titles(conn, rows.values())
    for v in views:
        qid = int(v[key])
        got = found.get(qid)
        if got is None:
            continue
        lang, data = got
        tr: dict[str, Any] = {"lang": lang, "stem": data["stem"], "options": data["options"]}
        title = titles.get(int(rows[qid]["knowledge_point_id"] or 0))
        if title and title[0] == lang:
            tr["point"] = title[1]
        if "answer" in v:
            tr["explanation"] = data["explanation"]
            tr["answer"] = data["answer"]
            options = json.loads(rows[qid]["options_json"] or "[]")
            if rows[qid]["kind"] == "choice" and rows[qid]["answer"] in options:
                tr["answer"] = data["options"][options.index(rows[qid]["answer"])]
        v["tr"] = tr
    return views


def _titles(conn: sqlite3.Connection, questions: Iterable[sqlite3.Row]) -> dict[int, tuple[str, str]]:
    ids = sorted({int(q["knowledge_point_id"]) for q in questions if q["knowledge_point_id"]})
    out: dict[int, tuple[str, str]] = {}
    for start in range(0, len(ids), 400):
        group = ids[start : start + 400]
        rows = conn.execute(
            f"SELECT * FROM knowledge_point WHERE id IN ({','.join('?' for _ in group)})", group
        ).fetchall()
        for i, tr in point_translations(conn, rows).items():
            out[i] = (tr["lang"], tr["title"])
    return out


def accepted_answer(conn: sqlite3.Connection, question: sqlite3.Row) -> list[str]:
    """The translated answer of a fill-in question: a student who reads it in the other
    language may write the term in that language."""
    if question["kind"] != "fill":
        return []
    found = stored(conn, "question", {int(question["id"]): _question(question)}).get(int(question["id"]))
    return [found[1]["answer"]] if found and found[1]["answer"].strip() else []


def document_tr(conn: sqlite3.Connection, entity: str, entity_id: int, text: str) -> dict[str, Any] | None:
    found = stored(conn, entity, {entity_id: {"text": text}}).get(entity_id)
    return {"lang": found[0], "text": found[1]["text"]} if found else None


# ------------------------------------------------------------------ the job


@dataclass
class Batch:
    """One Translator call: items of one kind, one course and one direction."""

    entity: str
    course_id: int | None
    target: str
    items: list[tuple[int, dict[str, Any]]]


def _visible_courses(conn: sqlite3.Connection) -> list[int]:
    return [
        int(r["id"])
        for r in conn.execute(
            "SELECT id FROM course WHERE hidden = 0 AND (current = 1 OR pinned = 1) ORDER BY sort_order IS NULL, "
            "sort_order, id"
        )
    ]


def _missing(
    conn: sqlite3.Connection, entity: str, sources: list[tuple[int, dict[str, Any]]], older: bool, limit: int
) -> tuple[str, list[tuple[int, dict[str, Any]]]]:
    """The first ``limit`` items without an up-to-date translation, all in one direction."""
    known = {
        int(r["entity_id"]): (r["lang"], r["source_hash"])
        for r in conn.execute("SELECT entity_id, lang, source_hash FROM translation WHERE entity = ?", (entity,))
    }
    target, out = "", []
    for i, src in sources:
        to = other(_language(src))
        if to == "en" and not older:
            continue  # existing Chinese content: only when the student wants it (quota)
        if known.get(i) == (to, source_hash(src)):
            continue
        if not target:
            target = to
        if to == target:
            out.append((i, src))
        if len(out) >= limit:
            break
    return target, out


def next_batch(conn: sqlite3.Connection, older: bool = False, skip: frozenset[str] = frozenset()) -> Batch | None:
    """What to translate next. Points before questions: they are read first, and their
    titles label the questions. ``skip``: batch keys that failed in this process."""
    for cid in _visible_courses(conn):
        points = [
            (int(r["id"]), _point(r))
            for r in conn.execute(
                "SELECT * FROM knowledge_point WHERE course_id = ? ORDER BY importance DESC, id", (cid,)
            )
        ]
        questions = [
            (int(r["id"]), _question(r))
            for r in conn.execute("SELECT * FROM question WHERE course_id = ? AND retired = 0 ORDER BY id", (cid,))
        ]
        labs = [
            (int(r["id"]), {"text": r["body"]})
            for r in conn.execute("SELECT * FROM lab_brief WHERE course_id = ? ORDER BY id", (cid,))
        ]
        packs = []
        for r in conn.execute(
            "SELECT * FROM weekly_pack WHERE course_id = ? AND status = 'done' ORDER BY week_start DESC LIMIT 4", (cid,)
        ):
            if r["path"] and Path(r["path"]).is_file():
                packs.append((int(r["id"]), {"text": Path(r["path"]).read_text(encoding="utf-8")}))
        for entity, sources, limit in (
            ("knowledge_point", points, POINTS_PER_CALL),
            ("question", questions, QUESTIONS_PER_CALL),
            ("lab_brief", labs, 1),
            ("weekly_pack", packs, 1),
        ):
            if f"{entity}:{cid}" in skip:
                continue
            if entity in ("lab_brief", "weekly_pack"):
                sources = [(i, s) for i, s in sources if len(s["text"]) <= DOC_CHARS]
            target, items = _missing(conn, entity, sources, older, limit)
            if items:
                return Batch(entity, cid, target, items)
    return _next_study_doc(conn, older, skip)


def _next_study_doc(conn: sqlite3.Connection, older: bool, skip: frozenset[str]) -> Batch | None:
    """Study material of assignments (``learn/*.md``), newest first."""
    for a in conn.execute("SELECT id, course_id, dir FROM assignment ORDER BY updated_at DESC, id DESC").fetchall():
        learn = Path(a["dir"]) / "learn"
        for p in sorted(learn.glob("*.md")) if learn.is_dir() else []:
            entity = f"study_doc:{p.name}"
            text = p.read_text("utf-8", errors="replace")
            if f"{entity}:{a['id']}" in skip or not text.strip() or len(text) > DOC_CHARS:
                continue
            target, items = _missing(conn, entity, [(int(a["id"]), {"text": text})], older, 1)
            if items:
                return Batch(entity, int(a["course_id"]), target, items)
    return None


def run(conn: sqlite3.Connection, batch: Batch, chat: Callable[[], ChatBackend]) -> int:
    """Translate one batch. Returns how many translations were kept."""
    from linja.roles import translator

    if "text" in batch.items[0][1]:
        ident, src = batch.items[0]
        got = {ident: {"text": translator.document(chat(), src["text"], batch.target)[0]}}
    else:
        got, _ = translator.content(chat(), batch.entity, batch.items, batch.target)
    kept = 0
    for ident, src in batch.items:
        data = accept(src, got.get(ident, {}), batch.target)
        save(conn, batch.entity, ident, batch.target, src, data)
        kept += data is not None
    record_event(
        conn, "content_translated", "course", batch.course_id, kind=batch.entity, kept=kept, of=len(batch.items)
    )
    return kept
