"""Collecting material from the web (REQUIREMENTS §4.1 Searcher, §4.15 让 Agent 去收集).

The Searcher (searcher/find.md) is the only role whose calls may search the web, and it is given
nothing but the student's request: no course material, no assignment. It answers with addresses;
LINJA checks each one (public https, no IP addresses or local names, see external.check_url),
fetches it, and saves it into the course's ``收集/`` folder: web pages as Markdown text, PDF and
PPTX files as they are. What needs a login, is not a learning file, or is too large is recorded
with the reason and not saved. The next scan of the folder picks the files up.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from linja import params, prompts
from linja.backends import ChatBackend
from linja.core.db import record_event, utcnow
from linja.learning.external import FetchError, check_url, page_text
from linja.selfcourse import folders
from linja.workspace import paths

TIMEOUT_S = 40
USER_AGENT = "Mozilla/5.0 (compatible; LINJA-study-assistant)"
_LOGIN = re.compile(r"type=[\"']?password|sign[ -]?in to continue|please log ?in", re.IGNORECASE)
FILE_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}

# url -> (final url, status, content type, body)
Transport = Callable[[str, int], tuple[str, int, str, bytes]]

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["links", "missing", "note"],
    "properties": {
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["url", "title", "kind", "lecture", "why"],
                "properties": {
                    "url": {"type": "string"},
                    "title": {"type": "string"},
                    "kind": {"type": "string", "enum": ["page", "pdf", "slides", "other"]},
                    "lecture": {"type": "integer"},
                    "why": {"type": "string"},
                },
            },
        },
        "missing": {"type": "array", "items": {"type": "string"}},
        "note": {"type": "string"},
    },
}


def get(url: str, max_bytes: int) -> tuple[str, int, str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # https only: check_url
            final = resp.geturl()
            check_url(final)  # a redirect must not lead somewhere we would not fetch
            body = resp.read(max_bytes + 1)
            return final, int(resp.status), str(resp.headers.get("Content-Type") or ""), body
    except urllib.error.HTTPError as err:
        return url, int(err.code), "", b""


def find(
    searcher: ChatBackend, course: sqlite3.Row, topic: str, details: str, language: str, can_search: bool, limit: int
) -> dict[str, Any]:
    task = prompts.searcher(
        "find",
        course=str(course["name"]),
        topic=topic.strip()[:500] or str(course["name"]),
        details=details.strip()[:800] or "(none)",
        language=language,
        can_search="yes" if can_search else "no: give only addresses you are certain of",
        max_files=str(limit),
    )
    result = searcher.complete(task, SCHEMA)
    data = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
    return {
        "links": [x for x in data.get("links") or [] if isinstance(x, dict)][:limit],
        "missing": [str(x)[:300] for x in data.get("missing") or []][:10],
        "note": str(data.get("note") or "")[:400],
    }


def _name(link: dict[str, Any], suffix: str) -> str:
    title = str(link.get("title") or "").strip() or unquote(Path(urlsplit(str(link["url"])).path).stem) or "page"
    lecture = int(link.get("lecture") or 0)
    head = f"L{lecture:02d} " if lecture > 0 else ""
    return paths.safe_filename(f"{head}{title}"[:100] + suffix)


def save(
    conn: sqlite3.Connection, course_id: int, links: list[dict[str, Any]], transport: Transport | None = None
) -> dict[str, int]:
    """Fetch each address and save what is learning material into 收集/."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    target = folders(course)["collected"]
    target.mkdir(parents=True, exist_ok=True)
    max_bytes = int(params.get(conn, "collect.max_mb")) * 1024 * 1024
    transport = transport or get
    hashes = {
        r[0] for r in conn.execute("SELECT content_hash FROM collected WHERE course_id = ?", (course_id,)) if r[0]
    }
    saved = failed = 0
    for link in links:
        url = str(link.get("url") or "").strip()[:500]
        if not url:
            continue
        conn.execute(
            "INSERT INTO collected (course_id, url, title, kind, lecture, created_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (course_id, url) DO NOTHING",
            (
                course_id,
                url,
                str(link.get("title") or "")[:200],
                str(link.get("kind") or "page"),
                int(link.get("lecture") or 0),
                utcnow(),
            ),
        )
        row = conn.execute("SELECT * FROM collected WHERE course_id = ? AND url = ?", (course_id, url)).fetchone()
        if row["status"] == "saved" and row["path"] and Path(row["path"]).is_file():
            continue
        try:
            final, status, ctype, body = transport(check_url(url), max_bytes)
            if status in (401, 403):
                raise FetchError("needs a login")
            if status >= 400:
                raise FetchError(f"HTTP {status}")
            if len(body) > max_bytes:
                raise FetchError(f"larger than {max_bytes // (1024 * 1024)} MB")
            kind = ctype.split(";")[0].strip().lower()
            suffix = FILE_TYPES.get(kind, "")
            if not suffix and body[:5] == b"%PDF-":
                suffix = ".pdf"
            elif not suffix and final.lower().endswith(".pptx") and body[:2] == b"PK":
                suffix = ".pptx"
            if suffix:
                data = body
            else:
                title, text = page_text(ctype, body)
                if _LOGIN.search(body[:200_000].decode("utf-8", errors="replace")) and len(text) < 3000:
                    raise FetchError("needs a login")
                if len(text.strip()) < 200:
                    raise FetchError("the page has almost no text")
                link = {**link, "title": link.get("title") or title}
                data = f"# {link['title'] or title}\n\n<{final}>\n\n{text.strip()}\n".encode()
                suffix = ".md"
            digest = hashlib.sha256(data).hexdigest()
            if digest in hashes:
                raise FetchError("the same as a file already collected")
            dest = paths.unique_path(target / _name(link, suffix))
            dest.write_bytes(data)
            hashes.add(digest)
            conn.execute(
                "UPDATE collected SET status = 'saved', reason = '', path = ?, content_hash = ?, title = ? WHERE id "
                "= ?",
                (str(dest), digest, str(link.get("title") or "")[:200], row["id"]),
            )
            saved += 1
        except Exception as err:  # noqa: BLE001 - one bad address must not stop the rest; recorded with the reason
            conn.execute("UPDATE collected SET status = 'failed', reason = ? WHERE id = ?", (f"{err}"[:300], row["id"]))
            failed += 1
    record_event(conn, "material_collected", "course", course_id, saved=saved, failed=failed)
    return {"saved": saved, "failed": failed}
