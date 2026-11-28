"""Scanned books and photographed notes become text (REQUIREMENTS §4.15 资料的读取): Main looks at
the pictures of the pages (workspace/scans.py) and writes down what is on them.

In the background, a few pages per call, with the student's usage limits asked before each call.
What was read is kept per page, so a stop (a limit, the computer going to sleep) resumes where it
was; a changed file is read again. Every outcome is said: progress, done, or why it stopped and
what to do."""

from __future__ import annotations

import copy
import json
import logging
import re
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from linja import prompts
from linja.backends import BackendError
from linja.core.db import record_event
from linja.library.sync import _write_text_cache
from linja.selfcourse import lessons, structure
from linja.settings import config as cfgmod
from linja.workspace import scans

log = logging.getLogger(__name__)

BATCH = 6  # pages per call: the fixed cost of a call shared by more pages (2026-11-28: ~20% less per page)
RECUT_EVERY = 30  # pages; the lessons are cut again so a long book can be studied while it is read
# Stops that another pass would only repeat; "limit" and "no_ai" are tried again on the next look.
# "part_failed": read to the end with some pages that gave no picture (they are tried again when
# this computer has a better way to draw pages, scans.method()).
FINAL = frozenset({"password", "damaged", "no_picture", "cannot_see", "unread", "part_failed"})
_PAGE = re.compile(r"^=== page (\d+) ===\s*$", re.MULTILINE)


def _state_path(cdir: Path, file_id: int) -> Path:
    return cdir / "_course" / "pages" / f"{file_id}.read.json"


def state(cdir: Path, file_id: int) -> dict[str, Any]:
    try:
        data = json.loads(_state_path(cdir, file_id).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(cdir: Path, file_id: int, data: dict[str, Any]) -> None:
    p = _state_path(cdir, file_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def note(cdir: Path, file_id: int, digest: str, problem: str) -> None:
    """What the scan of the folder found: a file that cannot be opened at all keeps its reason; a
    new version of a file starts its reading again."""
    st = state(cdir, file_id)
    if problem:
        _save_state(cdir, file_id, {"hash": digest, "read": [], "total": 0, "stopped": problem})
    elif st.get("hash") != digest and st:
        _state_path(cdir, file_id).unlink(missing_ok=True)


def force(cdir: Path, file_id: int, digest: str, total: int) -> None:
    """Read the pages without text of a file that was not taken for a scan (the student asked)."""
    _save_state(cdir, file_id, {"hash": digest, "read": [], "total": total, "failed": {}})


def reset(cdir: Path, file_id: int) -> None:
    """The student asked to read it again: what was read stays in the text until it is replaced."""
    st = state(cdir, file_id)
    if st:
        st.update(read=[], finished=False, stopped="", error="", failed={}, again=True)
        _save_state(cdir, file_id, st)


def wake(cdir: Path, file_id: int) -> None:
    """Pages left for when they are needed are needed now (a minor lesson opened): read on."""
    st = state(cdir, file_id)
    if st.get("finished") and st.get("later"):
        st.update(finished=False, stopped="")
        _save_state(cdir, file_id, st)


def _failed(st: dict[str, Any]) -> set[int]:
    return {int(k) for k in (st.get("failed") or {})}


def will_retry(st: dict[str, Any]) -> bool:
    """Pages that gave no picture, tried with a weaker way than this computer now has."""
    return bool(st.get("failed")) and st.get("tried_with") != scans.method()


def _save_pages(cdir: Path, file_id: int, pages: list[str]) -> None:
    p = cdir / "_course" / "pages" / f"{file_id}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")


def candidates(conn: sqlite3.Connection, course_id: int) -> list[sqlite3.Row]:
    """The course's files that are pictures of pages and not read to the end: a course of one's own,
    or the downloaded study material (slides, notes, books) of a Canvas course the student chose to
    organise (REQUIREMENTS §4.10.3: nothing is read for a course not chosen)."""
    course = conn.execute("SELECT dir, source, learn FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        return []
    cdir = Path(course["dir"])
    own = course["source"] == "self"
    if not own and course["learn"] != 1:
        return []
    where = "external_id LIKE 'self:%'" if own else "category = 'slides'"
    out = []
    for row in conn.execute(
        f"SELECT * FROM course_file WHERE course_id = ? AND kind IN ('file', 'assignment_file') AND {where} "
        "AND path IS NOT NULL ORDER BY COALESCE(learn_order, 9999), id",
        (course_id,),
    ):
        suffix = Path(str(row["path"])).suffix.lower()
        if suffix != ".pdf" and suffix not in scans.IMAGE_SUFFIXES:
            continue
        st = state(cdir, int(row["id"]))
        if (
            st.get("hash") == row["content_hash"]
            and (st.get("finished") or st.get("stopped") in FINAL)
            and not will_retry(st)
        ):
            continue  # done, or stopped for a reason only the student (or "read again") changes
        new = suffix == ".pdf" and st.get("hash") != row["content_hash"]
        pages = lessons.pages_of(cdir, int(row["id"]))
        if new and not pages and not own and Path(str(row["path"])).is_file():
            # A Canvas file's pages are not kept by the sync: read them once here (kept from now on).
            pages, problem = lessons.read_pages_checked(Path(str(row["path"])))
            lessons.store_pages(cdir, int(row["id"]), pages)
            note(cdir, int(row["id"]), str(row["content_hash"]), problem)
            if problem:
                continue
        if new and not scans.is_scan(pages):
            continue  # it has its text; a few picture pages are figures, not worth a call
        out.append(row)
    return out


def progress(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    """What the material panel shows for each scan: read so far, of how many, and any stop."""
    course = conn.execute("SELECT dir FROM course WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        return []
    cdir = Path(course["dir"])
    out = []
    for row in conn.execute(
        "SELECT id, title, content_hash FROM course_file WHERE course_id = ? AND external_id LIKE 'self:%' "
        "AND path IS NOT NULL",
        (course_id,),
    ):
        st = state(cdir, int(row["id"]))
        if not st or st.get("hash") != row["content_hash"]:
            continue
        out.append(
            {
                "id": row["id"],
                "title": row["title"],
                "done": len(set(st.get("read", [])) - _failed(st)),
                "total": int(st.get("total", 0)),
                "failed": len(_failed(st)),
                "finished": bool(st.get("finished")),
                "stopped": st.get("stopped", ""),
                "later": len(st.get("later") or []),
            }
        )
    return out


def reading_order(
    conn: sqlite3.Connection, cdir: Path, row: sqlite3.Row, st: dict[str, Any], todo: list[int]
) -> tuple[list[int], set[int], str, str]:
    """Which of ``todo`` to read, in what order (REQUIREMENTS §4.15 先读目录再按重点读): (pages in
    order, pages left until they are needed, the phase, what is due before reading on: "look" (or
    "look again") for
    the Coach's survey, "cut" for the whole file's cut, or "").

    A short scan is read from its start ("sequential"). A long one: its front, where the contents
    are ("front"); the first pages of two chapters to check the contents' page numbers ("probe");
    once cut whole by its structure, the pages of the lessons in the order they are needed
    ("lessons"). Without a structure that holds, from its start after all."""
    pictures = [int(n) for n in st.get("pictures") or []]
    if len(pictures) <= lessons.PRIORITY_FROM:
        return todo, set(), "sequential", ""
    fid = int(row["id"])
    if lessons.cut_whole(conn, int(row["course_id"]), fid):
        order, _ = lessons.page_priority(conn, fid)
        rank = {n: i for i, n in enumerate(order)}
        first = sorted((n for n in todo if n in rank), key=rank.__getitem__)
        return first, {n for n in todo if n not in rank}, "lessons", ""
    total = int(st.get("total") or 0)
    pages = (lessons.pages_of(cdir, fid) + [""] * total)[:total]
    read = {int(n) for n in st.get("read") or []}
    pics = set(pictures)
    known = {n for n in range(1, total + 1) if n not in pics or n in read}
    ready = next((n - 1 for n in range(1, total + 1) if n not in known), total)
    front = [n for n in todo if n <= structure.FRONT]
    if front:
        return front + [n for n in todo if n > structure.FRONT], set(), "front", ""
    f = structure.Paged(f"f{fid}", fid, str(row["title"]), Path(str(row["path"])), pages, ready, known)
    looked = structure.looked(cdir, fid)
    s = structure.cached(cdir, f)
    if s.whole:
        return todo, set(), "front", "cut"
    if not looked:
        return todo, set(), "front", "look"
    probes = [n for n in s.probes if n in todo]
    if probes:
        return probes + [n for n in todo if n not in probes], set(), "probe", ""
    if not s.found and ready < structure.FRONT_MAX:
        return todo, set(), "front", ""  # no chapter of the contents found yet: read on from the front
    if not s.found and looked < structure.FRONT_MAX:
        return todo, set(), "front", "look again"  # a second look, with all of the front read
    return todo, set(), "sequential", ""


def _split(text: str, wanted: list[int]) -> dict[int, str]:
    """The answer, page by page; pages missing from it stay unread for the next pass."""
    marks = list(_PAGE.finditer(text))
    out: dict[int, str] = {}
    for i, m in enumerate(marks):
        n = int(m.group(1))
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end() : end].strip()
        if n in wanted and body:
            out[n] = "" if body == "[No text]" else body
    if not marks and len(wanted) == 1 and text.strip():
        out[wanted[0]] = text.strip()  # one page, and the model left out the line before it
    return out


def read_file(
    conn: sqlite3.Connection,
    cdir: Path,
    row: sqlite3.Row,
    chat: Any,
    allowed: Any,
    scratch: Path,
    every: Any = None,
    restructure: Any = None,
) -> tuple[int, str]:
    """Read the unread pages of one file, in the order ``reading_order`` gives. ``allowed()``
    returns a reason to stop (usage limits) or None; ``every()``, if given, is called after each
    batch of a file read page by page; ``restructure()`` when the structure is due to be looked at
    (the lessons are cut again). Returns (pages read now, why it stopped or "")."""
    fid, path = int(row["id"]), Path(str(row["path"]))
    st = state(cdir, fid)
    if st.get("hash") != row["content_hash"]:
        st = {"hash": row["content_hash"], "read": [], "total": scans.page_count(path), "failed": {}}
    total = int(st["total"])
    pages = lessons.pages_of(cdir, fid)
    if len(pages) != total:
        pages = (pages + [""] * total)[:total]
    if "pictures" not in st:
        # Which pages are pictures is decided once, before any is read: "read again" reads the same.
        st["pictures"] = [n for n in range(1, total + 1) if len(pages[n - 1].strip()) < scans.TEXTLESS]
    failed = _failed(st)
    # Pages without a picture were once counted as read (2026-11-27): they are not.
    done = set(st.get("read", [])) - failed
    retry = will_retry(st)
    st.update(finished=False, stopped="")
    read_now = 0
    tried: set[str] = set()
    attempted: set[int] = set()  # pages tried in this pass: not tried again until the next one
    later: set[int] = set()
    while True:
        todo = [n for n in st["pictures"] if n not in done and n not in attempted and (n not in failed or retry)]
        order, later, phase, due = reading_order(conn, cdir, row, st | {"read": sorted(done)}, todo)
        if due and due not in tried and restructure is not None:
            # The front is read (or the contents are checked): the structure is looked at, and the
            # whole book cut by it when it holds, before reading on in the order it gives.
            tried.add(due)
            restructure()
            continue
        if not order:
            break
        why = allowed()
        if why:
            st["stopped"] = ""  # a limit is temporary: the next pass goes on
            _save_state(cdir, fid, st)
            return read_now, why
        batch = order[:BATCH]
        attempted.update(batch)
        files: list[Path] = []
        shown: list[int] = []
        for n in batch:
            try:
                pic = scans.picture(path, n)
            except scans.NoPicture as err:
                st.setdefault("failed", {})[str(n)] = str(err)
                continue
            st.get("failed", {}).pop(str(n), None)
            target = scratch / f"{fid}-{n}{pic.suffix}"
            target.write_bytes(pic.data)
            files.append(target)
            shown.append(n)
        if not files:
            _save_state(cdir, fid, st)
            continue
        prompt = prompts.fill(
            prompts._read("main/read_pages.md"),
            {"first": str(shown[0]), "last": str(shown[-1]), "title": str(row["title"])},
        )
        if len(shown) > 1 and shown != list(range(shown[0], shown[-1] + 1)):
            prompt += f"\nThe pictures are pages {', '.join(map(str, shown))}, in this order."
        result = chat.complete(prompt, images=files)  # a failure is the caller's to explain
        for n, text in _split(str(result.text), shown).items():
            pages[n - 1] = text
            done.add(n)
            read_now += 1
        st["read"] = sorted(done)
        _save_pages(cdir, fid, pages)
        _save_state(cdir, fid, st)
        chars = _write_text_cache(cdir, fid, "\n".join(p for p in pages if p.strip()))
        conn.execute("UPDATE course_file SET text_chars = ? WHERE id = ?", (chars, fid))
        record_event(conn, "scan_reading", "course", int(row["course_id"]), file=fid, done=len(done), total=total)
        if every is not None and phase == "sequential":
            every(len(shown))  # a book read page by page is cut again as it is read
    st["read"] = sorted(done)
    st["finished"] = True
    st["tried_with"] = scans.method()
    st["later"] = sorted(later)  # read when they are needed (a minor lesson opened, "read again")
    if st.get("failed"):
        # Said, never shown as done: how many pages gave no picture, and why (REQUIREMENTS §4.15).
        st["stopped"] = "part_failed" if done else "no_picture"
    elif len(done) < len(st["pictures"]) - len(later) and not read_now:
        st["stopped"] = "unread"
    _save_state(cdir, fid, st)
    return read_now, ""


def read_course(ctx: Any, conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    """Read every scan of the course; the lessons are cut again as text arrives. ``ctx`` is a
    services.Context. Returns what happened, also recorded as events for the page and Main."""
    from linja import usage
    from linja.backends.cli_codex import find_codex

    cfg = ctx.load_config()
    course = conn.execute("SELECT dir FROM course WHERE id = ?", (course_id,)).fetchone()
    rows = candidates(conn, course_id)
    if course is None or not rows:
        return {"read": 0}
    cdir = Path(course["dir"])

    def allowed() -> str | None:
        return usage.blocked(conn, cfg, "background", "main")

    def chats() -> list[Any]:
        # Main's AI first; if it cannot see pictures, Codex when it is there (REQUIREMENTS §4.15).
        out = [ctx.backend(cfg, "main")]
        if cfg.backend.for_role("main")[0] != "codex" and find_codex() is not None:
            other = copy.deepcopy(cfg)
            other.backend.roles["main"] = cfgmod.RoleBackend(kind="codex")
            out.append(ctx.backend(other, "main"))
        return out

    total_read = 0
    read_lately = [0]

    def every(n: int) -> None:
        # A long book is cut again as it is read, so its first lessons can be studied meanwhile.
        read_lately[0] += n
        if read_lately[0] >= RECUT_EVERY:
            read_lately[0] = 0
            _recut(ctx, conn, course_id)

    scratch = ctx.scratch
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        for row in rows:
            error = ""
            for chat in chats():
                try:
                    n, why = read_file(
                        conn, cdir, row, chat, allowed, Path(tmp), every, lambda: _recut(ctx, conn, course_id)
                    )
                except BackendError as err:
                    error = str(err)[:300]
                    log.info("%s could not read the pictures: %s", getattr(chat, "name", "AI"), error)
                    continue
                error = ""
                total_read += n
                if n and str(row["external_id"]).startswith("self:") is False:
                    # A Canvas file with new text: the Coach learns it again (it had nothing before).
                    from linja.learning import batches

                    conn.execute("UPDATE course_file SET learned_hash = NULL WHERE id = ?", (row["id"],))
                    batches.request(conn, course_id, "materials_changed", [int(row["id"])])
                if why:
                    record_event(conn, "scan_reading", "course", course_id, file=int(row["id"]), stopped=why)
                    if total_read:  # a limit that stopped it before any page changes nothing to cut
                        _recut(ctx, conn, course_id)
                    return {"read": total_read, "stopped": why}
                break
            if error:
                code = failure_code(error)
                st = state(cdir, int(row["id"]))
                st.update(stopped=code, error=error)
                _save_state(cdir, int(row["id"]), st)
                record_event(conn, "scan_reading", "course", course_id, file=int(row["id"]), stopped=code)
    if total_read:
        whole = [lessons.cut_whole(conn, course_id, int(r["id"])) for r in rows]
        if not all(whole):
            _recut(ctx, conn, course_id)
        if any(whole) and cfg.learning.auto:
            # Pages of the next lessons were read: they are prepared now (the cut stays as it is).
            from linja.learning import batches

            batches.request(conn, course_id, "materials_changed", [int(r["id"]) for r in rows])
    return {"read": total_read}


def failure_code(error: str) -> str:
    """Why no AI read the pages, as the page explains it: no AI set up, a limit, or an AI that
    does not take pictures."""
    low = error.lower()
    if any(k in low for k in ("not found on this computer", "no address", "api key", "not logged in", "401")):
        return "no_ai"
    if any(k in low for k in ("usage limit", "quota", "rate limit", "insufficient")):
        return "limit"
    return "cannot_see"


def _recut(ctx: Any, conn: sqlite3.Connection, course_id: int) -> None:
    """New text: the lessons are cut again (their signature only sees the file, not its pages)."""
    from linja import services

    # Emptied, not removed: a course that was cut before keeps its lessons while a limit holds.
    conn.execute("UPDATE job_mark SET fired_at = '' WHERE key = ?", (f"lessons:{course_id}",))
    try:
        services.prepare_course(ctx, conn, course_id)
    except Exception:  # the text is kept; the next look at the folder cuts the lessons
        log.exception("could not cut lessons after reading scans")
