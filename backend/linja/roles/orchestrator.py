"""One Run: analyze -> solve -> (review: M2) -> distill -> finalize (ARCHITECTURE §5, §7).

State transitions happen only here, through ``states.transition``. A run never
reports success it did not verify (AGENTS.md rule 4), never lowers the bar to
"succeed" (rule 5), and never submits anything (rule 2).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Self

from linja.backends import BackendError, ChatBackend, SolverBackend, Usage
from linja.core import todos
from linja.core.db import record_event, utcnow
from linja.core.states import IN_PROGRESS, State, transition
from linja.i18n import t
from linja.packs import loader
from linja.roles import main as main_role
from linja.roles.solver import StatusReview, review_status
from linja.workspace import paths
from linja.workspace.extract import extract_text

MATERIAL_BUDGET_CHARS = 60_000
# Package-manager and interpreter caches an agent may leave in out/. They are not
# deliverables and can be hundreds of MB (M1: a 459 MB uv cache), so versions skip them.
TOOL_CACHE_DIRS = (
    ".uv-cache",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".mypy_cache",
    ".ruff_cache",
)
DELIVERABLE_BUDGET_CHARS = 30_000
TEXT_DELIVERABLE_SUFFIXES = {".md", ".txt", ".py", ".tex", ".java", ".c", ".cpp", ".js", ".ts", ".ipynb", ".csv"}


class RunLockError(Exception):
    pass


@dataclass
class RunOutcome:
    run_id: int
    state: State
    version: int | None = None
    message: str = ""


class RunLock:
    """One run at a time per data directory, across processes. Because the lock is
    exclusive, any run still marked 'running' when it is acquired was interrupted."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "run.lock"

    def __enter__(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as err:
            raise RunLockError(str(self.path)) from err
        with os.fdopen(fd, "w") as f:
            f.write(str(os.getpid()))
        return self

    def __exit__(self, *exc: object) -> None:
        self.path.unlink(missing_ok=True)


def recover_interrupted(conn: sqlite3.Connection) -> int:
    """ARCHITECTURE §5: interrupted runs are marked failed and announced, never lost."""
    rows = conn.execute("SELECT id, assignment_id FROM run WHERE status = 'running'").fetchall()
    for r in rows:
        conn.execute(
            "UPDATE run SET status = 'failed', error = 'interrupted', finished_at = ? WHERE id = ?", (utcnow(), r["id"])
        )
        state = conn.execute("SELECT state FROM assignment WHERE id = ?", (r["assignment_id"],)).fetchone()["state"]
        if State(state) in IN_PROGRESS:
            transition(conn, r["assignment_id"], State.FAILED, reason="interrupted")
        record_event(conn, "run_interrupted", "run", r["id"])
    return len(rows)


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
    mdir = cdir / "materials"
    if mdir.is_dir():
        for f in sorted(mdir.iterdir()):
            if f.name == "index.json" or not f.is_file():
                continue
            ex = extract_text(f)
            if ex.text.strip():
                sections.append((f"Course file: {f.name}", ex.text))
    return _bounded(sections, MATERIAL_BUDGET_CHARS)


def _manifest(vdir: Path) -> list[dict[str, object]]:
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


def _deliverable_sections(vdir: Path) -> list[tuple[str, str]]:
    sections = []
    for p in sorted(vdir.rglob("*")):
        if p.is_file() and p.suffix.lower() in TEXT_DELIVERABLE_SUFFIXES:
            sections.append((f"Deliverable: {p.relative_to(vdir).as_posix()}", p.read_text("utf-8", errors="replace")))
    return _bounded(sections, DELIVERABLE_BUDGET_CHARS)


# (file reference: id or API URL, destination dir) -> saved path. Raises on failure.
FileFetcher = Callable[[str, Path], Path]


def _name_key(name: str) -> str:
    return name.strip().casefold()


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
    ) -> None:
        self.conn = conn
        self.chat = chat
        self.solver = solver
        self.packs_dir = packs_dir
        self.scratch_root = scratch_root
        self.solver_timeout_s = solver_timeout_s
        self.fetch_file = fetch_file
        self.usage = Usage()

    # ------------------------------------------------------------------ helpers

    def _step(self, run_id: int, aid: int, to: State, reason: str = "") -> None:
        transition(self.conn, aid, to, reason)
        self.conn.execute("UPDATE run SET step = ? WHERE id = ?", (to, run_id))

    def _finish(self, run_id: int, status: str, error: str | None = None) -> None:
        self.conn.execute(
            "UPDATE run SET status = ?, error = ?, usage_json = ?, finished_at = ? WHERE id = ?",
            (status, error, json.dumps(asdict(self.usage)), utcnow(), run_id),
        )
        record_event(self.conn, "run_finished", "run", run_id, status=status, usage=asdict(self.usage))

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
        for name in missing:
            if _name_key(Path(name).name) in inside:
                continue  # shipped inside a downloaded archive
            todos.add(
                self.conn,
                todos.NewTodo(todos.Kind.ATTACHMENT_MISSING, "blocking", t("todo.attachment_missing", name=name)),
                aid,
                dedupe=True,
            )
        return fetched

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

    def run(self, assignment_id: int, fresh: bool = False) -> RunOutcome:
        a = self.conn.execute(
            "SELECT a.*, c.dir AS course_dir, c.code AS course_code FROM assignment a "
            "JOIN course c ON c.id = a.course_id WHERE a.id = ?",
            (assignment_id,),
        ).fetchone()
        if a is None:
            raise ValueError(f"assignment {assignment_id} not found")
        prev = None if fresh else self.resumable(assignment_id)
        transition(self.conn, assignment_id, State.QUEUED, reason="user started")
        cur = self.conn.execute(
            "INSERT INTO run (assignment_id, status, step, backend, model, started_at) "
            "VALUES (?, 'running', ?, ?, ?, ?)",
            (assignment_id, State.QUEUED, self.solver.name, self.solver.model, utcnow()),
        )
        run_id = int(cur.lastrowid or 0)
        record_event(self.conn, "run_started", "run", run_id, assignment_id=assignment_id)
        adir = Path(a["dir"])
        rdir = adir / ".linja" / "runs" / str(run_id)
        rdir.mkdir(parents=True, exist_ok=True)
        try:
            if prev is not None:
                return self._resume(run_id, a, adir, rdir, prev)
            return self._run(run_id, a, adir, rdir)
        except (BackendError, loader.PackError, OSError) as err:
            # LINJA's own failure, distinct from "the assignment cannot be done".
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
        analysis = main_role.analyze(self.chat, self._analysis_sections(a, adir, assignment_text))
        self.usage.add(analysis.usage)
        # Named-but-unlinked course files are fetched before deciding whether work can
        # start; if that brings in new material, Main judges again once (§6).
        fetched = self._fetch_referenced(run_id, aid, adir, Path(a["course_dir"]), analysis.referenced_files)
        if fetched and not analysis.can_start:
            (rdir / "analysis-initial.json").write_text(
                json.dumps(asdict(analysis), ensure_ascii=False, indent=2), "utf-8"
            )
            analysis = main_role.analyze(self.chat, self._analysis_sections(a, adir, assignment_text))
            self.usage.add(analysis.usage)
        (rdir / "analysis.json").write_text(json.dumps(asdict(analysis), ensure_ascii=False, indent=2), "utf-8")
        if analysis.rejected_quotes:
            record_event(self.conn, "quotes_rejected", "run", run_id, count=len(analysis.rejected_quotes))
        self.conn.execute("UPDATE run SET category = ? WHERE id = ?", (analysis.category, run_id))

        if not analysis.can_start:
            self._step(run_id, aid, State.BLOCKED, reason="main: cannot start")
            self._finalize_todos(run_id, aid, analysis, None, blocked_reason=analysis.cannot_start_reason)
            self._finish(run_id, "blocked")
            return RunOutcome(run_id, State.BLOCKED, message=analysis.cannot_start_reason)

        pack = self._choose_pack(analysis.category)
        self.conn.execute("UPDATE run SET pack_id = ?, pack_version = ? WHERE id = ?", (pack.id, pack.version, run_id))

        # SOLVING --------------------------------------------------------------
        self._step(run_id, aid, State.SOLVING)
        data = [("Assignment", assignment_text)]
        if analysis.rubric_excerpts:
            data.append(
                (
                    "Grading criteria quoted from course material",
                    "\n\n".join(q["quote"] for q in analysis.rubric_excerpts),
                )
            )
        prompt = loader.compile_solver_prompt(pack, data, analysis.extra_instructions)
        (rdir / "final_prompt.md").write_text(prompt, encoding="utf-8")  # REQUIREMENTS §4.3: archive every prompt

        work = self.scratch_root / "solver"
        paths.safe_rmtree_within(work, self.scratch_root)
        shutil.copytree(adir / "source", work / "source")
        (work / "out").mkdir()
        self.conn.execute("UPDATE run SET rounds = rounds + 1 WHERE id = ?", (run_id,))
        result = self.solver.run(work, prompt, self.solver_timeout_s, rdir)
        self.usage.add(result.usage)
        review = review_status(work)
        if (work / "status.json").is_file():
            shutil.copy2(work / "status.json", rdir / "status.json")
        (rdir / "review.json").write_text(json.dumps(asdict(review), ensure_ascii=False, indent=2), "utf-8")

        version, vdir = None, None
        if any((work / "out").iterdir()):
            version, vdir = paths.next_version_dir(adir, "ai")
            shutil.copytree(work / "out", vdir, ignore=shutil.ignore_patterns(*TOOL_CACHE_DIRS))
            self.conn.execute(
                "INSERT INTO artifact (assignment_id, run_id, origin, version, path, manifest_json, created_at) "
                "VALUES (?, ?, 'ai', ?, ?, ?, ?)",
                (aid, run_id, version, str(vdir), json.dumps(_manifest(vdir)), utcnow()),
            )

        if review.reported is None and (result.timed_out or (result.exit_code or 0) != 0):
            # No status and the backend died or hit the limit: LINJA failed, not the assignment.
            reason = "timeout" if result.timed_out else f"exit {result.exit_code}"
            if result.error:
                reason += f": {result.error}"
            raise BackendError(f"solver produced no status ({reason})")
        if result.timed_out:
            review.problems.append(f"timed out after {self.solver_timeout_s}s")
            if review.final == "DONE":
                review.final = "PARTIAL"

        if review.final == "BLOCKED":
            self._step(run_id, aid, State.BLOCKED, reason="solver: blocked")
            self._finalize_todos(
                run_id, aid, analysis, review, blocked_reason=review.summary or "; ".join(review.problems)
            )
            self._finish(run_id, "blocked")
            return RunOutcome(run_id, State.BLOCKED, version, review.summary)

        # Record what the student must do now, so a later failure (e.g. in
        # distillation) cannot lose it.
        self._finalize_todos(run_id, aid, analysis, review)

        # REVIEWING (Teacher arrives in M2) -------------------------------------
        self._step(run_id, aid, State.REVIEWING)
        record_event(self.conn, "review_skipped", "run", run_id, reason="teacher not implemented before M2")

        # DISTILLING ------------------------------------------------------------
        self._step(run_id, aid, State.DISTILLING)
        return self._distill_and_finish(run_id, aid, adir, assignment_text, pack, review, version, vdir)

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
        status_text = json.dumps(
            {"status": review.final, "summary": review.summary, "unfinished": review.unfinished}, ensure_ascii=False
        )
        distill_sections = [("Assignment", assignment_text), ("Solver report", status_text)]
        if vdir is not None:
            distill_sections += _deliverable_sections(vdir)
        text, usage = main_role.distill(self.chat, distill_sections, pack.distill, t("ai.output_language"))
        self.usage.add(usage)
        learn = adir / "learn"
        learn.mkdir(exist_ok=True)
        (paths.unique_path(learn / f"study-v{version or 0}.md")).write_text(text, encoding="utf-8")

        final_state = State.READY if review.final == "DONE" else State.READY_PARTIAL
        self._step(run_id, aid, final_state)
        self._finish(run_id, "done" if final_state is State.READY else "partial")
        return RunOutcome(run_id, final_state, version, review.summary)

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
        for q in analysis.ai_policy_excerpts:
            # Verbatim, attributed, no judgement and no drafted declaration (REQUIREMENTS §4.5).
            new.append(todos.NewTodo(todos.Kind.AI_POLICY, "info", t("todo.ai_policy"), q["quote"], q["source"]))
        for item in new:
            todos.add(self.conn, item, aid, run_id)
        todos.supersede_run_todos(self.conn, aid, run_id)
        todos.write_todo_md(self.conn, aid)
