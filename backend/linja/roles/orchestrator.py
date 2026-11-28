"""One Run: analyze -> solve -> (review: M2) -> distill -> finalize (ARCHITECTURE §5, §7).

State transitions happen only here, through ``states.transition``. A run never
reports success it did not verify (AGENTS.md rule 4), never lowers the bar to
"succeed" (rule 5), and never submits anything (rule 2).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import time
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from linja import assignment_files
from linja.backends import BackendError, ChatBackend, SolverBackend, Usage
from linja.core import todos
from linja.core.db import record_event, utcnow
from linja.core.locks import LockBusy, assignment_lock
from linja.core.states import IN_PROGRESS, State, TransitionError, transition
from linja.i18n import default_language, language_name, t
from linja.library.sync import read_index, text_of
from linja.packs import loader
from linja.roles import coach as coach_role
from linja.roles import main as main_role
from linja.roles.solver import StatusReview, review_status
from linja.workspace import paths
from linja.workspace.extract import extract_text

log = logging.getLogger(__name__)
MATERIAL_BUDGET_CHARS = 60_000
# Package-manager and interpreter caches an agent may leave in out/. They are not
# deliverables and can be hundreds of MB (M1: a 459 MB uv cache), so versions skip them.
TOOL_CACHE_DIRS = (
    "_miktex",
    ".texlive*",
    ".uv-cache",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".mypy_cache",
    ".ruff_cache",
    # Names a Solver gave its own (2026-11-28: 59009 files in a version); is_tool_dir finds the rest.
    "_venv",
    "_uv_cache",
    "_deps",
    "_python",
)
TOOL_MARKERS = ("pyvenv.cfg", "CACHEDIR.TAG")


def is_tool_dir(path: Path) -> bool:
    """A folder a tool made to run the work, not part of it: a virtual environment or package cache
    (they mark themselves), installed packages, a downloaded Python."""
    if path.name.startswith("cpython-") or path.name == "site-packages":
        return True
    try:
        names = os.listdir(path)
    except OSError:
        return False
    return any(m in names for m in TOOL_MARKERS) or any(n.endswith(".dist-info") for n in names)


def ignore_tools(folder: str, names: list[str]) -> set[str]:
    """For copytree: tool caches by name, and folders that are tools by what they hold."""
    out = set(shutil.ignore_patterns(*TOOL_CACHE_DIRS)(folder, names))
    return out | {
        n for n in names if n not in out and os.path.isdir(os.path.join(folder, n)) and is_tool_dir(Path(folder, n))
    }


def drop_tool_dirs(vdir: Path) -> int:
    """Remove the tool caches an AI version was once archived with. Returns how many folders went."""
    gone = 0
    for folder, dirs, _files in os.walk(vdir):
        drop = ignore_tools(folder, dirs)
        for name in sorted(drop):
            shutil.rmtree(Path(folder, name), onerror=paths._clear_readonly_and_retry)
            gone += 1
        dirs[:] = [d for d in dirs if d not in drop]
    return gone


DELIVERABLE_BUDGET_CHARS = 30_000
# REQUIREMENTS §4.5 AI 使用声明 (owner, 2026-11-28): the Solver works on, but writes no statement and
# packages nothing to hand in until the student has given theirs.
STATEMENT_NOTE = (
    "This assignment requires an AI-use statement and the student has not given theirs yet. Do not write one: "
    "where it goes, put the placeholder [AI-use statement: to be provided by the student]. Do not package the "
    "deliverables into the archive to hand in (zip or similar) yet: leave the files unpacked and say under "
    "NEEDS_USER that packaging waits for the student's statement. This is not a reason for PARTIAL or BLOCKED."
)
PACKAGES = (".zip", ".7z", ".rar", ".tar", ".tgz", ".gz")
TEXT_DELIVERABLE_SUFFIXES = {".md", ".txt", ".py", ".tex", ".java", ".c", ".cpp", ".js", ".ts", ".ipynb", ".csv"}


@dataclass
class RunOutcome:
    run_id: int
    state: State
    version: int | None = None
    message: str = ""


@dataclass
class SolveRound:
    review: StatusReview
    version: int | None
    vdir: Path | None
    backend_failed: bool  # the backend died or timed out without writing a status
    failure: str = ""


def recover_interrupted(conn: sqlite3.Connection, data_dir: Path, held: int | None = None) -> int:
    """ARCHITECTURE §5, §11: interrupted runs are marked failed and announced, never lost.

    A run still 'running' was interrupted when nobody holds its assignment's lock
    (core/locks.py: the OS drops the lock with the process that held it). ``held``:
    the assignment whose lock the caller already holds."""
    rows = conn.execute("SELECT id, assignment_id FROM run WHERE status = 'running'").fetchall()
    n = 0
    for r in rows:
        aid = int(r["assignment_id"])
        if aid == held:
            _mark_interrupted(conn, int(r["id"]), aid)
            n += 1
            continue
        try:
            with assignment_lock(data_dir, aid):
                _mark_interrupted(conn, int(r["id"]), aid)
                n += 1
        except LockBusy:
            continue  # still running, in this process or another
    return n


def _mark_interrupted(conn: sqlite3.Connection, run_id: int, aid: int) -> None:
    conn.execute(
        "UPDATE run SET status = 'failed', error = 'interrupted', finished_at = ? WHERE id = ? AND status = 'running'",
        (utcnow(), run_id),
    )
    state = conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()["state"]
    if State(state) in IN_PROGRESS:
        transition(conn, aid, State.FAILED, reason="interrupted")
    record_event(conn, "run_interrupted", "run", run_id)


def _bounded(sections: list[tuple[str, str]], budget: int) -> list[tuple[str, str]]:
    out, used = [], 0
    for title, text in sections:
        if not text.strip() or used >= budget:
            continue
        piece = text[: budget - used]
        used += len(piece)
        out.append((title, piece + ("\n[...truncated]" if len(piece) < len(text) else "")))
    return out


def course_material_sections(course_dir: Path) -> list[tuple[str, str]]:
    cdir = course_dir / "_course"
    sections: list[tuple[str, str]] = []
    for name, title in (("syllabus.md", "Syllabus"), ("front_page.md", "Course home page")):
        p = cdir / name
        if p.is_file():
            sections.append((title, p.read_text(encoding="utf-8")))
    # Rules, rubrics and policies from the course library (REQUIREMENTS §4.9).
    index = read_index(course_dir)
    for e in index:
        if e["category"] == "syllabus" and e["kind"] not in ("syllabus", "front_page") and e["path"]:
            text = text_of(course_dir, int(e["id"]))
            if text.strip():
                sections.append((f"Course file: {e['title']}", text))
    sections = _bounded(sections, MATERIAL_BUDGET_CHARS)
    listing = [
        f"{e['id']} | {e['category']} | {e['title']}" + (f" | {e['location']}" if e["location"] else "")
        for e in index
        if e["path"] and e["kind"] != "announcement"
    ]
    if listing:
        sections.append(("Course library (id | category | title | where)", "\n".join(listing[:400])))
    return sections


MAX_MATERIALS_BYTES = 200 * 1024 * 1024


def copy_materials(course_dir: Path, ids: list[str], dest: Path) -> list[str]:
    """Copy the course files Main chose into the Solver's ./materials/ (REQUIREMENTS
    §4.9). Returns the copied names. Copies only: the library itself is never touched."""
    by_id = {str(e["id"]): e for e in read_index(course_dir)}
    copied: list[str] = []
    total = 0
    for i in ids:
        e = by_id.get(str(i))
        if e is None or not e["path"]:
            continue
        src = Path(e["path"])
        if not src.is_file() or total + src.stat().st_size > MAX_MATERIALS_BYTES:
            continue
        target = paths.unique_path(dest / e["category"] / src.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        total += src.stat().st_size
        copied.append(target.relative_to(dest).as_posix())
    return copied


def manifest_of(vdir: Path) -> list[dict[str, object]]:
    out = []
    for p in sorted(vdir.rglob("*")):
        if p.is_file():
            out.append(
                {
                    "path": p.relative_to(vdir).as_posix(),
                    "size": p.stat().st_size,
                    "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                }
            )
    return out


def deliverable_sections(vdir: Path, budget: int = DELIVERABLE_BUDGET_CHARS) -> list[tuple[str, str]]:
    sections = []
    for p in sorted(vdir.rglob("*")):
        if not p.is_file():
            continue
        name = f"Deliverable: {p.relative_to(vdir).as_posix()}"
        # One file LINJA cannot read (another encoding, a broken notebook) is said as such;
        # it never stops the run (found 2026-11-26: a notebook in GBK failed every distillation).
        try:
            if p.suffix.lower() == ".ipynb":
                sections.append((name, notebook_text(p)))
            elif p.suffix.lower() in TEXT_DELIVERABLE_SUFFIXES:
                sections.append((name, p.read_text("utf-8", errors="replace")))
            elif p.suffix.lower() in (".pdf", ".docx"):
                sections.append((name, extract_text(p).text))
        except Exception as err:  # noqa: BLE001 - recorded in the text the model sees
            sections.append((name, f"(LINJA could not read this file: {type(err).__name__})"))
    return _bounded(sections, budget)


def notebook_text(path: Path) -> str:
    """Cells and text outputs of a notebook, without the JSON and image noise."""
    try:
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")  # saved in another encoding: mostly still readable
        nb = json.loads(text)
    except (OSError, ValueError):
        return ""
    if not isinstance(nb, dict):
        return ""
    out = []
    for cell in nb.get("cells", []):
        src = "".join(cell.get("source", []))
        out.append(f"[{cell.get('cell_type', 'cell')}]\n{src}")
        for o in cell.get("outputs", []) or []:
            text = "".join(o.get("text", []) or o.get("data", {}).get("text/plain", []) or [])
            if text.strip():
                out.append(f"[output]\n{text[:2000]}")
    return "\n\n".join(out)


# (file reference: id or API URL, destination dir) -> saved path. Raises on failure.
FileFetcher = Callable[[str, Path], Path]


def _name_key(name: str) -> str:
    return name.strip().casefold()


def _loose(name: str) -> str:
    """A name with case, spaces and punctuation gone: "Starter Code (v2).zip" ~ "starter_code_v2.zip"."""
    return "".join(ch for ch in name.casefold() if ch.isalnum())


def match_course_files(
    names: list[str], files: list[dict[str, object]]
) -> tuple[dict[str, dict[str, object]], list[str]]:
    """Match file names mentioned in an assignment against the course file list.
    Exact name first, then the same name without extension (``coursework1`` ->
    ``coursework1.zip``). Ambiguous stems are not guessed."""
    by_name: dict[str, list[dict[str, object]]] = {}
    by_stem: dict[str, list[dict[str, object]]] = {}
    for f in files:
        name = str(f.get("display_name") or "")
        by_name.setdefault(_name_key(name), []).append(f)
        by_stem.setdefault(_name_key(Path(name).stem), []).append(f)
    found: dict[str, dict[str, object]] = {}
    missing: list[str] = []
    for n in names:
        hits = by_name.get(_name_key(n)) or by_stem.get(_name_key(Path(n).stem if "." in n else n)) or []
        if len(hits) == 1:
            found[n] = hits[0]
        else:
            missing.append(n)
    return found, missing


def _archive_members(att: Path) -> set[str]:
    """Base names of files inside downloaded zip archives. Reads the listing only;
    nothing is extracted (untrusted content)."""
    names: set[str] = set()
    if not att.is_dir():
        return names
    for z in att.glob("*.zip"):
        try:
            with zipfile.ZipFile(z) as zf:
                names |= {_name_key(Path(n).name) for n in zf.namelist() if not n.endswith("/")}
        except (zipfile.BadZipFile, OSError):
            continue
    return names


class SolverActivity:
    """Solver progress as ``solver_activity`` events for the chat's work log (ARCHITECTURE §8):
    one event per kind at most every ``every_s`` seconds, and the latest one is never
    lost (it is written when the next arrives or when the Solver finishes)."""

    LIMITS: ClassVar[dict[str, int]] = {"command": 160, "file": 300, "note": 300}

    def __init__(self, conn: sqlite3.Connection, run_id: int, round_no: int, every_s: float = 2.0) -> None:
        self.conn = conn
        self.run_id = run_id
        self.round_no = round_no
        self.every_s = every_s
        self._last: dict[str, float] = {}
        self._held: dict[str, str] = {}

    def __call__(self, kind: str, text: str) -> None:
        if kind not in self.LIMITS or not text.strip():
            return
        text = " ".join(text.split())[: self.LIMITS[kind]]
        now = time.monotonic()
        if now - self._last.get(kind, -1e9) < self.every_s:
            self._held[kind] = text  # written later, so the newest step always shows
            return
        self._held.pop(kind, None)
        self._write(kind, text, now)

    def flush(self) -> None:
        for kind, text in list(self._held.items()):
            self._write(kind, text, time.monotonic())
        self._held.clear()

    def _write(self, kind: str, text: str, now: float) -> None:
        self._last[kind] = now
        try:
            record_event(self.conn, "solver_activity", "run", self.run_id, kind=kind, text=text, round=self.round_no)
        except Exception:  # the work log must never break a run; logged below
            log.warning("could not record Solver activity for run %s", self.run_id, exc_info=True)


class Orchestrator:
    def __init__(
        self,
        conn: sqlite3.Connection,
        chat: ChatBackend,
        solver: SolverBackend,
        packs_dir: Path,
        scratch_root: Path,
        solver_timeout_s: int,
        fetch_file: FileFetcher | None = None,
        max_run_tokens: int = 0,
        max_run_minutes: int = 0,
        coach: ChatBackend | None = None,
        on_distilled: Callable[[int, Path], None] | None = None,
        on_materials: Callable[[int, list[int]], None] | None = None,
        student_context: Callable[[int], str] | None = None,
        fetch_library: Callable[[int], object] | None = None,
        on_finished: Callable[[int, int, str, str | None], None] | None = None,
        on_progress: Callable[[int, int, str, dict[str, Any]], None] | None = None,
        decide: Callable[..., main_role.Decision] | None = None,
        work_name: str = "solver",
    ) -> None:
        self.conn = conn
        self.chat = chat
        self.solver = solver
        self.packs_dir = packs_dir
        self.scratch_root = scratch_root
        self.solver_timeout_s = solver_timeout_s
        # REQUIREMENTS §7: every role may use its own backend and model.
        self.coach = coach or chat
        # (assignment id, study notes path) -> None: feeds the course knowledge base.
        self.on_distilled = on_distilled
        # (assignment id, course_file ids Main picked for the Solver) -> those get organised too
        self.on_materials = on_materials
        # assignment id -> the student's profile and chat instructions (REQUIREMENTS §4.11, §4.12)
        self.student_context = student_context
        # course_file id -> downloads a listed library file on demand (REQUIREMENTS §4.9)
        self.fetch_library = fetch_library
        # (run id, assignment id, status, error) -> Main reports in the chat, retries if it can
        self.on_finished = on_finished
        # (assignment id, run id, what, details) -> Main narrates the relay in the chat
        self.on_progress = on_progress
        # (run_id, aid, node, allowed, suggested, rounds_left, facts) -> Decision: Main judges each
        # step (REQUIREMENTS §4.12.0). None: LINJA's defaults (CLI, tests).
        self.decide = decide
        # Fixed scratch folder for this run's Solver (ARCHITECTURE §11: a small pool, one per
        # parallel run, because Codex records every folder it runs in as a trusted project).
        self.work_name = work_name
        self.fetch_file = fetch_file
        self.max_run_tokens = max_run_tokens
        self.max_run_minutes = max_run_minutes
        self.usage = Usage()
        self._started = time.monotonic()

    # ------------------------------------------------------------------ helpers

    def _step(self, run_id: int, aid: int, to: State, reason: str = "") -> None:
        transition(self.conn, aid, to, reason)
        self.conn.execute("UPDATE run SET step = ? WHERE id = ?", (to, run_id))

    def _ensure(self, run_id: int, aid: int, to: State, reason: str = "") -> None:
        """Move to ``to`` unless already there: Main's choices can revisit a step."""
        row = self.conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()
        if row is not None and row["state"] != to:
            self._step(run_id, aid, to, reason)

    def _finish(self, run_id: int, status: str, error: str | None = None) -> None:
        self.conn.execute(
            "UPDATE run SET status = ?, error = ?, usage_json = ?, finished_at = ? WHERE id = ?",
            (status, error, json.dumps(asdict(self.usage)), utcnow(), run_id),
        )
        record_event(self.conn, "run_finished", "run", run_id, status=status, usage=asdict(self.usage))
        if self.on_finished is not None:
            aid = self.conn.execute("SELECT assignment_id FROM run WHERE id = ?", (run_id,)).fetchone()[0]
            try:
                self.on_finished(run_id, int(aid), status, error)
            except Exception as err:  # noqa: BLE001 - reporting must never break the run's own bookkeeping
                record_event(self.conn, "main_report_failed", "run", run_id, error=str(err)[:200])

    @staticmethod
    def _analysis_sections(a: sqlite3.Row, adir: Path, assignment_text: str) -> list[tuple[str, str]]:
        att = adir / "source" / "attachments"
        names = sorted(p.name for p in att.glob("*")) if att.is_dir() else []
        members = sorted(_archive_members(att))
        sections = [("Assignment", assignment_text)]
        if names:
            listing = "\n".join(names)
            if members:
                listing += "\n\nFiles inside the archives:\n" + "\n".join(members[:200])
            sections.append(("Attachment file names", listing))
        if a["rubric_json"]:
            sections.append(("Canvas rubric", a["rubric_json"]))
        return sections + course_material_sections(Path(a["course_dir"]))

    def _fetch_referenced(self, run_id: int, aid: int, adir: Path, course_dir: Path, names: list[str]) -> int:
        """ARCHITECTURE §6: fetch course files the assignment names but does not link.
        Returns how many files were newly downloaded."""
        if not names:
            return 0
        att = adir / "source" / "attachments"
        fetched = 0
        have = {_name_key(p.name) for p in att.glob("*")} if att.is_dir() else set()
        names = [n for n in names if _name_key(n) not in have]
        files_json = course_dir / "_course" / "files.json"
        files = json.loads(files_json.read_text(encoding="utf-8")) if files_json.is_file() else []
        found, missing = match_course_files(names, files)
        for name, f in found.items():
            if _name_key(str(f.get("display_name"))) in have:
                continue
            if self.fetch_file is None:
                missing.append(name)
                continue
            try:
                self.fetch_file(str(f["id"]), att)
                fetched += 1
                record_event(self.conn, "referenced_file_fetched", "run", run_id, file_id=f.get("id"))
            except Exception as err:  # noqa: BLE001 - any fetch failure becomes a TODO, never a crash
                record_event(self.conn, "referenced_file_failed", "run", run_id, error=type(err).__name__)
                missing.append(name)
        inside = _archive_members(att)
        still: list[str] = []
        for name in missing:
            # Not under Files by that name: it may sit in a module, a page or another assignment's
            # attachments, all in the course library (REQUIREMENTS §4.9.1, 2026-11-27).
            got = self._from_library(run_id, aid, name, att)
            fetched += got
            if not got:
                still.append(name)
        for name in still:
            if _name_key(Path(name).name) in inside:
                continue  # shipped inside a downloaded archive
            todos.add(
                self.conn,
                todos.NewTodo(todos.Kind.ATTACHMENT_MISSING, "blocking", t("todo.attachment_missing", name=name)),
                aid,
                dedupe=True,
            )
        return fetched

    def _from_library(self, run_id: int, aid: int, name: str, att: Path) -> int:
        """A file the assignment names, found anywhere in the course library by a close name (one
        match only: a guess between two is not made). Downloaded if needed, copied next to the
        assignment's attachments, and said in the run's record. Returns 1 when found."""
        want = _loose(name)
        if len(want) < 3:
            return 0
        row = self.conn.execute("SELECT a.course_id FROM assignment a WHERE a.id = ?", (aid,)).fetchone()
        if row is None:
            return 0
        hits = [
            r
            for r in self.conn.execute(
                "SELECT id, title, path FROM course_file WHERE course_id = ? AND kind IN ('file', 'assignment_file')",
                (row["course_id"],),
            )
            if want in _loose(str(r["title"])) or _loose(Path(str(r["title"])).stem) == want
        ]
        if len(hits) != 1:
            return 0
        hit = hits[0]
        if not hit["path"] and self.fetch_library is not None:
            try:
                self.fetch_library(int(hit["id"]))
            except Exception as err:  # noqa: BLE001 - not found after all: the to-do says so
                record_event(self.conn, "referenced_file_failed", "run", run_id, error=type(err).__name__)
                return 0
        path = self.conn.execute("SELECT path FROM course_file WHERE id = ?", (hit["id"],)).fetchone()["path"]
        if not path or not Path(path).is_file():
            return 0
        att.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, att / Path(path).name)
        record_event(self.conn, "referenced_file_fetched", "run", run_id, file_id=hit["id"], found_in="library")
        return 1

    def _progress(self, aid: int, run_id: int, what: str, **details: Any) -> None:
        if self.on_progress is None:
            return
        try:
            self.on_progress(aid, run_id, what, details)
        except Exception as err:  # noqa: BLE001 - narration must never break a run
            record_event(self.conn, "main_report_failed", "run", run_id, error=str(err)[:200])

    def _judge(
        self,
        run_id: int,
        aid: int,
        node: str,
        allowed: list[str],
        suggested: str,
        rounds_left: int,
        facts: list[tuple[str, str]],
    ) -> main_role.Decision:
        """Ask Main; keep only what the guard rails allow (ARCHITECTURE §7 "Main 决策")."""
        if self.decide is None:
            return main_role.Decision(suggested, by_main=False)
        decision = self.decide(run_id, aid, node, allowed, suggested, rounds_left, facts)
        self.usage.add(decision.usage)
        if decision.action not in allowed:
            record_event(self.conn, "main_decision_rejected", "run", run_id, node=node, action=decision.action)
            decision.action = suggested
        record_event(
            self.conn, "main_decided", "run", run_id, node=node, action=decision.action, by_main=decision.by_main
        )
        return decision

    def _student(self, aid: int) -> str:
        return self.student_context(aid) if self.student_context else ""

    def _fetch_library_files(self, run_id: int, ids: list[int]) -> None:
        """Download listed library files an agent needs. Best effort: a file that
        cannot be fetched is recorded, and the run goes on without it."""
        if self.fetch_library is None:
            return
        for fid in ids:
            row = self.conn.execute("SELECT path FROM course_file WHERE id = ?", (fid,)).fetchone()
            if row is None or row["path"]:
                continue
            try:
                self.fetch_library(fid)
            except Exception as err:  # noqa: BLE001 - never fail a run over an optional material
                record_event(self.conn, "library_download_failed", "run", run_id, file_id=fid, error=str(err)[:200])

    def _choose_pack(self, category: str) -> loader.Pack:
        names = loader.available(self.packs_dir)
        pack_id = category if category in names else "general"
        return loader.load(self.packs_dir, pack_id)

    # --------------------------------------------------------------------- run

    def resumable(self, aid: int) -> sqlite3.Row | None:
        """The latest run, if it failed during distillation after the Solver finished
        and its records are intact (ARCHITECTURE §5: continue from the last completed step)."""
        last = self.conn.execute(
            "SELECT r.*, ar.version, ar.path AS vpath FROM run r "
            "LEFT JOIN artifact ar ON ar.run_id = r.id AND ar.origin = 'ai' "
            "WHERE r.assignment_id = ? ORDER BY r.id DESC LIMIT 1",
            (aid,),
        ).fetchone()
        if last is None or last["status"] != "failed" or last["step"] != State.DISTILLING or not last["pack_id"]:
            return None
        a = self.conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()
        prev = Path(a["dir"]) / ".linja" / "runs" / str(last["id"])
        if not ((prev / "analysis.json").is_file() and (prev / "review.json").is_file()):
            return None
        return last

    def _resume(self, run_id: int, a: sqlite3.Row, adir: Path, rdir: Path, prev: sqlite3.Row) -> RunOutcome:
        aid = int(a["id"])
        prev_dir = adir / ".linja" / "runs" / str(prev["id"])
        for name in ("analysis.json", "review.json", "status.json", "final_prompt.md"):
            if (prev_dir / name).is_file():
                shutil.copy2(prev_dir / name, rdir / name)
        raw = json.loads((prev_dir / "analysis.json").read_text(encoding="utf-8"))
        raw["usage"] = Usage(**raw.get("usage", {}))
        analysis = main_role.Analysis(**raw)
        review = StatusReview(**json.loads((prev_dir / "review.json").read_text(encoding="utf-8")))
        pack = loader.load(self.packs_dir, str(prev["pack_id"]))
        self.conn.execute(
            "UPDATE run SET category = ?, pack_id = ?, pack_version = ?, rounds = ? WHERE id = ?",
            (analysis.category, pack.id, pack.version, prev["rounds"], run_id),
        )
        record_event(self.conn, "run_resumed", "run", run_id, from_run=prev["id"], step=State.DISTILLING)
        # Re-attach the student's TODOs to this run (the previous run's are superseded).
        self._finalize_todos(run_id, aid, analysis, review)
        self._step(run_id, aid, State.DISTILLING, reason=f"resume from run {prev['id']}")
        assignment_text = (adir / "source" / "assignment.md").read_text(encoding="utf-8")
        vdir = Path(prev["vpath"]) if prev["vpath"] else None
        return self._distill_and_finish(run_id, aid, adir, assignment_text, pack, review, prev["version"], vdir)

    def rereadable(self, aid: int) -> sqlite3.Row | None:
        """The latest run, if it was judged BLOCKED only because the Solver's report
        could not be read, and it left a version behind (ARCHITECTURE §5 "重读")."""
        last = self.conn.execute(
            "SELECT r.*, ar.version, ar.path AS vpath FROM run r "
            "JOIN artifact ar ON ar.run_id = r.id AND ar.origin = 'ai' "
            "WHERE r.assignment_id = ? ORDER BY r.id DESC, ar.version DESC LIMIT 1",
            (aid,),
        ).fetchone()
        if last is None or last["status"] != "blocked" or not last["pack_id"]:
            return None
        a = self.conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()
        prev = Path(a["dir"]) / ".linja" / "runs" / str(last["id"])
        try:
            old = json.loads((prev / "review.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        unreadable = old.get("reported") is None and any("status.json unreadable" in p for p in old.get("problems", []))
        if not unreadable or not (prev / "status.json").is_file() or not (prev / "analysis.json").is_file():
            return None
        return last

    def _reread(self, run_id: int, a: sqlite3.Row, adir: Path, rdir: Path, prev: sqlite3.Row) -> RunOutcome:
        aid = int(a["id"])
        prev_dir = adir / ".linja" / "runs" / str(prev["id"])
        for name in ("analysis.json", "status.json", "final_prompt.md"):
            if (prev_dir / name).is_file():
                shutil.copy2(prev_dir / name, rdir / name)
        raw = json.loads((prev_dir / "analysis.json").read_text(encoding="utf-8"))
        raw["usage"] = Usage(**raw.get("usage", {}))
        analysis = main_role.Analysis(**raw)
        pack = loader.load(self.packs_dir, str(prev["pack_id"]))
        vdir = Path(prev["vpath"])
        # Rebuild the Solver's view (status.json next to out/) to check it again.
        work = self.scratch_root / f"{self.work_name}-reread"
        paths.safe_rmtree_within(work, self.scratch_root)
        shutil.copytree(vdir, work / "out")
        shutil.copy2(prev_dir / "status.json", work / "status.json")
        review = review_status(work)
        paths.safe_rmtree_within(work, self.scratch_root)
        (rdir / "review.json").write_text(json.dumps(asdict(review), ensure_ascii=False, indent=2), "utf-8")
        self.conn.execute(
            "UPDATE run SET category = ?, pack_id = ?, pack_version = ?, rounds = ? WHERE id = ?",
            (analysis.category, pack.id, pack.version, prev["rounds"], run_id),
        )
        record_event(self.conn, "run_reread", "run", run_id, from_run=prev["id"], status=review.final)
        if review.final == "BLOCKED":
            self._step(run_id, aid, State.ANALYZING, reason=f"re-read run {prev['id']}")
            self._step(run_id, aid, State.BLOCKED, reason="solver report still not usable")
            self._finalize_todos(run_id, aid, analysis, review, blocked_reason="; ".join(review.problems))
            self._finish(run_id, "blocked")
            return RunOutcome(run_id, State.BLOCKED, prev["version"], review.summary)
        assignment_text = (adir / "source" / "assignment.md").read_text(encoding="utf-8")
        return self._review_and_finish(
            run_id, aid, adir, rdir, pack, analysis, assignment_text, review, prev["version"], vdir
        )

    def run(self, assignment_id: int, fresh: bool = False) -> RunOutcome:
        """Queue and execute immediately (CLI path)."""
        self.enqueue(assignment_id, fresh)
        return self.execute(assignment_id)

    def enqueue_revision(self, assignment_id: int) -> None:
        """Revise the latest AI version following the student's chat (REQUIREMENTS §4.12)."""
        if self.revisable(assignment_id) is None:
            raise ValueError("there is no AI version to revise yet")
        transition(self.conn, assignment_id, State.QUEUED, reason="student asked for a revision")
        record_event(self.conn, "run_queued", "assignment", assignment_id, fresh=False, revise=True)

    def revisable(self, aid: int) -> sqlite3.Row | None:
        """The latest run that left an AI version and a usable analysis."""
        row = self.conn.execute(
            "SELECT r.*, ar.version, ar.path AS vpath FROM run r "
            "JOIN artifact ar ON ar.run_id = r.id AND ar.origin = 'ai' "
            "WHERE r.assignment_id = ? AND r.pack_id IS NOT NULL ORDER BY ar.version DESC LIMIT 1",
            (aid,),
        ).fetchone()
        if row is None:
            return None
        a = self.conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()
        ok = (Path(a["dir"]) / ".linja" / "runs" / str(row["id"]) / "analysis.json").is_file()
        return row if ok else None

    def _queued_revise(self, assignment_id: int) -> bool:
        row = self.conn.execute(
            "SELECT payload FROM event WHERE type = 'run_queued' AND entity_id = ? ORDER BY id DESC LIMIT 1",
            (assignment_id,),
        ).fetchone()
        return bool(row and json.loads(row["payload"]).get("revise"))

    def _revise(self, run_id: int, a: sqlite3.Row, adir: Path, rdir: Path, prev: sqlite3.Row) -> RunOutcome:
        aid = int(a["id"])
        prev_dir = adir / ".linja" / "runs" / str(prev["id"])
        shutil.copy2(prev_dir / "analysis.json", rdir / "analysis.json")
        raw = json.loads((prev_dir / "analysis.json").read_text(encoding="utf-8"))
        raw["usage"] = Usage(**raw.get("usage", {}))
        analysis = main_role.Analysis(**raw)
        pack = loader.load(self.packs_dir, str(prev["pack_id"]))
        self.conn.execute(
            "UPDATE run SET category = ?, pack_id = ?, pack_version = ? WHERE id = ?",
            (analysis.category, pack.id, pack.version, run_id),
        )
        record_event(self.conn, "run_revising", "run", run_id, from_version=prev["version"])
        self._step(run_id, aid, State.SOLVING, reason=f"revise v{prev['version']} from the student's chat")
        assignment_text = (adir / "source" / "assignment.md").read_text(encoding="utf-8")
        old_status = prev_dir / "status.json"
        report = old_status.read_text(encoding="utf-8-sig")[:8000] if old_status.is_file() else ""
        rnd = self._solve_round(
            run_id, aid, adir, rdir, pack, analysis, assignment_text, 1, Path(prev["vpath"]), report
        )
        if rnd.backend_failed:
            raise BackendError(f"solver produced no status ({rnd.failure})")
        return self._review_and_finish(
            run_id, aid, adir, rdir, pack, analysis, assignment_text, rnd.review, rnd.version, rnd.vdir
        )

    def enqueue(self, assignment_id: int, fresh: bool = False) -> None:
        """User said go: move to QUEUED. The executor (or the CLI) picks it up.
        The 'fresh' choice travels in the event so it survives a restart."""
        if self.conn.execute("SELECT 1 FROM assignment WHERE id = ?", (assignment_id,)).fetchone() is None:
            raise ValueError(f"assignment {assignment_id} not found")
        transition(self.conn, assignment_id, State.QUEUED, reason="user started")
        record_event(self.conn, "run_queued", "assignment", assignment_id, fresh=fresh)

    def _queued_fresh(self, assignment_id: int) -> bool:
        row = self.conn.execute(
            "SELECT payload FROM event WHERE type = 'run_queued' AND entity_id = ? ORDER BY id DESC LIMIT 1",
            (assignment_id,),
        ).fetchone()
        return bool(row and json.loads(row["payload"]).get("fresh"))

    def execute(self, assignment_id: int) -> RunOutcome:
        a = self.conn.execute(
            "SELECT a.*, c.dir AS course_dir, c.code AS course_code FROM assignment a "
            "JOIN course c ON c.id = a.course_id WHERE a.id = ?",
            (assignment_id,),
        ).fetchone()
        if a is None:
            raise ValueError(f"assignment {assignment_id} not found")
        if a["state"] != State.QUEUED:
            raise TransitionError(f"assignment {assignment_id} is {a['state']}, not QUEUED")
        fresh = self._queued_fresh(assignment_id)
        revise = None if fresh or not self._queued_revise(assignment_id) else self.revisable(assignment_id)
        prev = None if fresh or revise is not None else self.resumable(assignment_id)
        reread = None if fresh or prev is not None or revise is not None else self.rereadable(assignment_id)
        cur = self.conn.execute(
            "INSERT INTO run (assignment_id, status, step, backend, model, started_at) "
            "VALUES (?, 'running', ?, ?, ?, ?)",
            (assignment_id, State.QUEUED, self.solver.name, self.solver.model, utcnow()),
        )
        run_id = int(cur.lastrowid or 0)
        # Which agent ran with which model: shown as the relay flow (REQUIREMENTS §7).
        roles = {
            role: {"backend": b.name, "model": b.model}
            for role, b in (
                ("main", self.chat),
                ("solver", self.solver),
                ("coach", self.coach),
            )
        }
        record_event(self.conn, "run_started", "run", run_id, assignment_id=assignment_id, roles=roles)
        adir = Path(a["dir"])
        rdir = adir / ".linja" / "runs" / str(run_id)
        rdir.mkdir(parents=True, exist_ok=True)
        try:
            if prev is not None:
                return self._resume(run_id, a, adir, rdir, prev)
            if revise is not None:
                return self._revise(run_id, a, adir, rdir, revise)
            if reread is not None:
                return self._reread(run_id, a, adir, rdir, reread)
            return self._run(run_id, a, adir, rdir)
        except Exception as err:
            # LINJA's own failure, distinct from "the assignment cannot be done". Any kind of it:
            # an unexpected one used to escape and leave only "interrupted" behind.
            if not isinstance(err, (BackendError, loader.PackError, OSError)):
                log.exception("run %s of assignment %s", run_id, assignment_id)
            state = State(
                self.conn.execute("SELECT state FROM assignment WHERE id = ?", (assignment_id,)).fetchone()[0]
            )
            if state in IN_PROGRESS:
                transition(self.conn, assignment_id, State.FAILED, reason=type(err).__name__)
            self._finish(run_id, "failed", f"{type(err).__name__}: {err}")
            todos.write_todo_md(self.conn, assignment_id)
            return RunOutcome(run_id, State.FAILED, message=str(err))

    def _run(self, run_id: int, a: sqlite3.Row, adir: Path, rdir: Path) -> RunOutcome:
        aid = int(a["id"])
        assignment_text = (adir / "source" / "assignment.md").read_text(encoding="utf-8")

        # ANALYZING ------------------------------------------------------------
        self._step(run_id, aid, State.ANALYZING)
        # Rules and rubrics live in the syllabus files; only slides come down at sync.
        self._fetch_library_files(
            run_id,
            [
                int(r["id"])
                for r in self.conn.execute(
                    "SELECT id FROM course_file WHERE course_id = ? AND category = 'syllabus' AND path IS NULL "
                    "AND kind IN ('file', 'assignment_file') AND skipped_reason = 'on_demand'",
                    (a["course_id"],),
                )
            ],
        )
        # The assignment's files wherever the course keeps them, before Main judges whether work
        # can start (REQUIREMENTS §4.9.1 找齐作业文件).
        found = assignment_files.find(
            self.conn, a, adir, assignment_text, self.chat, self.fetch_library, language_name(default_language())
        )
        if found:
            self._progress(aid, run_id, "files_found", files=found)
        analysis = main_role.analyze(self.chat, self._analysis_sections(a, adir, assignment_text), self._student(aid))
        self.usage.add(analysis.usage)
        # Named-but-unlinked course files are fetched before deciding whether work can
        # start; if that brings in new material, Main judges again once (§6).
        fetched = self._fetch_referenced(run_id, aid, adir, Path(a["course_dir"]), analysis.referenced_files)
        if fetched and not analysis.can_start:
            (rdir / "analysis-initial.json").write_text(
                json.dumps(asdict(analysis), ensure_ascii=False, indent=2), "utf-8"
            )
            analysis = main_role.analyze(
                self.chat, self._analysis_sections(a, adir, assignment_text), self._student(aid)
            )
            self.usage.add(analysis.usage)
        (rdir / "analysis.json").write_text(json.dumps(asdict(analysis), ensure_ascii=False, indent=2), "utf-8")
        self._progress(
            aid,
            run_id,
            "analyzed",
            category=analysis.category,
            summary=analysis.summary,
            deliverables=analysis.deliverables,
            human_only=[h.get("item", "") for h in analysis.human_only],
            materials=len(analysis.relevant_materials),
            policy=len(analysis.ai_policy_excerpts),
            can_start=analysis.can_start,
            reason=analysis.cannot_start_reason,
            report=analysis.report,
        )
        if analysis.rejected_quotes:
            record_event(self.conn, "quotes_rejected", "run", run_id, count=len(analysis.rejected_quotes))
        self.conn.execute("UPDATE run SET category = ? WHERE id = ?", (analysis.category, run_id))
        if analysis.statement_required:
            self._progress(aid, run_id, "ai_statement", sample=analysis.statement_sample)
            analysis.extra_instructions = f"{analysis.extra_instructions}\n\n{STATEMENT_NOTE}".strip()

        if not analysis.can_start:
            self._step(run_id, aid, State.BLOCKED, reason="main: cannot start")
            self._finalize_todos(run_id, aid, analysis, None, blocked_reason=analysis.cannot_start_reason)
            self._finish(run_id, "blocked")
            return RunOutcome(run_id, State.BLOCKED, message=analysis.cannot_start_reason)

        pack = self._choose_pack(analysis.category)
        self.conn.execute("UPDATE run SET pack_id = ?, pack_version = ? WHERE id = ?", (pack.id, pack.version, run_id))

        self._check_limits_before_solving()

        # SOLVING (round 1) ----------------------------------------------------
        self._step(run_id, aid, State.SOLVING)
        rnd = self._solve_round(run_id, aid, adir, rdir, pack, analysis, assignment_text, 1, None)
        if rnd.backend_failed:
            # No status and the backend died or hit the limit: LINJA failed, not the assignment.
            raise BackendError(f"solver produced no status ({rnd.failure})")
        review, version, vdir = rnd.review, rnd.version, rnd.vdir
        return self._review_and_finish(run_id, aid, adir, rdir, pack, analysis, assignment_text, review, version, vdir)

    def _review_and_finish(
        self,
        run_id: int,
        aid: int,
        adir: Path,
        rdir: Path,
        pack: loader.Pack,
        analysis: main_role.Analysis,
        assignment_text: str,
        review: StatusReview,
        version: int | None,
        vdir: Path | None,
    ) -> RunOutcome:
        """The relay after a Solver round: Main judges each step (REQUIREMENTS §4.12.0);
        LINJA enforces the rounds and limits and never lets a failed revision replace a
        usable version (§7)."""
        revisions = 0

        def rounds_left() -> int:
            return 0 if self._limit_reason() else max(0, pack.max_rounds - revisions)

        while True:
            blocked = review.final == "BLOCKED"
            self._finalize_todos(
                run_id, aid, analysis, review,
                blocked_reason=(review.summary or "; ".join(review.problems)) if blocked else None,
            )  # fmt: skip
            # "distill" hands over what there is; it never turns PARTIAL into DONE.
            allowed = ["stop", "revise"] if blocked else ["distill", "revise"]
            if not rounds_left():
                allowed = allowed[:1]
            d = self._judge(run_id, aid, "solver_returned", allowed, allowed[0], rounds_left(),
                            self._facts(analysis, review, vdir))  # fmt: skip
            if d.action == "stop":
                self._ensure(run_id, aid, State.BLOCKED, reason="main: stop after the Solver")
                self._finish(run_id, "blocked")
                return RunOutcome(run_id, State.BLOCKED, version, review.summary)
            if d.action == "distill":
                break
            nxt = self._revise_round(run_id, aid, adir, rdir, pack, analysis, assignment_text, revisions, vdir)
            revisions += 1
            if nxt is not None:
                review, version, vdir = nxt.review, nxt.version, nxt.vdir

        if self._limit_reason():
            todos.add(
                self.conn,
                todos.NewTodo(todos.Kind.LIMIT, "info", t("todo.limit", reason=self._limit_reason())),
                aid,
                run_id,
            )
        # DISTILLING ------------------------------------------------------------
        self._ensure(run_id, aid, State.REVIEWING)  # distillation follows a review step
        self._step(run_id, aid, State.DISTILLING)
        return self._distill_and_finish(run_id, aid, adir, assignment_text, pack, review, version, vdir)

    def _revise_round(
        self,
        run_id: int,
        aid: int,
        adir: Path,
        rdir: Path,
        pack: loader.Pack,
        analysis: main_role.Analysis,
        assignment_text: str,
        revisions: int,
        vdir: Path | None,
    ) -> SolveRound | None:
        """One revision round on the current version. None when it failed: the
        version the run already had stays (§7)."""
        self._ensure(run_id, aid, State.SOLVING, reason=f"revision {revisions + 1}")
        nxt = self._solve_round(run_id, aid, adir, rdir, pack, analysis, assignment_text, revisions + 2, vdir)
        if nxt.backend_failed or nxt.review.reported is None or nxt.review.final == "BLOCKED":
            record_event(self.conn, "revision_failed", "run", run_id, reason=nxt.failure or "blocked")
            self._step(run_id, aid, State.REVIEWING, reason="revision failed, keeping the version")
            return None
        return nxt

    @staticmethod
    def _facts(analysis: main_role.Analysis, review: StatusReview, vdir: Path | None) -> list[tuple[str, str]]:
        """What Main sees when it judges a step. LINJA's own checks are labelled as such."""
        facts = [
            ("Assignment (Main's analysis)", json.dumps(
                {"summary": analysis.summary, "deliverables": analysis.deliverables,
                 "human_only": analysis.human_only}, ensure_ascii=False)),
            ("LINJA's checks of the Solver's report (reliable)", json.dumps(
                {"final_status": review.final, "reported": review.reported, "problems": review.problems},
                ensure_ascii=False)),
            ("The Solver's own report (claims)", json.dumps(
                {"summary": review.summary, "unfinished": review.unfinished, "needs_user": review.needs_user,
                 "deliverables": review.deliverables}, ensure_ascii=False)[:6000]),
        ]  # fmt: skip
        if vdir is not None:
            facts.append(("Files in the AI version", "\n".join(str(m["path"]) for m in manifest_of(vdir)[:200])))
        return facts

    # ---------------------------------------------------------------- rounds

    def _limit_reason(self) -> str | None:
        tokens = self.usage.input_tokens + self.usage.output_tokens
        if self.max_run_tokens and tokens >= self.max_run_tokens:
            return f"tokens {tokens} >= {self.max_run_tokens}"
        minutes = (time.monotonic() - self._started) / 60
        if self.max_run_minutes and minutes >= self.max_run_minutes:
            return f"minutes {minutes:.0f} >= {self.max_run_minutes}"
        return None

    def _check_limits_before_solving(self) -> None:
        limit = self._limit_reason()
        if limit:
            raise BackendError(f"run limit reached before solving: {limit}")

    def _solve_round(
        self,
        run_id: int,
        aid: int,
        adir: Path,
        rdir: Path,
        pack: loader.Pack,
        analysis: main_role.Analysis,
        assignment_text: str,
        round_no: int,
        base: Path | None,
        previous_report: str = "",
    ) -> SolveRound:
        data = [("Assignment", assignment_text)]
        if previous_report:
            # Continuing (REQUIREMENTS §4.12): ./out/ already holds the previous version.
            data.append(
                (
                    (
                        "Your previous report. ./out/ already contains that version: continue from it, finish what "
                        "is unfinished, apply what the student said, and keep everything that was already good"
                    ),
                    previous_report,
                )
            )
        if analysis.rubric_excerpts:
            criteria = "\n\n".join(q["quote"] for q in analysis.rubric_excerpts)
            data.append(("Grading criteria quoted from course material", criteria))
        student = self.student_context(aid) if self.student_context else ""
        prompt = loader.compile_solver_prompt(pack, data, analysis.extra_instructions, student)
        suffix = "" if round_no == 1 else f"-r{round_no}"
        (rdir / f"final_prompt{suffix}.md").write_text(prompt, encoding="utf-8")  # REQUIREMENTS §4.3

        work = self.scratch_root / self.work_name
        paths.safe_rmtree_within(work, self.scratch_root)
        shutil.copytree(adir / "source", work / "source")
        picked = [int(i) for i in analysis.relevant_materials if str(i).isdigit()]
        self._fetch_library_files(run_id, picked)
        if self.on_materials is not None and picked:
            try:
                self.on_materials(aid, picked)
            except Exception as err:  # noqa: BLE001 - organising is extra; the run goes on
                record_event(self.conn, "learning_request_failed", "run", run_id, error=str(err)[:200])
        # The assignment folder sits inside its course folder (ARCHITECTURE §10).
        materials = copy_materials(adir.parent, analysis.relevant_materials, work / "materials")
        if materials:
            data.append(("Course materials provided under ./materials/", "\n".join(materials)))
            prompt = loader.compile_solver_prompt(pack, data, analysis.extra_instructions, student)
            (rdir / f"final_prompt{suffix}.md").write_text(prompt, encoding="utf-8")
        if base is not None:
            shutil.copytree(base, work / "out")  # revise starting from the previous version
            paths.make_writable(work / "out")  # the version itself is read-only
        else:
            (work / "out").mkdir()
        self.conn.execute("UPDATE run SET rounds = rounds + 1 WHERE id = ?", (run_id,))
        activity = SolverActivity(self.conn, run_id, round_no)
        result = self.solver.run(
            work,
            prompt,
            self.solver_timeout_s,
            rdir if round_no == 1 else rdir / f"round{round_no}",
            on_activity=activity,
        )
        activity.flush()
        self.usage.add(result.usage)
        review = review_status(work)
        if (work / "status.json").is_file():
            shutil.copy2(work / "status.json", rdir / f"status{suffix}.json")
        (rdir / f"review{suffix}.json").write_text(json.dumps(asdict(review), ensure_ascii=False, indent=2), "utf-8")

        version, vdir = None, None
        existing = self.conn.execute(
            "SELECT id, version, path FROM artifact WHERE assignment_id = ? AND origin = 'ai' "
            "ORDER BY version DESC LIMIT 1",
            (aid,),
        ).fetchone()
        accepted = review.reported is not None and review.final != "BLOCKED"
        if existing is not None and (not accepted or not any((work / "out").iterdir())):
            # A round that is not accepted never touches the one AI version (REQUIREMENTS §4.7).
            version, vdir = int(existing["version"]), Path(existing["path"])
        elif existing is not None:
            version, vdir = int(existing["version"]), Path(existing["path"])
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            paths.replace_contents(
                vdir,
                work / "out",
                adir / ".linja" / "history" / f"{stamp}-run{run_id}-r{round_no}",
                ignore_tools,
            )
            paths.make_read_only(vdir)
            self.conn.execute(
                "UPDATE artifact SET run_id = ?, manifest_json = ?, created_at = ? WHERE id = ?",
                (run_id, json.dumps(manifest_of(vdir)), utcnow(), existing["id"]),
            )
        elif any((work / "out").iterdir()):
            version, vdir = paths.next_version_dir(adir, "ai")
            shutil.copytree(work / "out", vdir, ignore=ignore_tools)
            paths.make_read_only(vdir)  # REQUIREMENTS §4.9.1: edited only by LINJA's next round
            self.conn.execute(
                "INSERT INTO artifact (assignment_id, run_id, origin, version, path, manifest_json, created_at) "
                "VALUES (?, ?, 'ai', ?, ?, ?, ?)",
                (aid, run_id, version, str(vdir), json.dumps(manifest_of(vdir)), utcnow()),
            )
        died = result.timed_out or (result.exit_code or 0) != 0
        failure = ""
        if died:
            failure = "timeout" if result.timed_out else f"exit {result.exit_code}"
            if result.error:
                failure += f": {result.error}"
        if result.timed_out and review.reported is not None:
            review.problems.append(f"timed out after {self.solver_timeout_s}s")
            if review.final == "DONE":
                review.final = "PARTIAL"
        self._progress(
            aid,
            run_id,
            "solved",
            round=round_no,
            status=review.final,
            summary=review.summary,
            left=[str(u.get("item")) for u in review.unfinished + review.needs_user if isinstance(u, dict)],
            problems=review.problems[:3],
            failure=failure,
        )
        return SolveRound(review, version, vdir, died and review.reported is None, failure)

    def _compile_distill(
        self,
        run_id: int,
        aid: int,
        adir: Path,
        assignment_text: str,
        pack: loader.Pack,
        review: StatusReview,
        vdir: Path | None,
    ) -> str:
        """Everything the Coach needs to teach this assignment well, in budgeted sections
        (owner, 2026-11-17: distillation needs substance). Archived with the run."""
        from linja.brief import attachment_documents
        from linja.packs.compiler import PromptCompiler

        rdir = adir / ".linja" / "runs" / str(run_id)
        language = language_name(default_language())
        pc = PromptCompiler(coach_role.distill_task(language, pack.distill))
        pc.add_data("Assignment", assignment_text, 20_000)
        for name, text in attachment_documents(adir):
            pc.add_data(f"Assignment instructions: {name}", text, 30_000)
        analysis_file = rdir / "analysis.json"
        if analysis_file.is_file():
            analysis = json.loads(analysis_file.read_text(encoding="utf-8"))
            rubric = "\n\n".join(q.get("quote", "") for q in analysis.get("rubric_excerpts", []))
            pc.add_data("Grading criteria quoted from the course", rubric, 10_000)
            relevant = [str(i) for i in analysis.get("relevant_materials", [])]
            course_dir = adir.parent
            by_id = {str(e["id"]): e for e in read_index(course_dir)}
            for fid in relevant:
                e = by_id.get(fid)
                if e is not None:
                    pc.add_data(f"Course material: {e['title']}", text_of(course_dir, int(fid)), 25_000)
        status_text = json.dumps(
            {"status": review.final, "summary": review.summary, "unfinished": review.unfinished}, ensure_ascii=False
        )
        pc.add_data("Solver report", status_text, 5_000)
        if vdir is not None:
            for title, text in deliverable_sections(vdir, budget=120_000):
                pc.add_data(title, text, 60_000)
        course_id = self.conn.execute("SELECT course_id FROM assignment WHERE id = ?", (aid,)).fetchone()[0]
        points = self.conn.execute(
            "SELECT chapter, title, body FROM knowledge_point WHERE course_id = ? ORDER BY importance DESC LIMIT 40",
            (course_id,),
        ).fetchall()
        if points:
            pc.add_data(
                "Course knowledge points (from the course knowledge base)",
                "\n\n".join(f"### {p['chapter']} / {p['title']}\n{p['body']}" for p in points),
                30_000,
            )
        return pc.archive(rdir / "distill_prompt.md")

    def _distill_and_finish(
        self,
        run_id: int,
        aid: int,
        adir: Path,
        assignment_text: str,
        pack: loader.Pack,
        review: StatusReview,
        version: int | None,
        vdir: Path | None,
    ) -> RunOutcome:
        try:
            prompt = self._compile_distill(run_id, aid, adir, assignment_text, pack, review, vdir)
            text, usage = coach_role.distill(self.coach, prompt)
            self.usage.add(usage)
            learn = adir / "learn"
            learn.mkdir(exist_ok=True)
            study = paths.unique_path(learn / f"study-v{version or 0}.md")
            study.write_text(text, encoding="utf-8")
            if self.on_distilled is not None:
                self.on_distilled(aid, study)
        except Exception as err:
            # The assignment must not show as failed because its study notes could not be
            # written (owner, 2026-11-26: never leave the student in an error that is not real).
            log.exception("study notes for assignment %s", aid)
            record_event(self.conn, "distill_failed", "run", run_id, error=f"{type(err).__name__}: {err}"[:300])

        final_state = State.READY if review.final == "DONE" else State.READY_PARTIAL
        self._step(run_id, aid, final_state)
        self._finish(run_id, "done" if final_state is State.READY else "partial")
        return RunOutcome(run_id, final_state, version, review.summary)

    def _packed(self, aid: int) -> list[str]:
        """Archives to hand in that the latest AI version holds: made before the student's statement,
        they lack it (tool caches inside are not counted)."""
        row = self.conn.execute(
            "SELECT manifest_json FROM artifact WHERE assignment_id = ? AND origin = 'ai' "
            "ORDER BY version DESC LIMIT 1",
            (aid,),
        ).fetchone()
        if row is None:
            return []
        out = []
        for m in json.loads(row["manifest_json"] or "[]"):
            path = str(m.get("path") or "")
            parts = path.replace("\\", "/").split("/")
            if path.lower().endswith(PACKAGES) and not any(
                p.startswith(("_", ".")) or "cache" in p for p in parts[:-1]
            ):
                out.append(path)
        return out[:5]

    def _finalize_todos(
        self,
        run_id: int,
        aid: int,
        analysis: main_role.Analysis,
        review: StatusReview | None,
        blocked_reason: str | None = None,
    ) -> None:
        new: list[todos.NewTodo] = []
        if blocked_reason is not None:
            new.append(todos.NewTodo(todos.Kind.BLOCKED, "blocking", t("todo.blocked", reason=blocked_reason)))
        for h in analysis.human_only:
            new.append(todos.NewTodo(todos.Kind.HUMAN_ONLY, "blocking", t("todo.human_only", **h)))
        if review is not None:
            for u in review.unfinished:
                new.append(todos.NewTodo(todos.Kind.SOLVER_UNFINISHED, "blocking", t("todo.unfinished", **u)))
            for n in review.needs_user:
                new.append(todos.NewTodo(todos.Kind.NEEDS_USER, "blocking", t("todo.needs_user", **n)))
            for p in review.problems:
                new.append(todos.NewTodo(todos.Kind.SOLVER_UNFINISHED, "blocking", t("todo.recheck_failed", problem=p)))
        if analysis.statement_required:
            # Blocks submission until the student's own statement is in (REQUIREMENTS §4.5).
            new.append(todos.NewTodo(todos.Kind.AI_STATEMENT, "blocking", t("todo.ai_statement")))
            packed = self._packed(aid)
            if packed:
                new.append(
                    todos.NewTodo(
                        todos.Kind.AI_STATEMENT, "blocking", t("todo.ai_statement_packed", files=", ".join(packed))
                    )
                )
        for q in analysis.ai_policy_excerpts:
            # Verbatim, attributed, no judgement (REQUIREMENTS §4.5).
            new.append(todos.NewTodo(todos.Kind.AI_POLICY, "info", t("todo.ai_policy"), q["quote"], q["source"]))
        # Replace all earlier run TODOs: previous runs and earlier rounds of this run.
        todos.supersede_all_run_todos(self.conn, aid)
        for item in new:
            todos.add(self.conn, item, aid, run_id)
        todos.write_todo_md(self.conn, aid)
