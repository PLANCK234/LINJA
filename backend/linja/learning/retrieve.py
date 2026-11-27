"""Find the course text related to a question (REQUIREMENTS §4.10.0 course chat).

Plain term overlap: words of three or more letters, and pairs of CJK characters so
Chinese questions match Chinese notes. No embeddings and no new dependency; the
Coach only needs the right few passages, not a ranking that is perfect.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from linja.library.sync import text_of

PASSAGE_CHARS = 1500
MAX_PASSAGES = 5
MAX_POINTS = 10
_WORD = re.compile(r"[a-z0-9_]{3,}")
_CJK = re.compile(r"[一-鿿]+")
_STOP = {"the", "and", "for", "with", "that", "this", "what", "how", "why", "are", "can", "you", "from", "into"}


def terms(text: str) -> set[str]:
    low = text.lower()
    out = {w for w in _WORD.findall(low) if w not in _STOP}
    for run in _CJK.findall(low):
        out |= {run[i : i + 2] for i in range(len(run) - 1)}
    return out


def _score(wanted: set[str], text: str) -> int:
    return len(wanted & terms(text)) if wanted else 0


def related_points(conn: sqlite3.Connection, course_id: int, question: str) -> list[sqlite3.Row]:
    wanted = terms(question)
    rows = conn.execute(
        "SELECT * FROM knowledge_point WHERE course_id = ? ORDER BY importance DESC, updated_at DESC", (course_id,)
    ).fetchall()
    scored = sorted(rows, key=lambda r: -_score(wanted, f"{r['title']} {r['title']} {r['chapter']} {r['body']}"))
    if wanted and scored and _score(wanted, f"{scored[0]['title']} {scored[0]['body']}") == 0:
        return rows[:MAX_POINTS]  # nothing matches: the most important points as background
    return scored[:MAX_POINTS]


def passages(conn: sqlite3.Connection, course: sqlite3.Row, question: str) -> list[dict[str, Any]]:
    """The best few passages from files with text (slides first on ties)."""
    wanted = terms(question)
    if not wanted:
        return []
    cdir = Path(course["dir"])
    found: list[tuple[int, int, dict[str, Any]]] = []
    for f in conn.execute(
        "SELECT id, title, category FROM course_file WHERE course_id = ? AND text_chars > 0 AND kind != 'announcement'",
        (course["id"],),
    ):
        text = text_of(cdir, int(f["id"]))
        for start in range(0, len(text), PASSAGE_CHARS):
            piece = text[start : start + PASSAGE_CHARS]
            s = _score(wanted, piece) + _score(wanted, f["title"])
            if s:
                part = start // PASSAGE_CHARS + 1
                found.append(
                    (
                        s,
                        int(f["category"] == "slides"),
                        {"id": int(f["id"]), "title": f["title"], "part": part, "text": piece},
                    )
                )
    found.sort(key=lambda x: (-x[0], -x[1]))
    return [p for _, _, p in found[:MAX_PASSAGES]]
