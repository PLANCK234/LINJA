"""Public-course supplements (REQUIREMENTS §4.10 外部补充, ARCHITECTURE §15).

Main names well-known public courses that match a course (for example Stanford
CS231n for computer vision) and the https pages of their notes; LINJA fetches the
text of those pages for the Coach. The pages are untrusted data, like course
material. Requests carry nothing about the student. A page that cannot be fetched
is skipped and reported; nothing is written from memory instead.
"""

from __future__ import annotations

import hashlib
import ipaddress
import sqlite3
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from linja.core.db import record_event
from linja.sources.html_text import node_text, parse_html

MAX_BYTES = 2_000_000
TIMEOUT_S = 20
MIN_TEXT_CHARS = 200
REFETCH_AFTER = timedelta(days=7)
USER_AGENT = "LINJA-study-assistant"
_BLOCKED_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".corp")

# url -> (content type, body)
Transport = Callable[[str], tuple[str, bytes]]


class FetchError(Exception):
    pass


def check_url(url: str) -> str:
    """Only public https pages: no IP addresses, no local names, no credentials."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        raise FetchError("only https addresses of public sites")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise FetchError("IP addresses are not fetched")
    if "." not in host or host == "localhost" or host.endswith(_BLOCKED_SUFFIXES):
        raise FetchError("local addresses are not fetched")
    if parts.port not in (None, 443):
        raise FetchError("only the standard https port")
    return url.strip()


def urllib_get(url: str) -> tuple[str, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html, text/plain"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # https only: check_url
        check_url(resp.geturl())  # a redirect must not lead somewhere we would not fetch
        body = resp.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise FetchError("page larger than 2 MB")
        return str(resp.headers.get("Content-Type") or ""), body


def page_text(content_type: str, body: bytes) -> tuple[str, str]:
    """(title, text). Only HTML and plain text."""
    ct = content_type.lower()
    charset = "utf-8"
    if "charset=" in ct:
        charset = ct.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
    try:
        raw = body.decode(charset, errors="replace")
    except LookupError:
        raw = body.decode("utf-8", errors="replace")
    if "html" in ct or raw.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        root = parse_html(raw)
        title = next((node_text(n).strip() for n in root.iter() if n.tag == "title"), "")
        return title[:200], node_text(root)
    if ct.startswith("text/plain") or not ct:
        return "", raw
    raise FetchError(f"not a web page ({content_type})")


def fetch(
    conn: sqlite3.Connection,
    course: sqlite3.Row,
    supplements: list[dict[str, str]],
    transport: Transport = urllib_get,
    now: datetime | None = None,
) -> list[int]:
    """Fetch the pages Main proposed; returns the ids of usable external_source rows.
    Pages fetched in the last week are reused."""
    now = now or datetime.now(UTC)
    fresh_after = (now - REFETCH_AFTER).strftime("%Y-%m-%dT%H:%M:%SZ")
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    cid = int(course["id"])
    folder = Path(course["dir"]) / "_course" / "external"
    ids: list[int] = []
    for s in supplements:
        url, name = s.get("url", "").strip(), (s.get("course") or "").strip()[:120] or "?"
        row = conn.execute("SELECT * FROM external_source WHERE course_id = ? AND url = ?", (cid, url)).fetchone()
        if row is not None and row["status"] == "fetched" and row["fetched_at"] >= fresh_after:
            ids.append(int(row["id"]))
            continue
        try:
            title, text = page_text(*transport(check_url(url)))
            text = text.strip()
            if len(text) < MIN_TEXT_CHARS:
                raise FetchError("the page has almost no text")
        except Exception as err:  # noqa: BLE001 - one bad address must not stop the batch
            conn.execute(
                "INSERT INTO external_source (course_id, course_name, url, status, error, fetched_at) "
                "VALUES (?, ?, ?, 'failed', ?, ?) ON CONFLICT (course_id, url) DO UPDATE SET status = 'failed', "
                "error = excluded.error, fetched_at = excluded.fetched_at",
                (cid, name, url[:500], f"{type(err).__name__}: {err}"[:300], stamp),
            )
            record_event(conn, "external_fetch_failed", "course", cid, url=url[:300], error=str(err)[:200])
            continue
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        conn.execute(
            "INSERT INTO external_source (course_id, course_name, url, title, status, text_chars, content_hash, "
            "fetched_at) VALUES (?, ?, ?, ?, 'fetched', ?, ?, ?) ON CONFLICT (course_id, url) DO UPDATE SET "
            "course_name = excluded.course_name, title = excluded.title, status = 'fetched', error = NULL, "
            "text_chars = excluded.text_chars, content_hash = excluded.content_hash, fetched_at = excluded.fetched_at",
            (cid, name, url[:500], title, len(text), digest, stamp),
        )
        sid = int(
            conn.execute("SELECT id FROM external_source WHERE course_id = ? AND url = ?", (cid, url)).fetchone()[0]
        )
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{sid}.txt").write_text(text, encoding="utf-8")
        record_event(conn, "external_fetched", "course", cid, source=sid, chars=len(text))
        ids.append(sid)
    return ids
