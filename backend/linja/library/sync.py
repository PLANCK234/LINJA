"""Course library (REQUIREMENTS §4.9, ARCHITECTURE §6, §10): download everything a
course offers, sort it into category folders the student can browse, keep every
version, and index it for Main, the Solver and the Coach.

Canvas endpoints follow the official API docs (checked 2026-11-16). Announcements
default to the last 14 days, so explicit dates are always passed.

Never overwrites: new files and new versions get fresh names (``unique_path``). The
only file LINJA moves is one it downloaded itself whose category was still pending
and whose bytes are unchanged since, so a student's edits are never moved away.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePath
from typing import Any

from linja.core.db import record_event, utcnow
from linja.i18n import disk
from linja.library.catalog import CATEGORIES, classify_by_rule, fallback_category, folder_name, subfolder
from linja.sources import html_text
from linja.sources.canvas_api import CanvasClient, CanvasError, ErrorKind
from linja.workspace import paths
from linja.workspace.extract import extract_text

# (pending items) -> {item key: category}. Raises on failure; items stay pending.
Classifier = Callable[[list[dict[str, str]]], dict[str, str]]

TEXT_HEAD_CHARS = 400  # what Main sees of each file when classifying (ARCHITECTURE §6)
INDEX_FILE = "library.json"
BODY_KINDS = ("syllabus", "front_page", "announcement", "page")


@dataclass
class LibraryReport:
    downloaded: int = 0
    new_versions: int = 0
    skipped: int = 0
    pending: int = 0
    changed: list[int] = field(default_factory=list)  # course_file ids with new content
    problems: list[str] = field(default_factory=list)


@dataclass
class Item:
    kind: str
    external_id: str
    title: str
    location: str = ""
    # Body items (pages, announcements, syllabus) carry their text; files carry a
    # Canvas file object to download.
    body: str | None = None
    file_obj: dict[str, Any] | None = None
    size: int | None = None
    content_type: str = ""
    remote_updated_at: str | None = None
    skipped_reason: str | None = None
    # filled while processing
    staged: Path | None = None
    content_hash: str = ""
    text: str = ""


def library_root(course_dir: Path) -> Path:
    return course_dir / disk("library.root")


def _optional(report: LibraryReport, label: str, fn: Callable[[], Any]) -> Any:
    """Endpoints vary by school and permission: record and go on; auth aborts."""
    try:
        return fn()
    except CanvasError as err:
        if err.kind is ErrorKind.AUTH:
            raise
        report.problems.append(f"{label}: {err}")
        return None


def _skip_reason(obj: dict[str, Any], max_bytes: int) -> str | None:
    ctype = str(obj.get("content-type") or "")
    if ctype.startswith(("video/", "audio/")):
        return "media"
    size = obj.get("size")
    if isinstance(size, int) and size > max_bytes:
        return "too_large"
    if obj.get("locked_for_user") or obj.get("locked") or not obj.get("url"):
        return "locked"
    return None


def _file_item(kind: str, obj: dict[str, Any], location: str, max_bytes: int) -> Item:
    return Item(
        kind=kind,
        external_id=str(obj.get("id") or obj.get("url") or obj.get("display_name")),
        title=str(obj.get("display_name") or obj.get("filename") or obj.get("id")),
        location=location,
        file_obj=obj,
        size=obj.get("size") if isinstance(obj.get("size"), int) else None,
        content_type=str(obj.get("content-type") or ""),
        remote_updated_at=obj.get("updated_at") or obj.get("modified_at"),
        skipped_reason=_skip_reason(obj, max_bytes),
    )


def _where(place: str, label: str) -> str:
    """Location of a linked file: the page or assignment, plus the link text, which
    often names the file better than its file name ("reading list")."""
    return " · ".join(x for x in (place, label.strip()) if x)


class _Collector:
    """Gathers every library item of one course, deduplicated by Canvas file id."""

    def __init__(self, client: CanvasClient, ext: str, report: LibraryReport, max_bytes: int) -> None:
        self.client, self.ext, self.report, self.max_bytes = client, ext, report, max_bytes
        self.items: dict[tuple[str, str], Item] = {}
        self.file_ids: set[str] = set()
        self.linked: dict[str, tuple[str, str]] = {}  # file id -> (api ref, where it was linked)
        self.assignment_ids: set[str] = set()  # files linked from assignment descriptions

    def add(self, item: Item) -> None:
        self.items.setdefault((item.kind, item.external_id), item)

    def body(
        self, kind: str, ext_id: str, title: str, html: str, location: str = "", updated: str | None = None
    ) -> None:
        content = html_text.read_html(html or "", self.client.origin)
        for lk in content.attachments:  # files linked from pages and announcements
            if lk.file_id:
                ref = lk.api_endpoint if lk.api_endpoint and self.client.is_own_origin(lk.api_endpoint) else lk.file_id
                self.linked.setdefault(lk.file_id, (ref, _where(title, lk.label)))
        if content.text.strip():
            self.add(Item(kind, ext_id, title, location, body=content.text, remote_updated_at=updated))

    def collect(self, course_raw: dict[str, Any], assignments: list[dict[str, Any]], now: datetime) -> None:
        c, ext, rep = self.client, self.ext, self.report
        info = _optional(rep, "syllabus", lambda: c.course_with_syllabus(ext)) or {}
        self.body("syllabus", "syllabus", disk("library.syllabus_title"), info.get("syllabus_body") or "")
        front = _optional(rep, "front_page", lambda: c.front_page(ext)) or {}
        self.body("front_page", "front_page", disk("library.front_page_title"), front.get("body") or "")

        start = course_raw.get("start_at") or (now - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
        end = (now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for a in _optional(rep, "announcements", lambda: c.announcements(ext, start, end)) or []:
            day = str(a.get("posted_at") or "")[:10]
            title = f"{day} {a.get('title') or ''}".strip()
            self.body("announcement", str(a.get("id")), title, a.get("message") or "", updated=a.get("posted_at"))
            for att in a.get("attachments") or []:
                self.add(_file_item("file", att, disk("library.from_announcement", title=title), self.max_bytes))

        folders = {
            f.get("id"): str(f.get("full_name") or "") for f in _optional(rep, "folders", lambda: c.folders(ext)) or []
        }
        for f in _optional(rep, "files", lambda: c.files(ext)) or []:
            location = folders.get(f.get("folder_id"), "").removeprefix("course files").strip("/")
            self.file_ids.add(str(f.get("id")))
            self.add(_file_item("file", f, location, self.max_bytes))

        page_module: dict[str, str] = {}
        for m in _optional(rep, "modules", lambda: c.modules(ext)) or []:
            for it in m.get("items") or []:
                if it.get("type") == "File" and it.get("content_id"):
                    fid = str(it["content_id"])
                    if fid in self.file_ids:
                        self.items[("file", fid)].location = self.items[("file", fid)].location or str(m.get("name"))
                    else:
                        self.linked.setdefault(fid, (fid, str(m.get("name") or "")))
                elif it.get("type") == "Page" and it.get("page_url"):
                    page_module[str(it["page_url"])] = str(m.get("name") or "")

        seen_pages: set[str] = set()
        for p in _optional(rep, "pages", lambda: c.pages(ext)) or []:
            url = str(p.get("url") or p.get("page_id"))
            seen_pages.add(url)
            body = p.get("body")
            if body is None:  # block-editor pages come without a body in lists
                full = _optional(rep, f"page {url}", lambda url=url: c.page(ext, url)) or {}
                body = full.get("body") or ""
            self.body("page", url, str(p.get("title") or url), body, page_module.get(url, ""), p.get("updated_at"))
        for url, module in page_module.items():
            if url not in seen_pages:
                full = _optional(rep, f"page {url}", lambda url=url: c.page(ext, url)) or {}
                if full:
                    self.body(
                        "page",
                        url,
                        str(full.get("title") or url),
                        full.get("body") or "",
                        module,
                        full.get("updated_at"),
                    )

        for a in assignments:  # including ones LINJA no longer handles (REQUIREMENTS §4.6.1)
            content = html_text.read_html(a.get("description") or "", c.origin)
            for lk in content.attachments:
                if not lk.file_id:
                    continue
                self.assignment_ids.add(lk.file_id)
                if lk.file_id in self.file_ids:
                    item = self.items[("file", lk.file_id)]
                    item.location = item.location or str(a.get("name") or "")
                else:
                    ref = lk.api_endpoint if lk.api_endpoint and c.is_own_origin(lk.api_endpoint) else lk.file_id
                    self.linked[lk.file_id] = (ref, _where(str(a.get("name") or ""), lk.label))

        for fid, (ref, where) in self.linked.items():
            if fid in self.file_ids:
                continue
            obj = _optional(rep, f"file {fid}", lambda ref=ref: c.get_file(ref))
            if obj is None:
                continue
            kind = "assignment_file" if fid in self.assignment_ids else "file"
            self.add(_file_item(kind, obj, where, self.max_bytes))


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _row(conn: sqlite3.Connection, course_id: int, item: Item) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM course_file WHERE course_id = ? AND kind = ? AND external_id = ?",
        (course_id, item.kind, item.external_id),
    ).fetchone()


def _needs_fetch(row: sqlite3.Row | None, item: Item) -> bool:
    if row is None:
        return True
    if row["skipped_reason"] and not item.skipped_reason:
        return True  # was skipped (e.g. locked), now available
    if item.body is not None:
        return _hash_bytes(item.body.encode()) != row["content_hash"]
    return bool(item.remote_updated_at and item.remote_updated_at != row["remote_updated_at"])


def _stage(client: CanvasClient, item: Item, staging: Path, report: LibraryReport) -> bool:
    """Download (or render) one item into the staging folder. False on failure."""
    if item.body is not None:
        text = f"# {item.title}\n\n{item.body}\n"
        path = paths.unique_path(staging / f"{paths.safe_filename(item.title)}.md")
        path.write_text(text, encoding="utf-8")
        item.staged, item.text = path, item.body
        item.content_hash = _hash_bytes(item.body.encode())
        return True
    assert item.file_obj is not None
    try:
        path = client.download(item.file_obj, staging)
    except CanvasError as err:
        if err.kind is ErrorKind.AUTH:
            raise
        report.problems.append(f"file {item.external_id}: {err}")
        item.skipped_reason = "download_failed"
        return False
    item.staged = path
    item.content_hash = _hash_bytes(path.read_bytes())
    item.text = extract_text(path).text
    return True


def _place(lib: Path, category: str, staged: Path, sub: PurePath | None = None) -> Path:
    dest_dir = lib / folder_name(category) / (sub or PurePath())
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = paths.unique_path(dest_dir / staged.name)
    shutil.move(str(staged), dest)
    return dest


ON_DEMAND = "on_demand"  # listed with a link; downloaded when the student (or an agent) asks
DOWNLOADABLE = (ON_DEMAND, "media", "too_large", "download_failed")


def _pre_classify(
    items: dict[tuple[str, str], Item],
    rows: dict[tuple[str, str], sqlite3.Row | None],
    classify: Classifier | None,
    report: LibraryReport,
) -> dict[tuple[str, str], tuple[str, str]]:
    """One Main call for every file that has no settled category yet."""
    todo = [
        (key, item)
        for key, item in items.items()
        if item.body is None
        and classify_by_rule(item.kind, item.title, item.location) is None
        and (rows[key] is None or rows[key]["classified_by"] == "pending")
    ]
    if not todo or classify is None:
        return {}
    asks = [
        {"key": f"pre:{n}", "name": item.title, "location": item.location,
         "text": f"(type: {item.content_type or '?'}, size: {item.size or '?'} bytes; not downloaded)"}
        for n, (_, item) in enumerate(todo)
    ]  # fmt: skip
    try:
        answers = classify(asks)
    except Exception as err:  # noqa: BLE001 - best effort; the fallback places files until next sync
        report.problems.append(f"classify: {type(err).__name__}: {err}"[:300])
        return {}
    out = {}
    for n, (key, _) in enumerate(todo):
        cat = answers.get(f"pre:{n}")
        if cat in CATEGORIES:
            out[key] = (cat, "main")
    return out


def _known_category(row: sqlite3.Row | None, item: Item) -> tuple[str, str]:
    if row is not None and row["classified_by"] != "pending":
        return row["category"], row["classified_by"]
    rule = classify_by_rule(item.kind, item.title, item.location)
    return (rule, "rule") if rule else (fallback_category(item.title), "pending")


def _download_now(row: sqlite3.Row | None, item: Item, category: str, auto: bool = True) -> bool:
    """During sync: slides, and files the student already downloaded (kept current).
    ``auto`` False (history courses, owner 2026-11-22): only the latter; the rest waits
    for the student."""
    if row is not None and row["path"]:
        return True
    return auto and category == "slides" and not item.skipped_reason


def _already_here(lib: Path, item: Item, category: str) -> Path | None:
    """A file already where LINJA would put it (an earlier LINJA, or the student): opened
    as it is instead of listed as not downloaded."""
    if item.kind not in ("file", "assignment_file"):
        return None
    candidate = (
        lib / folder_name(category) / subfolder(category, item.kind, item.location) / paths.safe_filename(item.title)
    )
    return candidate if candidate.is_file() else None


def download_one(conn: sqlite3.Connection, client: CanvasClient, file_id: int, write: bool = True) -> Path:
    """Download one listed file straight into its place in the library (no zip, no
    browser downloads folder) and index it. Returns the local path."""
    r = conn.execute(
        "SELECT f.*, c.dir AS course_dir FROM course_file f JOIN course c ON c.id = f.course_id WHERE f.id = ?",
        (file_id,),
    ).fetchone()
    if r is None:
        raise LookupError(f"library file {file_id}")
    if r["path"] and Path(r["path"]).is_file():
        return Path(r["path"])
    if r["kind"] not in ("file", "assignment_file"):
        raise LookupError(f"library item {file_id} is not a file")
    ext = str(r["external_id"])
    obj = (
        client.get_file(ext) if ext.isdigit() or client.is_own_origin(ext) else {"url": ext, "display_name": r["title"]}
    )
    obj = {**obj, "display_name": r["title"]}  # the name the student saw in the list
    cdir = Path(r["course_dir"])
    staging = cdir / "_course" / f"incoming-{file_id}"
    staging.mkdir(parents=True, exist_ok=True)
    try:
        got = client.download(obj, staging)
        dest = _place(library_root(cdir), r["category"], got, subfolder(r["category"], r["kind"], r["location"]))
    finally:
        paths.safe_rmtree_within(staging, cdir)
    text = extract_text(dest).text
    conn.execute(
        "UPDATE course_file SET path = ?, size = ?, content_hash = ?, skipped_reason = NULL, text_chars = ?, "
        "updated_at = ? WHERE id = ?",
        (str(dest), dest.stat().st_size, _hash_bytes(dest.read_bytes()), _write_text_cache(cdir, file_id, text),
         utcnow(), file_id),
    )  # fmt: skip
    if write:
        write_index(conn, cdir, int(r["course_id"]))
        record_event(conn, "library_changed", "course", r["course_id"], files=1)
    return dest


def migrate_categories(conn: sqlite3.Connection, course_id: int, lib: Path) -> int:
    """Move files of the pre-2026-11-17 categories into the four current ones. A file
    is moved only if its bytes are unchanged since LINJA wrote it; otherwise it stays
    where the student may be using it, and only its category changes."""
    from linja.library.catalog import LEGACY, legacy_target

    moved = 0
    rows = conn.execute(
        f"SELECT * FROM course_file WHERE course_id = ? AND category IN ({','.join('?' for _ in LEGACY)})",
        (course_id, *sorted(LEGACY)),
    ).fetchall()
    old_dirs: set[Path] = set()
    for r in rows:
        cat = legacy_target(r["category"], r["kind"], r["title"], r["location"])
        path = r["path"]
        src = Path(path) if path else None
        if src is not None and src.is_file() and _hash_bytes(src.read_bytes()) == r["content_hash"]:
            old_dirs.add(src.parent)
            path = str(_place(lib, cat, src, subfolder(cat, r["kind"], r["location"])))
            moved += 1
        # Placed provisionally; Main re-judges it in this same sync (classified_by = pending).
        conn.execute("UPDATE course_file SET category = ?, path = ?, classified_by = 'pending', updated_at = ? "
                     "WHERE id = ?", (cat, path, utcnow(), r["id"]))  # fmt: skip
    _drop_empty(old_dirs)
    return moved


def reclassify_by_name(conn: sqlite3.Connection, course_id: int, lib: Path) -> int:
    """Apply the name rules to files already in the library (REQUIREMENTS §4.9 名字说了算).
    Earlier rule or Main results that a file's name contradicts are corrected; a file is
    moved only if its bytes are unchanged since LINJA wrote it. Returns how many changed."""
    from linja.library.catalog import classify_by_name

    changed = 0
    old_dirs: set[Path] = set()
    rows = conn.execute("SELECT * FROM course_file WHERE course_id = ? AND user_category = 0", (course_id,))
    for r in rows.fetchall():  # the student's own choice is never overruled (REQUIREMENTS §4.10.0)
        cat = classify_by_name(r["kind"], r["title"], r["location"] or "")
        if cat is None or cat == r["category"]:
            continue
        path = r["path"]
        src = Path(path) if path else None
        if src is not None and src.is_file() and _hash_bytes(src.read_bytes()) == r["content_hash"]:
            old_dirs.add(src.parent)
            path = str(_place(lib, cat, src, subfolder(cat, r["kind"], r["location"])))
        conn.execute(
            "UPDATE course_file SET category = ?, path = ?, classified_by = 'rule', updated_at = ? WHERE id = ?",
            (cat, path, utcnow(), r["id"]),
        )
        changed += 1
    _drop_empty(old_dirs)
    return changed


def set_category(conn: sqlite3.Connection, file_id: int, category: str, lib: Path) -> dict[str, Any]:
    """The student puts a file in another category (REQUIREMENTS §4.10.0: 资料分类由用户决定).
    The file moves to that category's folder if LINJA's copy is unchanged; the choice is kept
    through later syncs and rule updates."""
    from linja.library.catalog import CATEGORIES

    if category not in CATEGORIES:
        raise ValueError(f"unknown category {category!r}")
    r = conn.execute("SELECT * FROM course_file WHERE id = ?", (file_id,)).fetchone()
    if r is None:
        raise LookupError(f"file {file_id}")
    path = r["path"]
    src = Path(path) if path else None
    unchanged = src is not None and src.is_file() and _hash_bytes(src.read_bytes()) == r["content_hash"]
    # A course of one's own lists the student's files where they are: never moved (AGENTS rule 10).
    theirs = str(r["external_id"]).startswith("self:")
    if category != r["category"] and src is not None and unchanged and not theirs:
        path = str(_place(lib, category, src, subfolder(category, r["kind"], r["location"])))
        try:
            src.parent.rmdir()  # only if empty
        except OSError:
            pass
    conn.execute(
        "UPDATE course_file SET category = ?, path = ?, user_category = 1, updated_at = ? WHERE id = ?",
        (category, path, utcnow(), file_id),
    )
    return {"id": file_id, "category": category, "path": path}


def settle_places(conn: sqlite3.Connection, course_id: int, lib: Path) -> int:
    """Files whose category was right all along but which still lie where an earlier LINJA
    put them (announcements outside the syllabus folder, labs without their Canvas folder):
    a category's button must show all of its files. Moved only if unchanged."""
    moved = 0
    old_dirs: set[Path] = set()
    rows = conn.execute("SELECT * FROM course_file WHERE course_id = ? AND path IS NOT NULL", (course_id,))
    for r in rows.fetchall():
        src = Path(r["path"])
        sub = subfolder(r["category"], r["kind"], r["location"] or "")
        if src.parent == lib / folder_name(r["category"]) / sub or not src.is_file():
            continue
        if _hash_bytes(src.read_bytes()) != r["content_hash"]:
            continue
        old_dirs.add(src.parent)
        dest = _place(lib, r["category"], src, sub)
        conn.execute("UPDATE course_file SET path = ?, updated_at = ? WHERE id = ?", (str(dest), utcnow(), r["id"]))
        moved += 1
    _drop_empty(old_dirs)
    return moved


def _drop_empty(dirs: set[Path]) -> None:
    for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()  # only if empty: never removes anything a student put there
        except OSError:
            pass


def tidy_library(conn: sqlite3.Connection, course: sqlite3.Row) -> int:
    """Old categories into the current three, the name rules, then each file into its
    category's folder; no Canvas needed."""
    if course["source"] == "self":
        return 0  # the student's own folder: LINJA never rearranges it (REQUIREMENTS §4.15)
    cdir = Path(course["dir"])
    lib = library_root(cdir)
    cid = int(course["id"])
    n = migrate_categories(conn, cid, lib) + reclassify_by_name(conn, cid, lib) + settle_places(conn, cid, lib)
    if n:
        write_index(conn, cdir, int(course["id"]))
        record_event(conn, "library_changed", "course", course["id"], files=n)
    return n


def _write_text_cache(cdir: Path, file_id: int, text: str) -> int:
    tdir = cdir / "_course" / "text"
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / f"{file_id}.txt").write_text(text, encoding="utf-8")
    return len(text)


def text_of(course_dir: Path, file_id: int) -> str:
    p = course_dir / "_course" / "text" / f"{file_id}.txt"
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def sync_library(
    conn: sqlite3.Connection,
    client: CanvasClient,
    course: sqlite3.Row,
    course_raw: dict[str, Any],
    assignments: list[dict[str, Any]],
    max_file_mb: int = 200,
    classify: Classifier | None = None,
    now: datetime | None = None,
    auto_download: bool = True,
    on_file: Callable[[str, int], None] = lambda title, size: None,
) -> LibraryReport:
    report = LibraryReport()
    now = now or datetime.now(UTC)
    cdir = Path(course["dir"])
    lib = library_root(cdir)
    staging = cdir / "_course" / "incoming"
    paths.safe_rmtree_within(staging, cdir)
    staging.mkdir(parents=True)

    migrate_categories(conn, int(course["id"]), lib)
    reclassify_by_name(conn, int(course["id"]), lib)  # REQUIREMENTS §4.9 名字说了算
    col = _Collector(client, str(course["external_id"]), report, max_file_mb * 1024 * 1024)
    col.collect(course_raw, assignments, now)

    cid = int(course["id"])
    # Main judges new files before LINJA decides what to download (owner, 2026-11-19):
    # only what Main calls slides comes down now. Names and places are what it sees.
    rows = {key: _row(conn, cid, item) for key, item in col.items.items()}
    judged = _pre_classify(col.items, rows, classify, report)

    fresh: list[tuple[Item, sqlite3.Row | None]] = []
    for key, item in col.items.items():
        row = rows[key]
        known = judged.get(key) or _known_category(row, item)
        if item.skipped_reason == "locked" or (
            item.body is None and not _download_now(row, item, known[0], auto_download)
        ):
            # REQUIREMENTS §4.9 (2026-11-17): only slides are downloaded during sync; every
            # other file is listed with its Canvas link and downloaded when asked for.
            if row is None or row["path"] is None:
                local = _already_here(lib, item, known[0])
                if local is not None:
                    fid = _upsert(conn, cid, item, row, local, *known, 0)
                    conn.execute(
                        "UPDATE course_file SET content_hash = ?, skipped_reason = NULL WHERE id = ?",
                        (_hash_bytes(local.read_bytes()), fid),
                    )
                    continue
                item.skipped_reason = item.skipped_reason or ON_DEMAND
                _upsert(conn, cid, item, row, None, *known, 0)
                report.skipped += 1
            continue
        if not _needs_fetch(row, item):
            continue
        if _stage(client, item, staging, report):
            if item.staged is not None:
                on_file(item.title, item.staged.stat().st_size)
            if row is not None and row["content_hash"] == item.content_hash:
                # Same bytes, new timestamp: nothing to keep twice.
                conn.execute(
                    "UPDATE course_file SET remote_updated_at = ?, updated_at = ? WHERE id = ?",
                    (item.remote_updated_at, utcnow(), row["id"]),
                )
                if item.staged is not None:
                    item.staged.unlink(missing_ok=True)
                continue
            fresh.append((item, row))
        elif row is None:
            _upsert(conn, int(course["id"]), item, None, None, "other", "rule", 0)
            report.skipped += 1

    # Classify: rules first, then one Main call for the rest (plus earlier leftovers).
    decided: dict[int, tuple[str, str]] = {}
    pending: list[dict[str, str]] = []
    for i, (item, row) in enumerate(fresh):
        if row is not None and row["classified_by"] != "pending":
            decided[i] = (row["category"], row["classified_by"])  # keep the category of earlier versions
            continue
        early = judged.get((item.kind, item.external_id))
        if early is not None and early[1] == "main":
            decided[i] = early
            continue
        cat = classify_by_rule(item.kind, item.title, item.location)
        if cat:
            decided[i] = (cat, "rule")
        else:
            pending.append(
                {"key": f"new:{i}", "name": item.title, "location": item.location, "text": item.text[:TEXT_HEAD_CHARS]}
            )
    leftovers = conn.execute(
        "SELECT * FROM course_file WHERE course_id = ? AND classified_by = 'pending' AND "
        "(path IS NOT NULL OR skipped_reason = ?)",
        (course["id"], ON_DEMAND),
    ).fetchall()
    for r in leftovers:
        pending.append(
            {
                "key": f"old:{r['id']}",
                "name": r["title"],
                "location": r["location"],
                "text": text_of(cdir, r["id"])[:TEXT_HEAD_CHARS],
            }
        )
    answers: dict[str, str] = {}
    if pending and classify is not None:
        try:
            answers = {k: v for k, v in classify(pending).items() if v in CATEGORIES}
        except Exception as err:  # noqa: BLE001 - classification is best effort; retried next sync
            report.problems.append(f"classify: {type(err).__name__}: {err}"[:300])
    for i in range(len(fresh)):
        if i not in decided:
            cat = answers.get(f"new:{i}")
            decided[i] = (cat, "main") if cat else (fallback_category(item.title), "pending")

    for i, (item, row) in enumerate(fresh):
        category, how = decided[i]
        assert item.staged is not None
        dest = _place(lib, category, item.staged, subfolder(category, item.kind, item.location))
        fid = _upsert(conn, int(course["id"]), item, row, dest, category, how, 0)
        chars = _write_text_cache(cdir, fid, item.text)
        conn.execute("UPDATE course_file SET text_chars = ? WHERE id = ?", (chars, fid))
        report.changed.append(fid)
        if row is None:
            report.downloaded += 1
        else:
            report.new_versions += 1
        if how == "pending":
            report.pending += 1

    for r in leftovers:  # move earlier "other" files once Main has decided
        cat = answers.get(f"old:{r['id']}")
        if not cat:
            report.pending += 1
            continue
        if r["path"] is None:  # listed only: record the category; slides get downloaded now
            conn.execute(
                "UPDATE course_file SET category = ?, classified_by = 'main', updated_at = ? WHERE id = ?",
                (cat, utcnow(), r["id"]),
            )
            if cat == "slides":
                try:
                    download_one(conn, client, int(r["id"]), write=False)
                    report.downloaded += 1
                    report.changed.append(int(r["id"]))
                except CanvasError as err:
                    if err.kind is ErrorKind.AUTH:
                        raise
                    report.problems.append(f"file {r['external_id']}: {err}")
            continue
        src = Path(r["path"])
        if cat != r["category"] and src.is_file() and _hash_bytes(src.read_bytes()) == r["content_hash"]:
            src = _place(lib, cat, src, subfolder(cat, r["kind"], r["location"]))
        conn.execute(
            "UPDATE course_file SET category = ?, classified_by = 'main', path = ?, updated_at = ? WHERE id = ?",
            (cat, str(src), utcnow(), r["id"]),
        )

    paths.safe_rmtree_within(staging, cdir)
    write_index(conn, cdir, int(course["id"]))
    if report.changed:
        record_event(conn, "library_changed", "course", course["id"], files=len(report.changed))
    return report


def _upsert(
    conn: sqlite3.Connection,
    course_id: int,
    item: Item,
    row: sqlite3.Row | None,
    dest: Path | None,
    category: str,
    classified_by: str,
    text_chars: int,
) -> int:
    now = utcnow()
    values = (
        item.title,
        category,
        classified_by,
        item.location,
        str(dest) if dest else None,
        item.size if item.size is not None else (dest.stat().st_size if dest else None),
        item.content_type,
        item.remote_updated_at,
        item.content_hash or None,
        item.skipped_reason,
        text_chars,
    )
    if row is None:
        cur = conn.execute(
            "INSERT INTO course_file (course_id, kind, external_id, title, category, classified_by, location, path, "
            "size, content_type, remote_updated_at, content_hash, skipped_reason, text_chars, version, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (course_id, item.kind, item.external_id, *values, now, now),
        )
        return int(cur.lastrowid or 0)
    conn.execute(
        "UPDATE course_file SET title = ?, category = ?, classified_by = ?, location = ?, path = ?, size = ?, "
        "content_type = ?, remote_updated_at = ?, content_hash = ?, skipped_reason = ?, text_chars = ?, "
        "version = version + ?, updated_at = ? WHERE id = ?",
        (*values, 1 if row["path"] else 0, now, row["id"]),
    )
    return int(row["id"])


def write_index(conn: sqlite3.Connection, cdir: Path, course_id: int) -> None:
    """``_course/library.json`` for the orchestrator (no database needed there) and
    a readable ``清单.md`` in the library folder, both regenerated every sync."""
    rows = conn.execute(
        "SELECT * FROM course_file WHERE course_id = ? ORDER BY category, title", (course_id,)
    ).fetchall()
    entries = [
        {
            "id": r["id"],
            "kind": r["kind"],
            "title": r["title"],
            "category": r["category"],
            "location": r["location"],
            "path": r["path"],
            "skipped": r["skipped_reason"],
            "text_chars": r["text_chars"],
        }
        for r in rows
    ]
    (cdir / "_course").mkdir(parents=True, exist_ok=True)
    (cdir / "_course" / INDEX_FILE).write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"# {disk('library.manifest.title')}", ""]
    for cat in CATEGORIES:
        group = [e for e in entries if e["category"] == cat]
        if not group:
            continue
        lines += [f"## {folder_name(cat)}", ""]
        for e in group:
            if e["skipped"]:
                lines.append(f"- {e['title']} ({disk('library.skipped.' + str(e['skipped']))})")
            else:
                lines.append(f"- {e['title']}")
        lines.append("")
    lib = library_root(cdir)
    lib.mkdir(parents=True, exist_ok=True)
    (lib / disk("library.manifest.file")).write_text("\n".join(lines), encoding="utf-8")


def read_index(course_dir: Path) -> list[dict[str, Any]]:
    p = course_dir / "_course" / INDEX_FILE
    data: list[dict[str, Any]] = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
    return data
