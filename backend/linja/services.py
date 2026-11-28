"""Business operations shared by the CLI and the HTTP API (ARCHITECTURE §1: the
backend is the only source of truth; clients hold no business logic).

Everything here takes plain arguments and returns plain dicts or dataclasses, so
the API layer is a thin translation to HTTP and the CLI a thin translation to text.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from linja import assignment_sort, canvas_session, phone, prompts, updates, usage
from linja.backends.cli_codex import CodexBackend
from linja.core import activity, db, todos
from linja.core.states import STARTABLE, State
from linja.i18n import default_language, language_name, relocalize, set_default_language, set_language, t
from linja.learning import translate
from linja.packs import loader
from linja.roles import main as main_role
from linja.roles.orchestrator import Orchestrator, RunOutcome, recover_interrupted
from linja.scheduler.sync import LibraryOptions, Progress, SyncAuthError, SyncReport, sync_all
from linja.settings import config as cfgmod
from linja.settings import secrets
from linja.sources import local
from linja.sources.canvas_api import CanvasClient, origin_of
from linja.workspace import filemanager, term

log = logging.getLogger(__name__)


class NotConfigured(Exception):
    """Canvas URL or credentials missing; the message says which."""


class NotFound(Exception):
    pass


class Conflict(Exception):
    """The request is valid but not in the current state (e.g. start while running)."""


@dataclass
class Context:
    """Process-wide dependencies. Factories are injectable so tests use fakes."""

    data_dir: Path
    load_config: Callable[[], cfgmod.Config] = cfgmod.load
    save_config: Callable[[cfgmod.Config], Path] = cfgmod.save
    canvas_factory: Callable[[cfgmod.Config], CanvasClient | None] | None = None
    backend_factory: Callable[[cfgmod.Config, Path], Any] | None = None
    # No real submission target yet (ARCHITECTURE §12); tests inject a fake.
    target_factory: Callable[[], Any] | None = None
    # Builds a client from a candidate secret to validate it before storing (tests inject a fake).
    client_factory: Callable[[str, str, str], Any] = CanvasClient
    # Detects installed AI backends; tests inject a fake (no subprocess).
    detect_backends: Callable[[], list[dict[str, Any]]] | None = None
    # Reads the GPT plan's windows (usage.py); None in tests: no subprocess.
    read_windows: Callable[[], usage.Windows] | None = None
    # Opens the system file manager; tests replace it (no windows pop up during tests).
    reveal: Callable[[Path], None] | None = None
    local_clients: frozenset[str] = frozenset()  # extra hosts treated as local (tests)
    run_inline: bool = False  # tests run background work synchronously
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def scratch(self) -> Path:
        # Large and temporary: lives next to the course files, not in the (system-drive)
        # data directory (REQUIREMENTS §4.7, ARCHITECTURE §10).
        return self.load_config().workspace_path / ".linja-scratch"

    def connect(self) -> sqlite3.Connection:
        return db.connect(self.data_dir / "linja.db")

    def packs_dir(self, cfg: cfgmod.Config) -> Path:
        return Path(cfg.packs_dir).expanduser() if cfg.packs_dir else loader.default_packs_dir()

    def canvas(self, cfg: cfgmod.Config) -> CanvasClient | None:
        if self.canvas_factory is not None:
            return self.canvas_factory(cfg)
        if not cfg.canvas.base_url:
            return None
        host = origin_of(cfg.canvas.base_url).removeprefix("https://")
        secret = secrets.get(secrets.canvas_secret_name(host, cfg.canvas.auth))
        if not secret:
            return None
        name = secrets.canvas_secret_name(host, cfg.canvas.auth)

        def renewed(old: str, new: str) -> None:
            try:
                secrets.replace(name, old, new)
            except secrets.SecretError:
                log.warning("the renewed Canvas session could not be kept")  # the old one works for now

        return CanvasClient(cfg.canvas.base_url, cfg.canvas.auth, secret, on_renewed=renewed)

    def submission_target(self) -> Any:
        return self.target_factory() if self.target_factory is not None else None

    def backend(
        self,
        cfg: cfgmod.Config,
        role: str | None = None,
        gate: bool = True,
        search: bool = True,
        timeout_s: int | None = None,
    ) -> Any:
        """The AI backend for a role (REQUIREMENTS §7: roles may use different models),
        counted (ARCHITECTURE 8.1). ``gate`` False: work that was let in already (a run, a
        learning batch) is not cut off half-way by the student's limits."""
        kind, model = cfg.backend.for_role(role or "")
        if kind == "codex" and model is None:
            model = usage.codex_default_model()

        def check() -> str | None:
            conn = self.connect()
            try:
                return usage.blocked(conn, cfg, "ask")
            finally:
                conn.close()

        return usage.Metered(
            self._raw_backend(cfg, role, search, timeout_s),
            self.connect,
            role or "main",
            kind,
            model,
            check if gate else None,
        )

    def _raw_backend(
        self, cfg: cfgmod.Config, role: str | None, search: bool = True, timeout_s: int | None = None
    ) -> Any:
        """``timeout_s``: a shorter limit for a conversation (the pet), where waiting minutes is worse
        than a clear "not now"."""
        """``search``: the Searcher searches the web where its backend can; False asks it without."""
        searching = search and role == "searcher"
        if self.backend_factory is not None:
            return self.backend_factory(cfg, self.scratch)
        kind, model = cfg.backend.for_role(role or "")
        effort = cfg.backend.effort_for(role or "")
        if kind in cfgmod.API_KINDS:
            api = api_backend(cfg, kind, model, search=searching, effort=effort)
            if timeout_s:
                api.timeout_s = timeout_s
            return api
        if kind != "codex":
            raise ValueError(f"backend '{kind}' is not available")
        from linja import ai_models

        if not model:
            # Not the Codex default when this account refused it: the fastest model known to work.
            model = ai_models.preferred_codex(self.data_dir, usage.codex_default_model())
        return CodexBackend(
            self.scratch,
            model,
            timeout_s or cfg.backend.chat_timeout_s,
            search=searching,
            effort=effort,
            known=_CodexKnowledge(self.data_dir),
        )


class _CodexKnowledge:
    """What calls learn about Codex models, kept in the data folder (ai_models.py)."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir

    def good(self) -> list[str]:
        from linja import ai_models

        rows = ai_models.load(self.data_dir).get("codex", {}).get("models", [])
        ok = sorted((m for m in rows if m.get("ok")), key=lambda m: float(m.get("seconds") or 999))
        return [str(m["id"]) for m in ok]

    def bad(self) -> set[str]:
        from linja import ai_models

        return ai_models.refused_codex(self.data_dir)

    def note(self, model: str, ok: bool, error: str) -> None:
        from linja import ai_models

        try:
            ai_models.note(self.data_dir, "codex", model, ok, error)
        except OSError:
            log.warning("could not keep what was learned about %s", model)


def ai_ready(ctx: Context, role: str = "main") -> bool:
    """A quick look, no call: the AI this role uses is there (Codex found, a key stored, or an
    address for a model of one's own). Used to tell the student at once what is missing."""
    if ctx.backend_factory is not None:
        return True
    cfg = ctx.load_config()
    kind, _ = cfg.backend.for_role(role)
    if kind == "codex":
        from linja.backends.cli_codex import find_codex

        return find_codex() is not None
    provider = cfg.backend.api.get(kind)
    if kind in cfgmod.KEY_OPTIONAL:
        return bool(provider and provider.base_url)
    try:
        return secrets.get(api_key_name(kind)) is not None
    except secrets.SecretError:
        return False


def api_key_name(kind: str) -> str:
    return f"ai:{kind}"


def api_backend(cfg: cfgmod.Config, kind: str, model: str | None = None, search: bool = False, effort: str = "") -> Any:
    """DeepSeek, Doubao or another OpenAI-compatible API (docs/spikes/openai-compat.local.md).
    The key is read from the keychain when a call is made."""
    from linja.backends.openai_compat import OpenAICompatBackend, Provider

    p = cfg.backend.api.get(kind) or cfgmod.ApiProvider()
    if not p.base_url:
        raise ValueError(f"no address set for {kind}")
    chosen = model or p.model or cfgmod.recommended_model(kind)
    provider = Provider(
        kind, p.base_url, chosen, p.max_tokens, p.json_mode, p.token_param, p.search, kind in cfgmod.KEY_OPTIONAL
    )
    return OpenAICompatBackend(
        provider,
        lambda: secrets.get(api_key_name(kind)),
        chosen,
        cfg.backend.chat_timeout_s,
        search=search,
        effort=effort,
    )


def default_context() -> Context:
    return Context(cfgmod.data_dir(), read_windows=usage.read_codex_windows)


# ------------------------------------------------------------------- reading


def _row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(r) if r is not None else None


def list_assignments(
    conn: sqlite3.Connection, course_external_id: str | None = None, include_inactive: bool = False
) -> list[dict[str, Any]]:
    """By default only assignments still worth handling (REQUIREMENTS §4.6.1)."""
    sql = (
        "SELECT a.id, a.title, a.due_at, a.lock_at, a.state, a.source, a.submission_types, "
        "a.submission_state, a.submitted_at, a.missing, a.excused, a.hidden, a.sort_json, "
        "c.code AS course_code, c.id AS course_id, "
        "(SELECT COUNT(*) FROM todo t WHERE t.assignment_id = a.id AND t.status = 'open' AND t.level = 'blocking') "
        "AS blocking_todos FROM assignment a JOIN course c ON c.id = a.course_id WHERE 1 = 1"
    )
    params: tuple[str, ...] = ()
    if course_external_id:
        sql += " AND c.external_id = ?"
        params = (course_external_id,)
    if not include_inactive:
        sql += f" AND {activity.active_sql('a')}"
        params = (*params, activity.now_iso())
    sql += " ORDER BY a.due_at IS NULL, a.due_at"
    rows = []
    for r in conn.execute(sql, params):
        d = dict(r)
        # REQUIREMENTS §4.6.2: what Main says it really is, and a due date its text gives.
        sort = assignment_sort.verdict(r)
        d.pop("sort_json")
        d["sort"] = sort
        stated = sort.get("due") if sort else ""
        d["stated_due"] = stated or None
        # REQUIREMENTS §4.6.1: what it is now, and why it is not shown when it is not.
        d["status"] = activity.status({**dict(r), "due_at": r["due_at"] or (_utc_of_local(stated) if stated else None)})
        d["active"] = d["status"] in activity.ACTIVE
        for k in ("lock_at", "submission_types", "submission_state", "excused"):
            d.pop(k)
        d["missing"], d["hidden"] = bool(d["missing"]) or d["status"] == "missing", bool(d["hidden"])
        rows.append(d)
    return rows


def _utc_of_local(stamp: str) -> str | None:
    """Main's "YYYY-MM-DDTHH:MM" in this computer's local time, as stored UTC."""
    try:
        local = datetime.strptime(stamp[:16], "%Y-%m-%dT%H:%M").astimezone()
    except ValueError:
        return None
    return local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sort_assignments(ctx: Context) -> None:
    """After a sync, Main sorts the new and changed Canvas entries in the background."""
    from linja import usage
    from linja.i18n import t

    def work(conn: sqlite3.Connection) -> None:
        if not assignment_sort.unsorted(conn, 1):
            return
        cfg = ctx.load_config()
        if usage.blocked(conn, cfg, "background", "main") is not None:
            return  # tried again after the next sync
        try:
            assignment_sort.sort_all(conn, ctx.backend(cfg, "main"), t("ai.output_language"))
        except Exception as err:  # noqa: BLE001 - unsorted entries show as Canvas lists them
            log.info("could not sort assignments: %s", err)

    _once(ctx, "sort-assignments", work)


def hide_assignment(conn: sqlite3.Connection, aid: int, hidden: bool) -> dict[str, Any]:
    """The student's "do not show this assignment" (REQUIREMENTS §4.6.1); undone from "More"."""
    if conn.execute("SELECT 1 FROM assignment WHERE id = ?", (aid,)).fetchone() is None:
        raise NotFound(f"assignment {aid}")
    conn.execute("UPDATE assignment SET hidden = ? WHERE id = ?", (int(hidden), aid))
    db.record_event(conn, "assignment_changed", "assignment", aid, hidden=hidden)
    return {"id": aid, "hidden": hidden}


def assignment_detail(conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    a = conn.execute(
        "SELECT a.*, c.code AS course_code, c.name AS course_name FROM assignment a "
        "JOIN course c ON c.id = a.course_id WHERE a.id = ?",
        (aid,),
    ).fetchone()
    if a is None:
        raise NotFound(f"assignment {aid}")
    detail = dict(a)
    detail.pop("description_html", None)  # clients read the archived source files instead
    detail["submission_types"] = json.loads(a["submission_types"] or "[]")
    detail["versions"] = [
        dict(r)
        for r in conn.execute(
            "SELECT id, run_id, origin, version, path, is_candidate, created_at FROM artifact "
            "WHERE assignment_id = ? ORDER BY id",
            (aid,),
        )
    ]
    detail["runs"] = [
        dict(r)
        for r in conn.execute(
            "SELECT id, status, step, category, pack_id, pack_version, rounds, error, started_at, finished_at "
            "FROM run WHERE assignment_id = ? ORDER BY id",
            (aid,),
        )
    ]
    detail["todos"] = [todos.shown(r) for r in todos.open_todos(conn, aid)]
    detail["status"] = activity.status(a)
    detail["active"] = detail["status"] in activity.ACTIVE
    detail["can_start"] = State(a["state"]) in STARTABLE and (detail["active"] or detail["status"] == "not_work")
    last = conn.execute(
        "SELECT id, status, trigger, updated_at FROM submission WHERE assignment_id = ? ORDER BY id DESC LIMIT 1",
        (aid,),
    ).fetchone()
    detail["submission"] = dict(last) if last else None
    detail["fallback"] = fallback_info(conn, "assignment", aid)
    return detail


def list_todos(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [todos.shown(r) for r in todos.open_todos(conn, active_only=True)]


def resolve_todo(conn: sqlite3.Connection, todo_id: int) -> None:
    row = conn.execute("SELECT assignment_id, status FROM todo WHERE id = ?", (todo_id,)).fetchone()
    if row is None:
        raise NotFound(f"todo {todo_id}")
    if not todos.resolve(conn, todo_id):
        raise Conflict(f"todo {todo_id} is {row['status']}")
    if row["assignment_id"] is not None:
        todos.write_todo_md(conn, row["assignment_id"])


def today(conn: sqlite3.Connection, now: datetime | None = None, days: int = 7) -> dict[str, Any]:
    """DESIGN.md 'Today': what needs me, what is due soon, what did the AI finish."""
    now = now or datetime.now(UTC)
    horizon = (now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_s = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    since = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    needs_you = [todos.shown(r) for r in todos.open_todos(conn, active_only=True) if r["level"] == "blocking"]
    due_soon = [
        dict(r)
        for r in conn.execute(
            "SELECT a.id, a.title, a.due_at, a.state, c.code AS course_code FROM assignment a "
            "JOIN course c ON c.id = a.course_id WHERE a.due_at IS NOT NULL AND a.due_at >= ? AND a.due_at <= ? "
            "AND a.state NOT IN ('READY') ORDER BY a.due_at",
            (now_s, horizon),
        )
    ]
    finished = [
        dict(r)
        for r in conn.execute(
            "SELECT r.id AS run_id, r.status, r.finished_at, a.id AS assignment_id, a.title, c.code AS course_code "
            "FROM run r JOIN assignment a ON a.id = r.assignment_id JOIN course c ON c.id = a.course_id "
            "WHERE r.finished_at >= ? AND r.status IN ('done', 'partial', 'blocked') ORDER BY r.finished_at DESC",
            (since,),
        )
    ]
    return {"needs_you": needs_you, "due_soon": due_soon, "recently_finished": finished}


# ------------------------------------------------------------------- actions


_SYNC_LOCK = threading.Lock()
SYNC_LOCK_STALE = timedelta(hours=2)


class SyncBusy(Conflict):
    """Another sync is running (REQUIREMENTS §4.9.1: one at a time, no double downloads)."""


def sync(ctx: Context, conn: sqlite3.Connection, courses: set[str] | None = None) -> SyncReport:
    """One sync at a time: in this process (lock) and across processes (lock file).
    Concurrent syncs used to download the same attachments several times."""
    if not _SYNC_LOCK.acquire(blocking=False):
        raise SyncBusy("a sync is already running")
    lock = ctx.data_dir / "sync.lock"
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            age = datetime.now(UTC) - datetime.fromtimestamp(lock.stat().st_mtime, UTC)
            if age < SYNC_LOCK_STALE:
                raise SyncBusy("a sync is already running") from None
            lock.unlink(missing_ok=True)  # left behind by a crashed process
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w") as f:
            f.write(str(os.getpid()))
        try:
            return _sync_locked(ctx, conn, courses)
        finally:
            lock.unlink(missing_ok=True)
    finally:
        _SYNC_LOCK.release()


def sync_running() -> bool:
    return _SYNC_LOCK.locked()


# The sync of this process: where it is, and how the last one ended. Not in the database:
# only the page that started it asks.
_PROGRESS = Progress()
_LAST_SYNC: dict[str, Any] = {}


def downloads_agreed(conn: sqlite3.Connection, cfg: cfgmod.Config) -> bool:
    """Whether LINJA may fetch course material by itself (REQUIREMENTS §8.3). Someone who
    already has courses started a sync with an earlier version."""
    return cfg.downloads_agreed or conn.execute("SELECT 1 FROM course WHERE source = 'canvas'").fetchone() is not None


def _is_fixed_drive(anchor: str) -> bool:
    import ctypes

    drive_fixed = 3  # GetDriveTypeW: DRIVE_FIXED
    return bool(ctypes.WinDLL("kernel32").GetDriveTypeW(ctypes.c_wchar_p(anchor)) == drive_fixed)


def storage_choices() -> list[dict[str, Any]]:
    """Where the course files may go: the home folder, and on Windows every other drive.
    The free space is what the student decides by."""
    places = [cfgmod.default_workspace()]
    if Path.home() / "LINJA" not in places:
        places.append(Path.home() / "LINJA")
    if os.name == "nt":
        home = Path.home().drive.upper()
        places += [
            p for d in "CDEFGHIJKLMNOPQRSTUVWXYZ" if f"{d}:" != home and (p := Path(f"{d}:\\LINJA")) not in places
        ]
    out = []
    for p in places:
        if os.name == "nt" and p.drive.upper() != Path.home().drive.upper() and not _is_fixed_drive(p.anchor):
            continue  # a USB stick is gone when the next sync needs it
        try:
            free = shutil.disk_usage(p.anchor if os.name == "nt" else Path.home()).free
        except OSError:
            continue  # no such drive, or nothing in it
        out.append({"path": str(p), "free": free})
    return out


def set_workspace(ctx: Context, conn: sqlite3.Connection, path: str) -> None:
    """Choose the folder for course files, before anything is in it. Later it would split
    the courses over two places."""
    cfg = ctx.load_config()
    target = Path(path).expanduser()
    if target == cfg.workspace_path:
        return
    if not target.is_absolute():
        raise ValueError("the folder must be a full path")
    if conn.execute("SELECT 1 FROM course").fetchone():
        raise Conflict("there are already courses in the current folder")
    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".linja-write-test"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError as err:
        raise ValueError(f"cannot write there: {err.strerror or err}") from err
    cfg.workspace = str(target)
    ctx.save_config(cfg)


def sync_status(ctx: Context, conn: sqlite3.Connection) -> dict[str, Any]:
    cfg = ctx.load_config()
    logged_in = bool(cfg.canvas.base_url) and ctx.canvas(cfg) is not None
    has_courses = conn.execute("SELECT 1 FROM course").fetchone() is not None
    return {
        "running": sync_running(),
        "progress": dict(_PROGRESS.__dict__),
        "last": dict(_LAST_SYNC),
        "logged_in": logged_in,
        "lost": logged_in and canvas_session.lost_since(conn) is not None,
        "first": conn.execute("SELECT 1 FROM event WHERE type = 'sync_completed'").fetchone() is None,
        "shortcut": bool(term.view(ctx.data_dir)["shortcut"]),
        "workspace": cfg.workspace,
        "choices": [] if has_courses else storage_choices(),
        "max_file_mb": cfg.library.max_file_mb,
        "interval_hours": cfg.sync_interval_hours,
    }


def start_sync(ctx: Context, conn: sqlite3.Connection, workspace: str = "") -> dict[str, Any]:
    """A sync the page does not wait for: the first one can take minutes."""
    if sync_running():
        raise SyncBusy("a sync is already running")
    if workspace:
        set_workspace(ctx, conn, workspace)
    cfg = ctx.load_config()
    if not cfg.canvas.base_url or ctx.canvas(cfg) is None:
        raise NotConfigured("canvas login")

    def run() -> None:
        own = ctx.connect()
        try:
            sync(ctx, own)
        except SyncBusy:
            pass  # another one got there first and covers this
        except SyncAuthError:
            pass  # the sync itself raised the to-do; the page reads it from sync_status
        except Exception as err:  # noqa: BLE001 - the page reads it from sync_status, the event is the trace
            db.record_event(own, "sync_failed", error=f"{type(err).__name__}: {err}"[:300])
        finally:
            own.close()

    if ctx.run_inline:
        run()
    else:
        threading.Thread(target=run, name="linja-sync", daemon=True).start()
    return sync_status(ctx, conn)


def _sync_locked(ctx: Context, conn: sqlite3.Connection, courses: set[str] | None) -> SyncReport:
    cfg = ctx.load_config()
    if not cfg.canvas.base_url:
        raise NotConfigured("canvas url")
    client = ctx.canvas(cfg)
    if client is None:
        raise NotConfigured("canvas login")
    if not cfg.downloads_agreed:
        cfg.downloads_agreed = True  # asked for, by whoever called this
        ctx.save_config(cfg)
    _PROGRESS.__dict__.update(Progress().__dict__)
    _LAST_SYNC.clear()
    try:
        report = sync_all(conn, client, cfg.workspace_path, cfg.trigger, courses, library_options(ctx, cfg), _PROGRESS)
        _LAST_SYNC.update(ok=True, courses=report.courses, problems=len(report.problems))
    except Exception as err:
        _LAST_SYNC.update(ok=False, auth=isinstance(err, SyncAuthError), error=f"{type(err).__name__}: {err}"[:300])
        raise
    finally:
        refresh_term(ctx, conn)  # what arrived before a failure shows up too
    if cfg.learning.auto:
        from linja.learning import batches

        for course_id, file_ids in report.library_changed.items():
            batches.request(conn, course_id, "materials_changed", file_ids)
    sort_assignments(ctx)  # REQUIREMENTS §4.6.2: Main sorts what arrived, in the background
    # Scanned slides and books in the courses the student chose: Main reads their pages.
    from linja.selfcourse import service as self_service

    for row in conn.execute("SELECT id FROM course WHERE source != 'self' AND learn = 1").fetchall():
        self_service.read_scans(ctx, conn, int(row["id"]))
    return report


def refresh_term(ctx: Context, conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    """The semester folder and its desktop shortcut (REQUIREMENTS §4.7.1)."""
    cfg = ctx.load_config()
    return term.refresh(conn, ctx.data_dir, cfg.workspace_path, cfg.desktop_shortcut, cfg.library.max_file_mb, now)


def library_options(ctx: Context, cfg: cfgmod.Config) -> LibraryOptions:
    """Main sorts what the rules cannot (REQUIREMENTS §4.9), with the AI the user
    chose for Main."""

    def classify(items: list[dict[str, str]]) -> dict[str, str]:
        return main_role.classify_materials(ctx.backend(cfg, "main"), items)

    return LibraryOptions(cfg.library.enabled, cfg.library.max_file_mb, classify)


def make_orchestrator(
    ctx: Context, conn: sqlite3.Connection, timeout_s: int | None = None, work_name: str = "solver"
) -> Orchestrator:
    cfg = ctx.load_config()
    main_backend, solver_backend, coach_backend = (ctx.backend(cfg, r, gate=False) for r in ("main", "solver", "coach"))
    canvas = ctx.canvas(cfg)

    def fetch_file(ref: str, dest: Path) -> Path:
        assert canvas is not None
        return canvas.download(canvas.get_file(ref), dest)

    return Orchestrator(
        conn,
        main_backend,
        solver_backend,
        ctx.packs_dir(cfg),
        ctx.scratch,
        timeout_s or cfg.backend.solver_timeout_s,
        fetch_file if canvas is not None else None,
        cfg.backend.max_run_tokens,
        cfg.backend.max_run_minutes,
        coach=coach_backend,
        on_distilled=_on_distilled(conn) if cfg.learning.auto else None,
        on_materials=_on_materials(conn) if cfg.learning.auto else None,
        student_context=lambda aid: student_context(ctx, conn, aid),
        fetch_library=_library_fetcher(canvas, conn),
        on_finished=lambda run_id, aid, status, error: main_after_run(ctx, conn, run_id, aid, status, error),
        on_progress=lambda aid, run_id, what, d: main_narrates(conn, aid, run_id, what, d),
        decide=lambda *args: main_decides(ctx, conn, *args),
        work_name=work_name,
    )


def _library_fetcher(canvas: CanvasClient | None, conn: sqlite3.Connection) -> Callable[[int], object] | None:
    if canvas is None:
        return None

    def fetch(file_id: int) -> object:
        from linja.library.sync import download_one

        return download_one(conn, canvas, file_id)

    return fetch


def _on_distilled(conn: sqlite3.Connection) -> Callable[[int, Path], None]:
    def queue(aid: int, study: Path) -> None:
        from linja.learning import batches

        row = conn.execute("SELECT course_id FROM assignment WHERE id = ?", (aid,)).fetchone()
        if row is not None:
            batches.request(conn, int(row["course_id"]), "assignment_distilled", [str(study)])

    return queue


def start(ctx: Context, conn: sqlite3.Connection, aid: int, fresh: bool = False) -> None:
    """Queue an assignment for the executor (API path)."""
    row = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"assignment {aid}")
    why = activity.status(row)
    # Main's "not work to hand in" is advice: the student who starts it anyway decides.
    if why not in activity.ACTIVE and why != "not_work":
        # Handed in already, closed, too late, offline or hidden: nothing for the Solver to do.
        raise Conflict(t(f"assignment.inactive.{why}"))
    if State(row["state"]) not in STARTABLE:
        raise Conflict(f"assignment {aid} is {row['state']}")
    cfg = ctx.load_config()
    if "general" not in loader.available(ctx.packs_dir(cfg)):
        raise NotConfigured("packs/general")
    make_orchestrator(ctx, conn).enqueue(aid, fresh)


def run_now(
    ctx: Context, conn: sqlite3.Connection, aid: int, fresh: bool = False, timeout_s: int | None = None
) -> RunOutcome:
    """Queue and execute in this process (CLI path). Holds the assignment's lock
    (ARCHITECTURE §11), so the server's executor leaves it alone."""
    from linja.core.locks import assignment_lock, take_solver_slot

    with assignment_lock(ctx.data_dir, aid):
        recover_interrupted(conn, ctx.data_dir, held=aid)
        start(ctx, conn, aid, fresh)
        name, slot = take_solver_slot(ctx.data_dir)
        with slot:
            return make_orchestrator(ctx, conn, timeout_s, work_name=name).execute(aid)


def add_local(ctx: Context, conn: sqlite3.Connection, **kwargs: Any) -> int:
    cfg = ctx.load_config()
    return local.add_assignment(conn, cfg.workspace_path, trigger=cfg.trigger, **kwargs)


# ------------------------------------------------------------------ settings

# Only these can be changed through the API; secrets never pass through settings.
EDITABLE = {
    "trigger": ("trigger", {"ask", "manual"}),
    "backend.model": ("backend.model", None),
    "backend.max_run_tokens": ("backend.max_run_tokens", int),
    "backend.max_run_minutes": ("backend.max_run_minutes", int),
    "backend.roles.main.kind": ("backend.roles.main.kind", None),
    "backend.roles.main.model": ("backend.roles.main.model", None),
    "backend.roles.solver.kind": ("backend.roles.solver.kind", None),
    "backend.roles.solver.model": ("backend.roles.solver.model", None),
    "backend.roles.coach.kind": ("backend.roles.coach.kind", None),
    "backend.roles.coach.model": ("backend.roles.coach.model", None),
    "backend.roles.translator.kind": ("backend.roles.translator.kind", None),
    "backend.roles.translator.model": ("backend.roles.translator.model", None),
    "backend.roles.searcher.kind": ("backend.roles.searcher.kind", None),
    "backend.roles.searcher.model": ("backend.roles.searcher.model", None),
    "backend.roles.main.effort": ("backend.roles.main.effort", None),
    "backend.roles.solver.effort": ("backend.roles.solver.effort", None),
    "backend.roles.coach.effort": ("backend.roles.coach.effort", None),
    "backend.roles.translator.effort": ("backend.roles.translator.effort", None),
    "backend.roles.searcher.effort": ("backend.roles.searcher.effort", None),
    "canvas.base_url": ("canvas.base_url", None),
    "canvas.auth": ("canvas.auth", {"token", "cookie"}),
    "sync_interval_hours": ("sync_interval_hours", float),
    "onboarded": ("onboarded", bool),
    "desktop_shortcut": ("desktop_shortcut", bool),
    "updates.auto": ("updates.auto", bool),
    "backend.api.deepseek.base_url": ("backend.api.deepseek.base_url", None),
    "backend.api.deepseek.model": ("backend.api.deepseek.model", None),
    "backend.api.deepseek.max_tokens": ("backend.api.deepseek.max_tokens", int),
    "backend.api.doubao.base_url": ("backend.api.doubao.base_url", None),
    "backend.api.doubao.model": ("backend.api.doubao.model", None),
    "backend.api.doubao.max_tokens": ("backend.api.doubao.max_tokens", int),
    "backend.api.qwen.base_url": ("backend.api.qwen.base_url", None),
    "backend.api.qwen.model": ("backend.api.qwen.model", None),
    "backend.api.qwen.max_tokens": ("backend.api.qwen.max_tokens", int),
    "backend.api.kimi.base_url": ("backend.api.kimi.base_url", None),
    "backend.api.kimi.model": ("backend.api.kimi.model", None),
    "backend.api.kimi.max_tokens": ("backend.api.kimi.max_tokens", int),
    "backend.api.glm.base_url": ("backend.api.glm.base_url", None),
    "backend.api.glm.model": ("backend.api.glm.model", None),
    "backend.api.glm.max_tokens": ("backend.api.glm.max_tokens", int),
    "backend.api.openai.base_url": ("backend.api.openai.base_url", None),
    "backend.api.openai.model": ("backend.api.openai.model", None),
    "backend.api.openai.max_tokens": ("backend.api.openai.max_tokens", int),
    "backend.api.gemini.base_url": ("backend.api.gemini.base_url", None),
    "backend.api.gemini.model": ("backend.api.gemini.model", None),
    "backend.api.gemini.max_tokens": ("backend.api.gemini.max_tokens", int),
    "backend.api.claude.base_url": ("backend.api.claude.base_url", None),
    "backend.api.claude.model": ("backend.api.claude.model", None),
    "backend.api.claude.max_tokens": ("backend.api.claude.max_tokens", int),
    "backend.api.local.base_url": ("backend.api.local.base_url", None),
    "backend.api.local.model": ("backend.api.local.model", None),
    "backend.api.local.max_tokens": ("backend.api.local.max_tokens", int),
    "backend.api.openai_compat.base_url": ("backend.api.openai_compat.base_url", None),
    "backend.api.openai_compat.model": ("backend.api.openai_compat.model", None),
    "backend.api.openai_compat.max_tokens": ("backend.api.openai_compat.max_tokens", int),
    "profile.name": ("profile.name", None),
    "profile.student_id": ("profile.student_id", None),
    "profile.email": ("profile.email", None),
    "profile.notes": ("profile.notes", None),
    "usage.paused": ("usage.paused", bool),
    "usage.daily_tokens": ("usage.daily_tokens", int),
    "usage.background_5h_pct": ("usage.background_5h_pct", set(range(101))),
    "usage.background_week_pct": ("usage.background_week_pct", set(range(101))),
    "usage.cny_per_usd": ("usage.cny_per_usd", float),
    "ui.language": ("ui.language", {"en", "zh"}),
    "ui.default_language": ("ui.default_language", {"en", "zh"}),
    "translator.older": ("translator.older", bool),
    "learning.auto": ("learning.auto", bool),
    "learning.run_code": ("learning.run_code", bool),
    "learning.external": ("learning.external", bool),
    "learning.collect": ("learning.collect", bool),
    "pet.talk": ("pet.talk", {"off", "sometimes", "often"}),
    "pet.quiz": ("pet.quiz", bool),
    "pet.character": ("pet.character", set(cfgmod.PET_CHARACTERS)),  # DESIGN 五只桌宠
    "pet.sound": ("pet.sound", bool),
    "pet.volume": ("pet.volume", {20, 40, 60, 80, 100}),
    "pet.visible": ("pet.visible", bool),
    # ARCHITECTURE §11: how many assignments run side by side (the AI quota goes faster).
    "executor.parallel_runs": ("executor.parallel_runs", {1, 2, 3, 4}),
}


def _role_view(cfg: cfgmod.Config, role: str) -> dict[str, Any]:
    chosen = cfg.backend.roles.get(role) or cfgmod.RoleBackend()
    kind, model = cfg.backend.for_role(role)
    # Every kind so far (codex) can both chat and work on files; an API-key backend
    # without the tool loop will not be offered to the Solver (REQUIREMENTS §7).
    return {
        "kind": chosen.kind,
        "model": chosen.model,
        "effort": chosen.effort,
        "effective_kind": kind,
        "effective_model": model or (cfgmod.recommended_model(kind) if kind in cfgmod.API_KINDS else None),
        "auto": chosen.auto,
    }


def get_settings(ctx: Context) -> dict[str, Any]:
    cfg = ctx.load_config()
    canvas = ctx.canvas(cfg) if cfg.canvas.base_url else None
    conn = ctx.connect()
    try:
        lost = canvas_session.lost_since(conn) is not None
        has_older = translate.has_older(conn, cfg.ui.chinese_since)
    finally:
        conn.close()
    return {
        "trigger": cfg.trigger,
        "workspace": cfg.workspace,
        "sync_interval_hours": cfg.sync_interval_hours,
        "onboarded": cfg.onboarded,
        "updates": {"auto": cfg.updates.auto},
        "term": {**term.view(ctx.data_dir), "desktop_shortcut": cfg.desktop_shortcut},
        "canvas": {
            "base_url": cfg.canvas.base_url,
            "auth": cfg.canvas.auth,
            "logged_in": canvas is not None,
            "lost": canvas is not None and lost,
        },
        "backend": {
            "kind": cfg.backend.kind,
            "model": cfg.backend.model,
            "max_run_tokens": cfg.backend.max_run_tokens,
            "max_run_minutes": cfg.backend.max_run_minutes,
            "roles": {r: _role_view(cfg, r) for r in cfgmod.ROLES},
        },
        "packs": loader.available(ctx.packs_dir(cfg)),
        "profile": {
            "name": cfg.profile.name,
            "student_id": cfg.profile.student_id,
            "email": cfg.profile.email,
            "notes": cfg.profile.notes,
        },
        "learning": {
            "auto": cfg.learning.auto,
            "run_code": cfg.learning.run_code,
            "external": cfg.learning.external,
            "collect": cfg.learning.collect,
            "runtimes": _runtimes(),
        },
        "pet": {
            "talk": cfg.pet.talk,
            "quiz": cfg.pet.quiz,
            "character": cfg.pet.character,
            "sound": cfg.pet.sound,
            "volume": cfg.pet.volume,
            "visible": cfg.pet.visible,
        },
        "executor": {"parallel_runs": cfg.executor.parallel_runs},
        "ui": {"language": cfg.ui.language, "default_language": cfg.ui.default_language},
        "translator": {"older": cfg.translator.older, "has_older": has_older},
    }


def _runtimes() -> dict[str, bool]:
    from linja.learning import runner

    return runner.available()


def update_settings(ctx: Context, changes: dict[str, Any]) -> dict[str, Any]:
    cfg = ctx.load_config()
    for key, value in changes.items():
        if key not in EDITABLE:
            raise ValueError(f"setting '{key}' cannot be changed here")
        _, rule = EDITABLE[key]
        if isinstance(rule, set) and (isinstance(value, bool) or value not in rule):
            raise ValueError(f"'{key}' must be one of {sorted(rule)}")
        if rule is int and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise ValueError(f"'{key}' must be a non-negative integer")
        if rule is bool and not isinstance(value, bool):
            raise ValueError(f"'{key}' must be true or false")
        if rule is float:
            if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
                raise ValueError(f"'{key}' must be a non-negative number")
            value = float(value)
        if key == "usage.cny_per_usd" and not value > 0:
            raise ValueError(f"'{key}' must be more than 0")
        if key == "canvas.base_url":
            value = origin_of(str(value))
        if key.startswith("backend.api."):
            _, _, kind, attr = key.split(".")
            provider = cfg.backend.api.setdefault(kind, cfgmod.ApiProvider())
            if attr == "base_url" and value and not cfgmod.address_allowed(str(value)):
                raise ValueError(
                    "the address must start with https:// (http:// only for this computer or the local network)"
                )
            setattr(provider, attr, value if attr == "max_tokens" else str(value or "").strip())
            continue
        if key.startswith("backend.roles."):
            _, _, role, attr = key.split(".")
            text = str(value or "").strip()
            if attr == "kind" and text and text not in cfgmod.BACKEND_KINDS:
                raise ValueError(f"'{key}' must be one of {list(cfgmod.BACKEND_KINDS)}")
            chosen = cfg.backend.roles.setdefault(role, cfgmod.RoleBackend())
            setattr(chosen, attr, text)
            if attr == "kind" or text:
                chosen.auto = False  # the student's choice from now on; LINJA leaves it alone
            continue
        target: Any = cfg
        *parents, leaf = key.split(".")
        for p in parents:
            target = getattr(target, p)
        setattr(target, leaf, value if value != "" else None if leaf == "model" else value)
    if "ui.default_language" in changes:
        cfg.ui.language = changes.get("ui.language", cfg.ui.default_language)
        if cfg.ui.default_language == "zh" and not cfg.ui.chinese_since:
            cfg.ui.chinese_since = db.utcnow()
    ctx.save_config(cfg)
    if any(k.startswith("usage.") for k in changes):
        conn = ctx.connect()
        try:
            db.record_event(conn, "usage_settings_changed")
        finally:
            conn.close()
    if "pet.character" in changes:
        from linja import pet_growth

        conn = ctx.connect()
        try:
            pet_growth.set_active(conn, cfg.pet.character)
        finally:
            conn.close()
    if "pet.visible" in changes:
        conn = ctx.connect()
        try:
            db.record_event(conn, "pet_visibility", visible=cfg.pet.visible)
        finally:
            conn.close()
    if "desktop_shortcut" in changes:
        conn = ctx.connect()
        try:
            refresh_term(ctx, conn)
        finally:
            conn.close()
    if "ui.language" in changes or "ui.default_language" in changes:
        set_language(cfg.ui.language)
        set_default_language(cfg.ui.default_language)
        # Every window reloads what the backend words for it (pet lines, to-dos, agents).
        conn = ctx.connect()
        try:
            db.record_event(conn, "language_changed", language=cfg.ui.language)
        finally:
            conn.close()
    return get_settings(ctx)


# ---------------------------------------------------------------- submission


def set_candidate(conn: sqlite3.Connection, aid: int, artifact_id: int) -> None:
    from linja.submission import service as submission

    try:
        submission.set_candidate(conn, aid, artifact_id)
    except LookupError as err:
        raise NotFound(str(err)) from err


def submit_now(ctx: Context, conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    """Manual submission (REQUIREMENTS §4.8: the user may submit any version at any time)."""
    from linja.submission import service as submission

    if conn.execute("SELECT 1 FROM assignment WHERE id = ?", (aid,)).fetchone() is None:
        raise NotFound(f"assignment {aid}")
    result = submission.submit(conn, aid, "manual", ctx.submission_target())
    return {"outcome": result.outcome.value, "reason": result.reason, "submission_id": result.submission_id}


POLICY_MODES = {"off", "on_done", "before_deadline"}


def set_fallback(conn: sqlite3.Connection, scope: str, scope_id: int, mode: str, minutes: int = 0) -> dict[str, Any]:
    if scope not in ("course", "assignment"):
        raise ValueError("scope must be course or assignment")
    if mode not in POLICY_MODES:
        raise ValueError(f"mode must be one of {sorted(POLICY_MODES)}")
    if mode == "before_deadline" and (not isinstance(minutes, int) or minutes <= 0):
        raise ValueError("before_deadline needs minutes > 0")
    table = "course" if scope == "course" else "assignment"
    if conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (scope_id,)).fetchone() is None:
        raise NotFound(f"{scope} {scope_id}")
    conn.execute(
        "INSERT INTO fallback_policy (scope, scope_id, mode, minutes, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (scope, scope_id) DO UPDATE SET mode = excluded.mode, minutes = excluded.minutes, "
        "updated_at = excluded.updated_at",
        (scope, scope_id, mode, minutes if mode == "before_deadline" else 0, db.utcnow()),
    )
    from linja.core.db import record_event

    record_event(conn, "fallback_policy_set", scope, scope_id, mode=mode, minutes=minutes)
    return fallback_info(conn, scope, scope_id)


def fallback_info(conn: sqlite3.Connection, scope: str, scope_id: int) -> dict[str, Any]:
    """What the user must be told when turning fallback on (REQUIREMENTS §4.8): when it
    submits, which version, how many attempts are allowed and whether a later
    submission can replace an earlier one."""
    row = conn.execute(
        "SELECT mode, minutes FROM fallback_policy WHERE scope = ? AND scope_id = ?", (scope, scope_id)
    ).fetchone()
    info: dict[str, Any] = {
        "scope": scope,
        "scope_id": scope_id,
        "mode": row["mode"] if row else "off",
        "minutes": row["minutes"] if row else 0,
        "submits": "the version you marked as submission candidate",
        "pauses_when": "any blocking TODO is open",
        "computer_must_be_awake": True,  # REQUIREMENTS §9: nothing runs while the computer sleeps
    }
    if scope == "assignment":
        a = conn.execute("SELECT allowed_attempts FROM assignment WHERE id = ?", (scope_id,)).fetchone()
        attempts = a["allowed_attempts"] if a else None
        info["allowed_attempts"] = attempts
        info["can_resubmit_later"] = attempts in (None, -1) or (isinstance(attempts, int) and attempts > 1)
    return info


# ----------------------------------------------------------------- documents

MAX_DOC_CHARS = 200_000


def documents(conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    """Read-only text for the Dashboard: the archived task and the study material.
    Only files LINJA itself wrote under source/ and learn/ are returned."""
    row = conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"assignment {aid}")
    adir = Path(row["dir"])
    task = adir / "source" / "assignment.md"
    learn = sorted((adir / "learn").glob("*.md")) if (adir / "learn").is_dir() else []
    return {
        "task": task.read_text("utf-8", errors="replace")[:MAX_DOC_CHARS] if task.is_file() else "",
        "study": [_study_doc(conn, aid, p) for p in learn],
        "attachments": sorted(p.name for p in (adir / "source" / "attachments").glob("*"))
        if (adir / "source" / "attachments").is_dir()
        else [],
    }


def _study_doc(conn: sqlite3.Connection, aid: int, path: Path) -> dict[str, Any]:
    text = path.read_text("utf-8", errors="replace")[:MAX_DOC_CHARS]
    return {"name": path.name, "text": text, "tr": translate.document_tr(conn, f"study_doc:{path.name}", aid, text)}


# ------------------------------------------------------------ user versions


def _adir(conn: sqlite3.Connection, aid: int) -> Path:
    row = conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"assignment {aid}")
    return Path(row["dir"])


def mine_status(conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    from linja.workspace import mine

    adir = _adir(conn, aid)
    st = mine.status(conn, aid, adir)
    return {
        "draft_path": str(adir / "mine" / "draft"),
        "exists": st.exists,
        "files": st.files,
        "unsaved_changes": st.unsaved_changes,
        "seeded_from": st.seeded_from,
    }


def mine_seed(conn: sqlite3.Connection, aid: int, artifact_id: int) -> dict[str, Any]:
    from linja.workspace import mine

    try:
        mine.seed_from(conn, aid, _adir(conn, aid), artifact_id)
    except mine.MineError as err:
        raise Conflict(str(err)) from err
    return mine_status(conn, aid)


def mine_snapshot(conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    from linja.workspace import mine

    try:
        artifact_id, version = mine.snapshot(conn, aid, _adir(conn, aid))
    except mine.MineError as err:
        raise Conflict(str(err)) from err
    return {"artifact_id": artifact_id, "version": version}


def list_files(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every archived version across assignments (DESIGN.md "文件" page)."""
    return [
        dict(r)
        for r in conn.execute(
            "SELECT ar.id, ar.origin, ar.version, ar.path, ar.is_candidate, ar.created_at, ar.manifest_json, "
            "a.id AS assignment_id, a.title, c.code AS course_code FROM artifact ar "
            "JOIN assignment a ON a.id = ar.assignment_id JOIN course c ON c.id = a.course_id "
            "ORDER BY ar.created_at DESC, ar.id DESC"
        )
    ]


# -------------------------------------------------------------- canvas login


def find_schools(ctx: Context, q: str) -> dict[str, Any]:
    """A school's Canvas address from a few words of its name (Settings, first-run guide): first in
    the list kept on this computer, English and Chinese names (linja/schools.py, owner 2026-11-28:
    no AI translation, milliseconds); then Canvas's own search, for a school newer than the list."""
    from linja import schools
    from linja.sources import canvas_api

    found = schools.search(q)
    if not found:
        found = canvas_api.find_schools(q)
    return {"schools": found[:8], "tried": []}


def canvas_login(ctx: Context, secret: str) -> dict[str, Any]:
    """Validate a pasted token or Cookie header against Canvas, then keep it in the OS
    keychain only (AGENTS.md rule 9). The secret is never logged, returned or evented."""
    from linja.sources.canvas_api import CanvasError

    cfg = ctx.load_config()
    if not cfg.canvas.base_url:
        raise NotConfigured("canvas url")
    if not secret.strip():
        raise ValueError("empty secret")
    client = ctx.client_factory(cfg.canvas.base_url, cfg.canvas.auth, secret)
    try:
        courses = client.list_courses()
    except CanvasError as err:
        raise ValueError(f"Canvas did not accept it ({err.kind})") from err
    host = origin_of(cfg.canvas.base_url).removeprefix("https://")
    secrets.set(secrets.canvas_secret_name(host, cfg.canvas.auth), secret)
    # Lets an open Dashboard notice a login done in the shell's window. No secret in it.
    conn = ctx.connect()
    try:
        canvas_session.restored(conn)
        db.record_event(conn, "canvas_logged_in", courses=len(courses))
    finally:
        conn.close()
    return {"logged_in": True, "courses": len(courses)}


def canvas_logout(ctx: Context) -> dict[str, Any]:
    cfg = ctx.load_config()
    if cfg.canvas.base_url:
        host = origin_of(cfg.canvas.base_url).removeprefix("https://")
        secrets.delete(secrets.canvas_secret_name(host, cfg.canvas.auth))
        conn = ctx.connect()
        try:
            canvas_session.restored(conn)  # logged out on purpose is not lost
        finally:
            conn.close()
    return {"logged_in": False}


# ---------------------------------------------------------------- backends


def backends(ctx: Context, assign: bool = True) -> list[dict[str, Any]]:
    """AI backends LINJA can use: the Codex CLI if installed, and the API providers
    (REQUIREMENTS §7). For APIs, "logged in" means a key is in the keychain. ``assign``: roles
    without a working AI get one at once (ai_roles.py), e.g. right after Codex is signed in."""
    if ctx.detect_backends is not None:
        found = ctx.detect_backends()
    else:
        from linja.backends.cli_codex import login_status

        found = [login_status()]
    cfg = ctx.load_config()
    for kind in cfgmod.API_KINDS:
        p = cfg.backend.api.get(kind) or cfgmod.ApiProvider()
        try:
            has_key = secrets.get(api_key_name(kind)) is not None
        except secrets.SecretError:
            has_key = False
        found.append(
            {
                "name": kind,
                "api": True,
                "installed": True,
                # Ready: a key, or for a model of one's own an address and a model.
                "logged_in": has_key
                or (
                    kind in cfgmod.KEY_OPTIONAL and bool(p.base_url) and bool(p.model or cfgmod.recommended_model(kind))
                ),
                "key_optional": kind in cfgmod.KEY_OPTIONAL,
                "detail": p.base_url,
                "base_url": p.base_url,
                "model": p.model,
                "max_tokens": p.max_tokens,
                "model_hint": cfgmod.MODEL_HINTS.get(kind, ""),
                "recommended": cfgmod.recommended_model(kind),
                "key_page": cfgmod.KEY_PAGES.get(kind, ""),
            }
        )
    if assign:
        _assign_roles(ctx, found)
    return found


def _assign_roles(ctx: Context, found: list[dict[str, Any]] | None = None) -> dict[str, str]:
    from linja import ai_models, ai_roles

    try:
        changed = ai_roles.ensure(ctx, found)
        ready = ai_roles.ready_kinds(found if found is not None else backends(ctx, assign=False))
    except Exception:  # the roles stay as they were; the page still loads
        log.exception("could not give the roles an AI")
        return {}
    # Services whose models were not tried yet: try them and set up the roles, in the background.
    known = ai_models.load(ctx.data_dir)
    if any(k not in known for k in ready) and ctx.backend_factory is None:
        _once(ctx, "models-setup", lambda c: ai_models.set_up(ctx, ready))
    return changed


def models_view(ctx: Context) -> dict[str, Any]:
    """The models each connected service offers this account, tried (REQUIREMENTS §7 模型是选择题)."""
    from linja import ai_models

    return {"services": ai_models.load(ctx.data_dir), "testing": "models-setup" in _BUSY}


def models_retest(ctx: Context) -> dict[str, Any]:
    """ "Test again": try every model once more (the network may have been slow); the roles LINJA
    chose follow the new results, the student's own choices stay."""
    from linja import ai_models, ai_roles

    ready = ai_roles.ready_kinds(backends(ctx, assign=False))
    _once(ctx, "models-setup", lambda c: ai_models.set_up(ctx, ready, force=True))
    return models_view(ctx)


def models_setup(ctx: Context, force: bool) -> dict[str, Any]:
    """ "Try the models again and use the recommended setup": the roles LINJA chooses follow it."""
    from linja import ai_models, ai_roles

    ready = ai_roles.ready_kinds(backends(ctx, assign=False))
    if force:
        cfg = ctx.load_config()
        for role in cfg.backend.roles.values():
            role.auto = True  # asked for the recommendation: every role takes it
        ctx.save_config(cfg)
    _once(ctx, "models-setup", lambda c: ai_models.set_up(ctx, ready, force=force))
    return models_view(ctx)


# Where model servers listen by default: Ollama (docs.ollama.com) and LM Studio (lmstudio.ai docs).
LOCAL_SERVERS = (("Ollama", "http://localhost:11434"), ("LM Studio", "http://localhost:1234"))


def local_models(ctx: Context, timeout_s: float = 1.5) -> dict[str, Any]:
    """The models already on this computer, and on the student's own server if one is set, so a
    model is picked rather than typed (REQUIREMENTS §7.0). Only local and private addresses."""
    import json as _json
    import urllib.request

    cfg = ctx.load_config()
    roots = list(LOCAL_SERVERS)
    own = (cfg.backend.api.get("local") or cfgmod.ApiProvider()).base_url.rstrip("/")
    if own and cfgmod.address_allowed(own):
        root = own.removesuffix("/v1")
        if all(root != r for _, r in roots):
            roots.insert(0, ("", root))

    def get(url: str) -> Any:
        with urllib.request.urlopen(url, timeout=timeout_s) as resp:  # local or private, checked above
            return _json.loads(resp.read())

    servers = []
    for name, root in roots:
        models: list[str] = []
        try:  # Ollama lists what is installed at /api/tags
            models = [str(m.get("name")) for m in get(f"{root}/api/tags").get("models", []) if m.get("name")]
            name = name or "Ollama"
        except Exception:  # noqa: BLE001 - not Ollama, or not running
            try:  # the OpenAI-style list most other servers have
                data = get(f"{root}/v1/models")
                rows = data.get("data", []) if isinstance(data, dict) else []
                models = [str(m.get("id")) for m in rows if isinstance(m, dict) and m.get("id")]
            except Exception as err:  # noqa: BLE001 - nothing listening there
                log.debug("no model server at %s: %s", root, err)
                continue
        servers.append({"name": name or root, "url": f"{root}/v1", "models": models})
    return {"servers": servers}


_CODEX_LOGIN: dict[str, Any] = {"proc": None, "url": None}


def codex_login(wait_s: float = 6.0) -> dict[str, Any]:
    """Sign in to Codex without a terminal (REQUIREMENTS §7, 2026-11-26). `codex login` starts a
    login server on localhost:1455, opens the browser and prints the address in case it did not
    (tried 2026-11-26 against an empty CODEX_HOME). The page then watches /api/backends."""
    import subprocess

    from linja.backends.cli_codex import CREATE_NO_WINDOW, find_codex

    running = _CODEX_LOGIN["proc"]
    if running is not None and running.poll() is None:
        return {"started": True, "url": _CODEX_LOGIN["url"]}
    exe = find_codex()
    if exe is None:
        raise NotFound("codex is not installed")
    proc = subprocess.Popen(
        [exe, "login"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=CREATE_NO_WINDOW,
    )
    _CODEX_LOGIN.update(proc=proc, url=None)
    found = threading.Event()

    def read() -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:  # read to the end, or the CLI could block on a full pipe
            line = raw.decode("utf-8", "replace").strip()
            if _CODEX_LOGIN["url"] is None and line.startswith("https://"):
                _CODEX_LOGIN["url"] = line
                found.set()

    threading.Thread(target=read, daemon=True).start()
    found.wait(wait_s)
    return {"started": True, "url": _CODEX_LOGIN["url"]}


def set_api_key(kind: str, key: str) -> dict[str, Any]:
    if kind not in cfgmod.API_KINDS:
        raise NotFound(f"backend {kind}")
    if not key.strip():
        raise ValueError("empty key")
    secrets.set(api_key_name(kind), key.strip())
    return {"kind": kind, "stored": True}


def delete_api_key(kind: str) -> dict[str, Any]:
    if kind not in cfgmod.API_KINDS:
        raise NotFound(f"backend {kind}")
    secrets.delete(api_key_name(kind))
    return {"kind": kind, "stored": False}


def test_api_backend(ctx: Context, kind: str) -> dict[str, Any]:
    """ "Test connection" (REQUIREMENTS §7): one tiny call with the saved key and model."""
    from linja.backends import BackendError

    if kind not in cfgmod.API_KINDS:
        raise NotFound(f"backend {kind}")
    from linja import ai_roles

    cfg = ctx.load_config()
    try:
        _name_a_model(ctx, cfg, kind)
        cfg = ctx.load_config()
        backend = ctx.backend_factory(cfg, ctx.scratch) if ctx.backend_factory else api_backend(cfg, kind)
        result = backend.complete("Reply with the single word OK.")
    except (BackendError, ValueError) as err:
        ai_roles.tested(kind, False)
        # Roles that were given this AI move to the next one that works (REQUIREMENTS §7).
        return {"ok": False, "error": str(err)[:300], "assigned": _assign_roles(ctx)}
    ai_roles.tested(kind, True)
    return {"ok": True, "model": backend.model, "reply": result.text[:80], "assigned": _assign_roles(ctx)}


def _name_a_model(ctx: Context, cfg: cfgmod.Config, kind: str) -> None:
    """A service without a default model (OpenAI, one's own server) gets one from its own model
    list before the first test, so the student does not have to know model names."""
    import json as _json
    import urllib.request

    from linja import ai_roles

    p = cfg.backend.api.get(kind)
    if p is None or p.model or cfgmod.recommended_model(kind) or not p.base_url or ctx.backend_factory:
        return
    headers = {"User-Agent": "LINJA"}
    key = secrets.get(api_key_name(kind))
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(p.base_url.rstrip("/") + "/models", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # the address was checked when saved
            rows = _json.loads(resp.read()).get("data", [])
    except Exception as err:  # noqa: BLE001 - the test that follows says what is wrong
        log.info("no model list from %s: %s", kind, type(err).__name__)
        return
    chosen = ai_roles.pick_model(kind, [str(r.get("id")) for r in rows if isinstance(r, dict) and r.get("id")])
    if chosen:
        p.model = chosen
        ctx.save_config(cfg)


# ------------------------------------------------------------ the model check-up (REQUIREMENTS §7)

_CHECKED: dict[str, dict[str, Any]] = {}


def ai_check_now(ctx: Context, conn: sqlite3.Connection, kind: str, only: list[str] | None = None) -> dict[str, Any]:
    """Run LINJA's own tasks on one AI (linja/aicheck.py). Blocking: the CLI and the background use it."""
    from linja import aicheck
    from linja.backends.cli_codex import CodexBackend

    if kind not in cfgmod.BACKEND_KINDS:
        raise NotFound(f"backend {kind}")
    cfg = ctx.load_config()
    provider = cfg.backend.api.get(kind)
    model = ((provider.model if provider is not None else "") or cfgmod.recommended_model(kind)) or None
    if kind == "codex":
        model = cfg.backend.model or usage.codex_default_model()

    def raw(search: bool) -> Any:
        if ctx.backend_factory is not None:
            return ctx.backend_factory(cfg, ctx.scratch)
        if kind == "codex":
            return CodexBackend(ctx.scratch, model, cfg.backend.chat_timeout_s, search=search)
        return api_backend(cfg, kind, model, search=search)

    def chat(search: bool) -> Any:
        return usage.Metered(raw(search), ctx.connect, "check", kind, model, None)

    report = aicheck.run(
        conn,
        kind,
        chat,
        lambda: chat(False),
        ctx.scratch / "check",
        kind == "codex" or bool(provider and provider.search),
        [x for x in only or [] if x in aicheck.CHECKS] or None,
        model,
    )
    out = report.view()
    db.record_event(conn, "ai_checked", kind=kind, ok=report.ok, failed=[i.id for i in report.items if not i.ok])
    return out


def ai_check_start(ctx: Context, kind: str, only: list[str] | None = None) -> dict[str, Any]:
    if kind not in cfgmod.BACKEND_KINDS:
        raise NotFound(f"backend {kind}")

    def work(c: sqlite3.Connection) -> None:
        try:
            _CHECKED[kind] = ai_check_now(ctx, c, kind, only)
        except Exception as err:  # noqa: BLE001 - shown on the page as it is
            _CHECKED[kind] = {"kind": kind, "ok": False, "items": [], "error": f"{type(err).__name__}: {err}"[:300]}

    _CHECKED.pop(kind, None)
    _once(ctx, f"check:{kind}", work)
    return ai_check_state(kind)


def ai_check_state(kind: str) -> dict[str, Any]:
    return {"running": f"check:{kind}" in _BUSY, "report": _CHECKED.get(kind)}


# ------------------------------------------------------------ relay flow

FLOW_STEPS = [("main", "analyze"), ("solver", "solve"), ("coach", "distill")]
_STEP_INDEX = {"QUEUED": 0, "ANALYZING": 0, "SOLVING": 1, "REVIEWING": 1, "DISTILLING": 2}


def flow(conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    """The multi-agent relay of the latest run (REQUIREMENTS §7, DESIGN §5): Main
    analyses, the Solver completes (LINJA checks, Main judges), the Coach distils."""
    if conn.execute("SELECT 1 FROM assignment WHERE id = ?", (aid,)).fetchone() is None:
        raise NotFound(f"assignment {aid}")
    run = conn.execute("SELECT * FROM run WHERE assignment_id = ? ORDER BY id DESC LIMIT 1", (aid,)).fetchone()
    steps = [{"role": role, "step": step, "status": "pending", "model": None} for role, step in FLOW_STEPS]
    if run is None:
        return {"run_id": None, "steps": steps}
    started = conn.execute(
        "SELECT payload FROM event WHERE type = 'run_started' AND entity_id = ? ORDER BY id DESC LIMIT 1",
        (run["id"],),
    ).fetchone()
    roles = json.loads(started["payload"]).get("roles", {}) if started else {}
    for s in steps:
        s["model"] = (roles.get(s["role"]) or {}).get("model")
        s["backend"] = (roles.get(s["role"]) or {}).get("backend")
    current = _STEP_INDEX.get(run["step"] or "QUEUED", 0)
    status = run["status"]
    for i, s in enumerate(steps):
        if status == "running":
            s["status"] = "done" if i < current else "active" if i == current else "pending"
        elif status in ("done", "partial"):
            s["status"] = "done"
        elif status == "blocked":
            # Main blocks before choosing a pack; otherwise the Solver reported BLOCKED.
            at = 0 if run["pack_id"] is None else 1
            s["status"] = "done" if i < at else "blocked" if i == at else "pending"
        else:  # failed
            s["status"] = "done" if i < current else "failed" if i == current else "pending"
    steps[1]["rounds"] = run["rounds"]
    return {"run_id": run["id"], "run_status": status, "steps": steps}


# ------------------------------------------------------------------ learning


def run_learning_batch(ctx: Context, conn: sqlite3.Connection, batch_id: int) -> sqlite3.Row:
    """One Coach batch with the AI the user chose for the Coach (REQUIREMENTS §4.10, §7)."""
    from linja.learning import batches

    cfg = ctx.load_config()

    def assignment_terms(course_id: int) -> str:
        rows = conn.execute("SELECT title, description_html FROM assignment WHERE course_id = ?", (course_id,))
        return " ".join(f"{r['title']} {r['description_html']}" for r in rows)

    def fetch(course: sqlite3.Row, supplements: list[dict[str, str]]) -> list[int]:
        from linja.learning import external

        return external.fetch(conn, course, supplements)

    batch = conn.execute("SELECT course_id FROM learning_batch WHERE id = ?", (batch_id,)).fetchone()
    if batch is not None:
        prepare_course(ctx, conn, int(batch["course_id"]))
    return batches.run_batch(
        conn,
        batch_id,
        ctx.backend(cfg, "coach", gate=False),
        usage.batch_tokens(conn, cfg),
        assignment_terms=assignment_terms,
        plan=_learning_planner(ctx, conn, cfg),
        fetch_external=fetch if cfg.learning.external else None,
        scratch=ctx.scratch if cfg.learning.run_code else None,
    )


def _learning_planner(ctx: Context, conn: sqlite3.Connection, cfg: cfgmod.Config) -> Any:
    """Main's macro control of learning (REQUIREMENTS §4.10): one plan per batch, its
    report posted in the course chat in Main's own words."""
    from linja.i18n import t
    from linja.library.sync import text_of

    def plan(course: sqlite3.Row, materials: list[dict[str, Any]]) -> dict[str, Any]:
        cid, cdir = int(course["id"]), Path(course["dir"])
        context: list[tuple[str, str]] = []
        syllabus = conn.execute(
            "SELECT id FROM course_file WHERE course_id = ? AND kind = 'syllabus' ORDER BY id DESC LIMIT 1", (cid,)
        ).fetchone()
        if syllabus is not None:
            context.append(("Syllabus", text_of(cdir, int(syllabus["id"]))[:8000]))
        news = conn.execute(
            "SELECT id, title FROM course_file WHERE course_id = ? AND kind = 'announcement' "
            "ORDER BY COALESCE(remote_updated_at, updated_at) DESC LIMIT 6",
            (cid,),
        ).fetchall()
        if news:
            context.append(
                (
                    "Recent announcements",
                    "\n\n".join(f"#### {n['title']}\n{text_of(cdir, int(n['id']))[:1500]}" for n in news),
                )
            )
        weak = conn.execute(
            "SELECT kp.title, COUNT(*) AS n FROM attempt a JOIN question q ON q.id = a.question_id "
            "JOIN knowledge_point kp ON kp.id = q.knowledge_point_id WHERE q.course_id = ? "
            "AND a.error_type = 'misconception' GROUP BY kp.id ORDER BY n DESC LIMIT 10",
            (cid,),
        ).fetchall()
        if weak:
            context.append(("Points the student gets wrong", "\n".join(f"- {w['title']} ({w['n']}x)" for w in weak)))
        known = [f"- {e['title']}: {e['at'][:10]}" for e in course_exams(conn, cid) if e["source"] != "assignment"]
        if known:
            context.append(("Exams LINJA already knows", "\n".join(known)))
        # REQUIREMENTS §4.10 按学期阶段整理: where the student is now decides what comes first.
        from linja.learning import batches as _batches
        from linja.learning import phase as _phase

        # Only a guess from dates; Main decides the stage itself from everything it reads (soft judgement).
        context.append(("LINJA's guess of the stage (from dates only; may be wrong)", _phase.judge(conn, cid).facts()))
        earlier = _batches.last_emphasis(conn, cid)
        if earlier:
            context.append(
                ("Topics found stressed before", "\n".join(f"- {e.get('topic')}: {e.get('evidence')}" for e in earlier))
            )
        # Exams the teacher posted as assignments, with their scope as Main read it (§4.6.2).
        scopes = []
        for r in conn.execute(
            "SELECT title, sort_json FROM assignment WHERE course_id = ? AND sort_json IS NOT NULL", (cid,)
        ):
            v = assignment_sort.verdict(r) or {}
            if v.get("exam_scope") or v.get("exam_date"):
                scopes.append(
                    f"- {r['title']} ({v.get('exam_date') or 'date not stated'}): {v.get('exam_scope') or '-'}"
                )
        if scopes:
            context.append(("Exam notices and what they cover", "\n".join(scopes[:8])))
        due = conn.execute(
            "SELECT title, due_at FROM assignment WHERE course_id = ? AND due_at >= ? ORDER BY due_at LIMIT 6",
            (cid, db.utcnow()),
        ).fetchall()
        if due:
            context.append(("Assignments coming", "\n".join(f"- {r['title']}: {r['due_at'][:10]}" for r in due)))
        data, _ = main_role.plan_learning(
            ctx.backend(cfg, "main"), course["name"], materials, context, cfg.learning.external, t("ai.output_language")
        )
        report = str(data.get("report") or "").strip()
        if report:
            conn.execute(
                "INSERT INTO course_chat (course_id, speaker, kind, body, created_at) VALUES (?, 'main', 'plan', ?, ?)",
                (cid, report[:MAX_CHAT_CHARS], db.utcnow()),
            )
            db.record_event(conn, "course_chat", "course", cid, speaker="main")
        return data

    return plan


_CURRENT = "(c.current = 1 OR c.pinned = 1) AND c.hidden = 0"


def courses(conn: sqlite3.Connection, history: bool = False) -> list[dict[str, Any]]:
    """Course cards (DESIGN "课程", 课程列表的交互): library size, knowledge points, questions
    due. ``history``: the other courses, earlier terms and hidden ones."""
    where = f"NOT ({_CURRENT})" if history else _CURRENT
    rows = conn.execute(
        "SELECT c.id, c.name, c.code, c.term, c.current, c.hidden, c.pinned, c.source, c.goal, c.learn, "
        "(SELECT COUNT(*) FROM course_file f WHERE f.course_id = c.id AND f.path IS NOT NULL) AS files, "
        "(SELECT COUNT(*) FROM knowledge_point k WHERE k.course_id = c.id) AS points, "
        "(SELECT COUNT(*) FROM question q WHERE q.course_id = c.id AND q.retired = 0) AS questions, "
        "(SELECT COUNT(*) FROM review_item ri JOIN question q ON q.id = ri.question_id "
        " WHERE q.course_id = c.id AND ri.graduated = 0 AND ri.due_at <= ?) AS reviews_due, "
        "(SELECT status FROM learning_batch b WHERE b.course_id = c.id ORDER BY b.id DESC LIMIT 1) AS learning "
        f"FROM course c WHERE {where} "
        "ORDER BY c.sort_order IS NULL, c.sort_order, c.term DESC, c.code",
        (activity.now_iso(),),
    )
    return [dict(r) for r in rows]


def order_courses(conn: sqlite3.Connection, ids: list[int]) -> list[dict[str, Any]]:
    """The student's own order (DESIGN 课程列表的交互: drag to reorder)."""
    known = {int(r[0]) for r in conn.execute("SELECT id FROM course")}
    if not ids or len(set(ids)) != len(ids) or not set(ids) <= known:
        raise ValueError("ids must be distinct existing course ids")
    for n, cid in enumerate(ids):
        conn.execute("UPDATE course SET sort_order = ? WHERE id = ?", (n, cid))
    db.record_event(conn, "courses_reordered", count=len(ids))
    return courses(conn)


def set_course_flag(conn: sqlite3.Connection, course_id: int, flag: str, value: bool) -> dict[str, Any]:
    """Hide a course, or add a history course to the current list (``pinned``)."""
    if flag not in ("hidden", "pinned"):
        raise ValueError(f"unknown flag {flag!r}")
    _course(conn, course_id)
    conn.execute(f"UPDATE course SET {flag} = ? WHERE id = ?", (int(value), course_id))
    if flag == "pinned" and value:
        conn.execute("UPDATE course SET hidden = 0 WHERE id = ?", (course_id,))  # added back: shown
    db.record_event(conn, "course_list_changed", "course", course_id, flag=flag, value=value)
    return {"current": courses(conn), "history": courses(conn, history=True)}


def _course(conn: sqlite3.Connection, course_id: int) -> sqlite3.Row:
    row: sqlite3.Row | None = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if row is None:
        raise NotFound(f"course {course_id}")
    return row


def _canvas_origin_conn(conn: sqlite3.Connection) -> str | None:
    try:
        cfg = cfgmod.load()
        return origin_of(cfg.canvas.base_url) if cfg.canvas.base_url else None
    except ValueError:
        return None


def course_library(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    from linja.learning import units as learning_units
    from linja.library.catalog import CATEGORIES, folder_name
    from linja.library.sync import library_root

    course = _course(conn, course_id)
    keys = ("id", "kind", "title", "category", "location", "size", "content_type", "skipped_reason", "version")
    pdf = {"slides"}
    origin = _canvas_origin_conn(conn)
    unit_names: dict[int, list[str]] = {}
    for u in conn.execute(
        "SELECT p.course_file_id, u.title FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id "
        "WHERE u.course_id = ? ORDER BY u.position",
        (course_id,),
    ):
        unit_names.setdefault(int(u[0]), []).append(learning_units.shown_title(u[1]))
    files = [
        {k: r[k] for k in keys}
        | {
            "downloaded": bool(r["path"]),
            # The file on Canvas, for students who want the original page.
            "canvas_url": f"{origin}/courses/{course['external_id']}/files/{r['external_id']}"
            if origin and r["kind"] in ("file", "assignment_file") and str(r["external_id"]).isdigit()
            else None,
        }
        | {
            "updated_at": r["remote_updated_at"] or r["updated_at"],
            "has_text": r["text_chars"] > 0,
            # Read inside LINJA only for slides that are PDFs (REQUIREMENTS §4.9).
            "viewable": r["category"] in pdf and bool(r["path"]) and str(r["path"]).lower().endswith(".pdf"),
            "user_category": bool(r["user_category"]),
            "role": r["material_role"],  # Main's reading (ARCHITECTURE 9.1)
            "lecture": r["lecture_no"],
            # Titles LINJA itself gave (stored in one language) follow the interface.
            "title": relocalize(r["title"], "library.") if r["kind"] in ("syllabus", "front_page") else r["title"],
            "location": relocalize(r["location"], "library.from_announcement"),
            # What the file really is: the title of a page or the syllabus has no extension,
            # its saved copy does (2026-11-23: "课程大纲" could not be read).
            "ext": Path(r["path"]).suffix.lower().lstrip(".") if r["path"] else "",
            "units": unit_names.get(int(r["id"]), []),
        }
        for r in conn.execute(
            "SELECT * FROM course_file WHERE course_id = ? "
            "ORDER BY category, COALESCE(learn_order, 1000000), location COLLATE NOCASE, title COLLATE NOCASE",
            (course_id,),
        )
    ]
    return {
        "course": {"id": course["id"], "name": course["name"], "code": course["code"], "source": course["source"]},
        "root": str(library_root(Path(course["dir"]))),
        "categories": [{"id": c, "name": folder_name(c)} for c in CATEGORIES],
        "files": files,
    }


MAX_PREVIEW_CHARS = 60_000


def library_preview(conn: sqlite3.Connection, file_id: int) -> dict[str, Any]:
    """Text of one library file for in-app reading (DESIGN "资料库")."""
    from linja.library.sync import text_of

    r = conn.execute(
        "SELECT f.*, c.dir AS course_dir FROM course_file f JOIN course c ON c.id = f.course_id WHERE f.id = ?",
        (file_id,),
    ).fetchone()
    if r is None:
        raise NotFound(f"library file {file_id}")
    text = text_of(Path(r["course_dir"]), file_id)
    return {
        "id": r["id"],
        "title": r["title"],
        "path": r["path"],
        "text": text[:MAX_PREVIEW_CHARS],
        "truncated": len(text) > MAX_PREVIEW_CHARS,
    }


def knowledge(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    from linja.i18n import t as tr

    _course(conn, course_id)
    chapters: dict[str, list[dict[str, Any]]] = {}
    rows = conn.execute(
        "SELECT kp.*, (SELECT COUNT(*) FROM question q WHERE q.knowledge_point_id = kp.id AND q.retired = 0) "
        "AS questions FROM knowledge_point kp WHERE kp.course_id = ? "
        "ORDER BY kp.origin = 'external', kp.chapter, kp.importance DESC, kp.title",
        (course_id,),
    ).fetchall()
    trs = translate.point_translations(conn, rows)
    for r in rows:
        # Public-course supplements are their own group (DESIGN 课程, REQUIREMENTS §4.10).
        name = r["chapter"] if r["origin"] == "course" else tr("learning.external_chapter", chapter=r["chapter"])
        chapters.setdefault(name, []).append(
            {k: r[k] for k in ("id", "title", "body", "importance", "source_hint", "questions", "updated_at", "origin")}
            | {"tr": trs.get(int(r["id"]))}
        )
    batches = [
        dict(r)
        for r in conn.execute(
            "SELECT id, reason, status, points_added, questions_added, error, created_at, finished_at "
            "FROM learning_batch WHERE course_id = ? ORDER BY id DESC LIMIT 5",
            (course_id,),
        )
    ]
    return {"chapters": [{"name": k, "points": v} for k, v in chapters.items()], "batches": batches}


def request_learning(conn: sqlite3.Connection, course_id: int) -> int:
    """The "more questions" button (REQUIREMENTS §4.10): a Coach batch over material
    not learned yet, or over everything when all of it has been learned."""
    from linja.learning import batches

    _course(conn, course_id)
    conn.execute("UPDATE course SET learn = 1 WHERE id = ?", (course_id,))  # asked for: from now on too
    return batches.request(conn, course_id, "user", [])


def learn_choice(conn: sqlite3.Connection) -> dict[str, Any]:
    """Which courses the Coach organises (REQUIREMENTS §4.10.3): every current Canvas course with
    its choice (None: not decided yet) and whether organising is going on now, so the choice can be
    changed and a running one stopped at any time. ``ask``: the ones not decided yet."""
    rows = conn.execute(
        "SELECT c.id, c.name, c.code, c.learn, (SELECT COUNT(*) FROM course_file f WHERE f.course_id = c.id) AS files, "
        # Organising now, or queued and going to run: a batch waiting for a course not chosen is not.
        "(SELECT COUNT(*) FROM learning_batch b WHERE b.course_id = c.id AND COALESCE(b.error, '') != "
        "'stopped by the student' AND (b.status = 'running' OR (b.status = 'pending' AND (c.learn = 1 OR "
        "(b.reason IN ('user', 'assignment_distilled') AND COALESCE(c.learn, -1) != 0))))) AS working "
        f"FROM course c WHERE {_CURRENT} AND c.source != 'self' ORDER BY c.code"
    ).fetchall()
    courses = [dict(r) | {"working": bool(r["working"])} for r in rows]
    return {"courses": courses, "ask": [c for c in courses if c["learn"] is None]}


def choose_learning(conn: sqlite3.Connection, chosen: list[int], asked: list[int]) -> dict[str, Any]:
    """The student's answer: the chosen courses are organised now and later; the others asked about
    are left alone (right-click "Build knowledge and questions" changes that any time)."""
    from linja.learning import batches

    before = {int(r["id"]): r["learn"] for r in conn.execute("SELECT id, learn FROM course")}
    for cid in asked:
        conn.execute("UPDATE course SET learn = ? WHERE id = ?", (int(cid in chosen), cid))
        if cid not in chosen:
            batches.stop(conn, cid)  # taken off the list: what it is doing stops too
    for cid in chosen:
        _course(conn, cid)
        conn.execute("UPDATE course SET learn = 1 WHERE id = ?", (cid,))
        if before.get(cid) != 1:
            batches.request(conn, cid, "user", [])
    db.record_event(conn, "learning_chosen", chosen=len(chosen), asked=len(asked))
    return learn_choice(conn)


def stop_learning(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    """The stop button: this course is not organised any more until it is ticked again."""
    from linja.learning import batches

    _course(conn, course_id)
    conn.execute("UPDATE course SET learn = 0 WHERE id = ?", (course_id,))
    batches.stop(conn, course_id)
    return learn_choice(conn)


def set_learning(conn: sqlite3.Connection, course_id: int, learn: bool) -> dict[str, Any]:
    _course(conn, course_id)
    conn.execute("UPDATE course SET learn = ? WHERE id = ?", (int(learn), course_id))
    db.record_event(conn, "learning_chosen", "course", course_id, learn=learn)
    return {"id": course_id, "learn": learn}


def _on_materials(conn: sqlite3.Connection) -> Callable[[int, list[int]], None]:
    """An assignment needs some of its course's material (Main picked it for the Solver): those
    files are organised even in a course the student did not choose, and Main says so in the
    course chat (REQUIREMENTS §4.10, 2026-11-27). Only Main's picks: material that helps."""
    from linja.i18n import t
    from linja.learning import batches

    def on(aid: int, file_ids: list[int]) -> None:
        a = conn.execute("SELECT course_id, title FROM assignment WHERE id = ?", (aid,)).fetchone()
        if a is None or not file_ids:
            return
        course = conn.execute("SELECT learn FROM course WHERE id = ?", (a["course_id"],)).fetchone()
        if course is None or course["learn"] == 1:
            return  # organised anyway
        marks = ",".join("?" for _ in file_ids)
        rows = conn.execute(
            f"SELECT id, title FROM course_file WHERE id IN ({marks}) AND path IS NOT NULL AND learned_hash IS NULL",
            tuple(file_ids),
        ).fetchall()
        if not rows:
            return
        # The table knows "assignment_distilled" as the reason for work an assignment brings.
        batches.request(conn, int(a["course_id"]), "assignment_distilled", [int(r["id"]) for r in rows])
        body = t("learn.forAssignment", title=a["title"], n=len(rows), names="、".join(r["title"] for r in rows[:5]))
        conn.execute(
            "INSERT INTO course_chat (course_id, speaker, kind, body, created_at) VALUES (?, 'main', 'plan', ?, ?)",
            (a["course_id"], body[:MAX_CHAT_CHARS], db.utcnow()),
        )
        db.record_event(conn, "course_chat", "course", a["course_id"], speaker="main")

    return on


def _practice_call(fn: Callable[[], Any]) -> Any:
    from linja.learning.practice import PracticeError

    try:
        return fn()
    except LookupError as err:
        raise NotFound(str(err)) from err
    except PracticeError as err:
        raise Conflict(str(err)) from err


def practice_start(ctx: Context, conn: sqlite3.Connection, body: dict[str, Any]) -> dict[str, Any]:
    from linja.learning import practice

    cfg = ctx.load_config()
    course_id = body.get("course_id")
    if course_id is not None:
        _course(conn, int(course_id))
    if body.get("unit_id") is not None:  # "练这个单元" (REQUIREMENTS §4.10.0)
        pid = unit_practice(conn, int(body["unit_id"]), int(body.get("count", 20)))
        return dict(practice.view(conn, pid))
    pid = _practice_call(
        lambda: practice.start(
            conn,
            str(body.get("kind", "daily")),
            course_id,
            body.get("chapter"),
            int(body.get("count", 20)),
            int(body.get("time_limit_min", 0)),
            daily_range=(cfg.learning.daily_min, cfg.learning.daily_max),
        )
    )
    return dict(practice.view(conn, pid))


def practice_view(ctx: Context, conn: sqlite3.Connection, pid: int) -> dict[str, Any]:
    from linja.learning import practice

    view = dict(_practice_call(lambda: practice.view(conn, pid)))
    if view["checking"]:
        start_check(ctx, pid)  # e.g. after a restart: finish what was being checked
    return view


def practice_answer(
    ctx: Context, conn: sqlite3.Connection, pid: int, qid: int, given: str, seconds: int | None = None
) -> dict[str, Any]:
    """Record one answer and return at once (REQUIREMENTS §4.10 一键检查): objective
    questions carry the program's verdict; the Coach's part follows in the background."""
    from linja.learning import practice

    result = dict(_practice_call(lambda: practice.record(conn, pid, qid, given, seconds)))
    start_check(ctx, pid)
    return result


def practice_peek(ctx: Context, conn: sqlite3.Connection, pid: int, qid: int) -> dict[str, Any]:
    """The answer without answering (REQUIREMENTS §4.10 直接看答案)."""
    from linja.learning import practice

    return dict(_practice_call(lambda: practice.peek(conn, pid, qid)))


def practice_judge(ctx: Context, conn: sqlite3.Connection, pid: int, qid: int, knew: bool) -> dict[str, Any]:
    """The student's own verdict after looking at the answer."""
    from linja.learning import practice

    return dict(_practice_call(lambda: practice.judge(conn, pid, qid, knew)))


def question_explain(
    ctx: Context, conn: sqlite3.Connection, qid: int, asked: str, practice_id: int | None = None
) -> dict[str, Any]:
    """The Coach explains one question in detail, in the background (REQUIREMENTS §4.10 让 Coach
    讲详细). The student asked: only a pause or the day's limit holds it back."""
    from linja import usage
    from linja.learning import explain

    if conn.execute("SELECT 1 FROM question WHERE id = ?", (qid,)).fetchone() is None:
        raise NotFound(f"question {qid}")
    cfg = ctx.load_config()
    reason = usage.blocked(conn, cfg, "ask", "coach")
    if reason is not None:
        raise Conflict(t(f"usage.blocked.{reason}"))
    explain.request(conn, qid, asked)

    def work(c: sqlite3.Connection) -> None:
        try:
            explain.write(c, qid, ctx.backend(cfg, "coach"), language_name(default_language()), practice_id)
        except Exception as err:  # noqa: BLE001 - said on the question; the student can ask again
            log.info("explaining question %s failed: %s", qid, err)
            explain.fail(c, qid, f"{type(err).__name__}: {err}")

    _once(ctx, f"explain:{qid}", work)
    return explain.view(conn, qid) or {"status": "pending", "text": "", "asked": asked}


def practice_check(ctx: Context, conn: sqlite3.Connection, pid: int, answers: list[dict[str, Any]]) -> dict[str, Any]:
    """ "Hand everything to the Coach": record every typed answer not recorded yet,
    retry checks that failed before, and check in the background."""
    from linja.learning import practice

    view = _practice_call(lambda: practice.view(conn, pid))
    answered = {q["id"] for q in view["questions"] if "attempt" in q}
    for a in answers:
        qid, text = int(a.get("question_id") or 0), str(a.get("answer") or "")
        if not text.strip() or qid in answered:
            continue  # left empty: still open for the student
        seconds = a.get("seconds")
        _practice_call(lambda q=qid, x=text, s=seconds: practice.record(conn, pid, q, x, s))
        answered.add(qid)
    practice.retry_failed(conn, pid)
    start_check(ctx, pid)
    return dict(practice.view(conn, pid))


CHECK_GROUP = 6
_CHECKS: set[int] = set()
_CHECKS_LOCK = threading.Lock()


def start_check(ctx: Context, pid: int) -> None:
    """One checking thread per practice, apart from the executor, which may be busy with
    a long run (ARCHITECTURE §7 后台检查)."""
    with _CHECKS_LOCK:
        if pid in _CHECKS:
            return
        _CHECKS.add(pid)
    if ctx.run_inline:
        run_check(ctx, pid)
        return
    threading.Thread(target=run_check, args=(ctx, pid), name=f"linja-check-{pid}", daemon=True).start()


def _code_run(ctx: Context, cfg: cfgmod.Config, conn: sqlite3.Connection, attempt: sqlite3.Row) -> str:
    from linja.learning import practice, runner

    q = conn.execute("SELECT * FROM question WHERE id = ?", (attempt["question_id"],)).fetchone()
    extra = json.loads(q["extra_json"] or "{}")
    if not cfg.learning.run_code:
        result = runner.RunResult(ran=False, error="disabled")
    else:
        result = runner.run(
            str(extra.get("language") or ""), attempt["answer"], str(extra.get("tests") or ""), ctx.scratch
        )
    practice.save_run(conn, int(attempt["id"]), result.as_dict())
    if not result.ran:
        why = "running code is turned off" if result.error == "disabled" else "no runtime for this language here"
        return f"the tests did not run ({why}); judge by reading the code"
    head = f"passed {result.passed} of {result.total} tests" + (f"; problem: {result.error}" if result.error else "")
    return f"{head}\noutput:\n{result.output[:3000]}"


def run_check(ctx: Context, pid: int) -> None:
    from linja.i18n import t
    from linja.learning import practice
    from linja.roles import coach

    conn = ctx.connect()
    released = False
    try:
        cfg = ctx.load_config()
        while True:
            group = practice.pending(conn, pid, CHECK_GROUP)
            if not group:
                with _CHECKS_LOCK:
                    # Re-checked under the lock: an answer recorded just now starts no
                    # second thread, so this one must not leave it behind.
                    if not practice.pending(conn, pid, 1):
                        _CHECKS.discard(pid)
                        released = True
                        return
                continue
            items = []
            for a in group:
                item = practice.check_item(conn, a)
                if item["kind"] == "code":
                    item["run"] = _code_run(ctx, cfg, conn, a)
                items.append(item)
            try:
                results, _ = coach.check(ctx.backend(cfg, "coach"), items, t("ai.output_language"))
            except Exception as err:  # noqa: BLE001 - the answers stay; "check" again retries
                for a in group:
                    practice.fail_check(conn, int(a["id"]))
                db.record_event(conn, "coach_check_failed", "practice", pid, error=f"{type(err).__name__}: {err}"[:300])
                continue
            for a in group:
                r = results.get(str(a["id"]))
                if r is None:
                    practice.fail_check(conn, int(a["id"]))
                else:
                    practice.apply_check(conn, int(a["id"]), r)
            db.record_event(conn, "practice_checked", "practice", pid, checked=len(group))
    except Exception as err:  # recorded; the next view or check starts again
        log.exception("practice check failed")
        db.record_event(conn, "coach_check_failed", "practice", pid, error=f"{type(err).__name__}: {err}"[:300])
    finally:
        if not released:
            with _CHECKS_LOCK:
                _CHECKS.discard(pid)
        conn.close()


def practice_finish(ctx: Context, conn: sqlite3.Connection, pid: int) -> dict[str, Any]:
    from linja.learning import practice

    view = dict(_practice_call(lambda: practice.finish(conn, pid)))
    start_check(ctx, pid)
    return view


def mistakes(conn: sqlite3.Connection, course_id: int | None = None) -> list[dict[str, Any]]:
    from linja.learning import practice

    return practice.mistakes(conn, course_id)


_MISTAKES: set[tuple[str, int]] = set()
_MISTAKES_LOCK = threading.Lock()


def start_mistake(ctx: Context, qid: int) -> None:
    from linja.learning import mistakes as notes

    key = (str(ctx.data_dir.resolve()), qid)
    with _MISTAKES_LOCK:
        if key in _MISTAKES:
            return
        _MISTAKES.add(key)

    def run() -> None:
        c: sqlite3.Connection | None = None
        try:
            c = ctx.connect()
            row = c.execute("SELECT status FROM mistake_detail WHERE question_id = ?", (qid,)).fetchone()
            if row is not None and row[0] == "pending":
                cfg = ctx.load_config()
                notes.generate(
                    c,
                    qid,
                    ctx.backend(cfg, "coach"),
                    language_name(default_language()),
                    ctx.scratch if cfg.learning.run_code else None,
                )
        except Exception as err:  # backend configuration can fail before the Coach call
            log.exception("mistake explanation failed")
            if c is not None:
                notes.fail(c, qid, err)
        finally:
            if c is not None:
                c.close()
            with _MISTAKES_LOCK:
                _MISTAKES.discard(key)

    if ctx.run_inline:
        run()
    else:
        threading.Thread(target=run, name=f"linja-mistake-{qid}", daemon=True).start()


def save_mistake(ctx: Context, conn: sqlite3.Connection, qid: int, pid: int | None = None) -> dict[str, Any]:
    from linja.learning import mistakes as notes

    _practice_call(lambda: notes.request(conn, qid, pid))
    start_mistake(ctx, qid)
    return {"saved": True}


def resume_mistakes(ctx: Context, conn: sqlite3.Connection, course_id: int | None = None) -> None:
    rows = conn.execute(
        "SELECT d.question_id FROM mistake_detail d JOIN question q ON q.id = d.question_id "
        "WHERE d.status = 'pending'" + (" AND q.course_id = ?" if course_id is not None else ""),
        (course_id,) if course_id is not None else (),
    ).fetchall()
    for row in rows:
        start_mistake(ctx, int(row[0]))


def practice_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    from linja.learning import practice

    return practice.summary(conn)


# ------------------------------------------------- weekly packs and exams


def run_weekly_pack(ctx: Context, conn: sqlite3.Connection, pack_id: int) -> sqlite3.Row:
    from linja.learning import weekly

    return weekly.run_pack(conn, pack_id, ctx.backend(ctx.load_config(), "coach", gate=False))


def weekly_packs(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    from linja.learning import weekly

    _course(conn, course_id)
    return weekly.packs(conn, course_id)


def course_exams(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    """Exam dates of a course: Main's and the student's, and exam-like assignments."""
    from linja.learning import practice

    _course(conn, course_id)
    since = datetime.now(UTC) - timedelta(days=1)
    return practice.upcoming_exams(conn, since, course_id, days=366)


def add_course_exam(conn: sqlite3.Connection, course_id: int, title: str, date: str) -> list[dict[str, Any]]:
    from linja.learning import batches

    _course(conn, course_id)
    if batches.add_exam(conn, course_id, title, date, "user") is None:
        exists = conn.execute(
            "SELECT id FROM course_exam WHERE course_id = ? AND title = ? AND at = ?",
            (course_id, title.strip()[:120], f"{date.strip()}T09:00:00Z"),
        ).fetchone()
        if exists is None:
            raise ValueError("an exam needs a name and a date (YYYY-MM-DD)")
        conn.execute("UPDATE course_exam SET dismissed = 0 WHERE id = ?", (exists["id"],))
    return course_exams(conn, course_id)


def delete_course_exam(conn: sqlite3.Connection, course_id: int, exam_id: int) -> list[dict[str, Any]]:
    row = conn.execute("SELECT * FROM course_exam WHERE id = ? AND course_id = ?", (exam_id, course_id)).fetchone()
    if row is None:
        raise NotFound(f"exam {exam_id}")
    if row["source"] == "main":
        # Kept as dismissed, so Main does not bring the date back at the next plan.
        conn.execute("UPDATE course_exam SET dismissed = 1 WHERE id = ?", (exam_id,))
    else:
        conn.execute("DELETE FROM course_exam WHERE id = ?", (exam_id,))
    db.record_event(conn, "exam_removed", "course", course_id, exam=exam_id)
    return course_exams(conn, course_id)


# ------------------------------------------------- course window: Coach chat


def course_slides(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    """Slides that open inside LINJA (PDF in the slides category), for the course window."""
    return [
        {"id": r["id"], "title": r["title"]}
        for r in conn.execute(
            "SELECT id, title FROM course_file WHERE course_id = ? AND category = 'slides' AND path IS NOT NULL "
            "AND lower(path) LIKE '%.pdf' ORDER BY location COLLATE NOCASE, title COLLATE NOCASE",
            (course_id,),
        )
    ]


def course_chat_messages(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    _course(conn, course_id)
    titles = {s["id"]: s["title"] for s in course_slides(conn, course_id)}
    out = []
    for r in conn.execute(
        "SELECT id, speaker, kind, body, status, created_at FROM course_chat WHERE course_id = ? ORDER BY id",
        (course_id,),
    ):
        m = dict(r)
        if m["kind"] == "open_slides":
            ids = [int(i) for i in json.loads(m["body"] or "[]")]
            m["slides"] = [{"id": i, "title": titles.get(i, "")} for i in ids if i in titles]
        out.append(m)
    return out


def course_chat_post(conn: sqlite3.Connection, course_id: int, text: str) -> int:
    text = text.strip()
    if not text:
        raise ValueError("empty message")
    if len(text) > MAX_CHAT_CHARS:
        raise ValueError(f"message longer than {MAX_CHAT_CHARS} characters")
    _course(conn, course_id)
    now = db.utcnow()
    conn.execute(
        "INSERT INTO course_chat (course_id, speaker, body, created_at) VALUES (?, 'user', ?, ?)",
        (course_id, text, now),
    )
    cur = conn.execute(
        "INSERT INTO course_chat (course_id, speaker, body, status, created_at) VALUES (?, 'coach', '', 'pending', ?)",
        (course_id, now),
    )
    db.record_event(conn, "course_chat", "course", course_id, speaker="user")
    return int(cur.lastrowid or 0)


def start_course_chat_reply(ctx: Context, course_id: int, reply_id: int, slide_id: int | None = None) -> None:
    """On a thread of its own, like the assignment chat: the window stays responsive."""
    if ctx.run_inline:
        course_chat_reply(ctx, course_id, reply_id, slide_id)
        return
    threading.Thread(
        target=course_chat_reply,
        args=(ctx, course_id, reply_id, slide_id),
        name=f"linja-course-chat-{course_id}",
        daemon=True,
    ).start()


def course_chat_reply(ctx: Context, course_id: int, reply_id: int, slide_id: int | None = None) -> None:
    """The Coach answers from the knowledge base and the course text (REQUIREMENTS
    §4.10.0), may open slides next to the chat, and may queue a learning batch."""
    from linja.i18n import t
    from linja.learning import batches, practice, retrieve
    from linja.roles import coach

    conn = ctx.connect()
    try:
        course = _course(conn, course_id)
        history = [
            (r["speaker"], r["body"])
            for r in conn.execute(
                "SELECT speaker, body FROM course_chat WHERE course_id = ? AND status = 'done' AND kind IN "
                "('message', 'plan') ORDER BY id",
                (course_id,),
            )
        ]
        question = next((body for who, body in reversed(history) if who == "user"), "")
        # The last few turns help find what "this" refers to.
        recent = " ".join(body for who, body in history[-4:] if who == "user")
        sections: list[tuple[str, str]] = []
        slides = course_slides(conn, course_id)
        open_slide = next((x for x in slides if x["id"] == slide_id), None)
        if open_slide is not None:
            # "This slide" means the one next to the chat, whatever words the question uses.
            from linja.library.sync import text_of

            opened = text_of(Path(course["dir"]), int(open_slide["id"]))[:8000]
            if opened.strip():
                sections.append((f"The slide the student has open: {open_slide['title']}", opened))
        points = retrieve.related_points(conn, course_id, f"{question} {recent}")
        if points:
            listed = "\n\n".join(
                f"#### {p['title']} ({p['chapter']}; source: {p['source_hint']})\n{p['body'][:1200]}" for p in points
            )
            sections.append(("Related knowledge points", listed))
        for p in retrieve.passages(conn, course, f"{question} {recent}"):
            sections.append((f"Passage from file {p['id']}: {p['title']} (part {p['part']})", p["text"]))
        sections.append(
            (
                "Slides that can be opened (id: title)",
                "\n".join(f"{s['id']}: {s['title']}" for s in slides[:200]) or "(none)",
            )
        )
        mistakes = conn.execute(
            "SELECT q.stem, q.source_hint, ri.analysis FROM review_item ri JOIN question q ON q.id = ri.question_id "
            "WHERE q.course_id = ? AND ri.graduated = 0 AND ri.cause = 'misconception' ORDER BY ri.updated_at DESC "
            "LIMIT 6",
            (course_id,),
        ).fetchall()
        if mistakes:
            listed = "\n".join(
                f"- {m['source_hint']}: {m['stem'][:200]} | analysis: {m['analysis'][:300] or '-'}" for m in mistakes
            )
            sections.append(("The student's open mistakes", listed))
        exams = practice.upcoming_exams(conn, datetime.now(UTC), course_id, days=60)
        if exams:
            sections.append(("Upcoming exams", "\n".join(f"- {e['title']}: {e['at'][:10]}" for e in exams)))
        cfg = ctx.load_config()
        try:
            answer, _ = coach.course_chat(
                ctx.backend(cfg, "coach"), course["name"], sections, history, t("ai.output_language")
            )
        except Exception as err:  # noqa: BLE001 - shown in the chat; the conversation goes on
            conn.execute(
                "UPDATE course_chat SET body = ?, status = 'failed' WHERE id = ?",
                (f"{type(err).__name__}: {err}"[:500], reply_id),
            )
            db.record_event(conn, "course_chat", "course", course_id, speaker="coach", failed=True)
            return
        conn.execute(
            "UPDATE course_chat SET body = ?, status = 'done' WHERE id = ?",
            (str(answer["reply"])[:20_000], reply_id),
        )
        known = {s["id"] for s in slides}
        wanted = [int(i) for i in answer.get("open_slides") or [] if isinstance(i, int) and i in known][:3]
        now = db.utcnow()
        if wanted:
            conn.execute(
                "INSERT INTO course_chat (course_id, speaker, kind, body, created_at) "
                "VALUES (?, 'coach', 'open_slides', ?, ?)",
                (course_id, json.dumps(wanted), now),
            )
        learn = answer.get("learn") or {}
        if isinstance(learn, dict) and learn.get("wanted"):
            focus = str(learn.get("focus") or "").strip()[:600]
            batches.request(conn, course_id, "user", [], focus)
            conn.execute(
                "INSERT INTO course_chat (course_id, speaker, kind, body, created_at) "
                "VALUES (?, 'coach', 'learning', ?, ?)",
                (course_id, focus, now),
            )
        db.record_event(conn, "course_chat", "course", course_id, speaker="coach")
    finally:
        conn.close()


# ------------------------------------------------- the desk pet talks (DESIGN §6 说话)


def pet_view(ctx: Context, conn: sqlite3.Connection, focus: bool, after: int = -1) -> dict[str, Any]:
    from linja import pet, pet_growth

    cfg = ctx.load_config()
    pet_growth.set_active(conn, cfg.pet.character)  # the settings say which one is out
    state = pet.pet_state(conn, focus=focus)
    state.talk_every_s = 0 if focus else pet.TALK_EVERY.get(cfg.pet.talk, 0)
    state.character = cfg.pet.character
    # DESIGN §6 声音: silent in focus mode and after "安静一会儿".
    state.sound = cfg.pet.sound and not focus and not pet.is_quiet(conn)
    state.volume = cfg.pet.volume
    return {
        **state.to_dict(),
        "quiet": focus or pet.is_quiet(conn),
        "growth": pet_growth.view(conn),
        **pet_growth.moments(conn, after, datetime.now(UTC)),
    }


def pet_do(fn: Callable[[], Any]) -> Any:
    """Something done with or for the pet; what she refuses is said in the student's language."""
    from linja.i18n import t
    from linja.learning.practice import PracticeError
    from linja.pet_growth import Refused
    from linja.pet_spirits import NothingHere

    try:
        return fn()
    except NothingHere as err:
        raise Conflict(t("pet.refused.nobody")) from err
    except Refused as err:
        raise Conflict(t(f"pet.refused.{err.reason}")) from err
    except PracticeError as err:
        raise Conflict(str(err)) from err
    except LookupError as err:
        raise NotFound(str(err)) from err


def pet_battle_answer(
    ctx: Context, conn: sqlite3.Connection, battle_id: int, given: str, seconds: int | None
) -> dict[str, Any]:
    from linja import pet_spirits

    result: dict[str, Any] = pet_do(lambda: pet_spirits.answer(conn, battle_id, given, seconds=seconds))
    # A wrong answer gets the Coach's analysis, like everywhere else.
    pid = conn.execute("SELECT practice_id FROM pet_battle WHERE id = ?", (battle_id,)).fetchone()[0]
    if pid is not None:
        start_check(ctx, int(pid))
    return result


def pet_line(ctx: Context, conn: sqlite3.Connection, focus: bool) -> dict[str, Any] | None:
    from linja import pet, pet_talk

    cfg = ctx.load_config()
    line = pet.next_line(conn, cfg.pet.talk, cfg.pet.quiz, focus, said=lambda: pet_talk.take_remark(conn))
    if cfg.pet.talk != "off" and not focus and pet_talk.remarks_due(conn):
        _once(ctx, "pet-remark", lambda c: _prepare_remark(ctx, c))
    return line


def _prepare_remark(ctx: Context, conn: sqlite3.Connection) -> None:
    """Something the pet will say later, made when the student's limits leave room (REQUIREMENTS 五只桌宠)."""
    from linja import pet_talk

    cfg = ctx.load_config()
    if usage.blocked(conn, cfg, "background", "main") is not None or not pet_talk.remarks_due(conn):
        return
    try:
        pet_talk.prepare_remark(conn, lambda: ctx.backend(cfg, "main"))
    except Exception as err:  # noqa: BLE001 - no model or no quota: the pet says its ordinary lines
        log.info("the pet has nothing new to say: %s", type(err).__name__)


_BUSY: set[str] = set()
_BUSY_LOCK = threading.Lock()


def _once(ctx: Context, name: str, work: Callable[[sqlite3.Connection], None]) -> None:
    """One at a time per name, on its own connection; at once in tests."""
    with _BUSY_LOCK:
        if name in _BUSY:
            return
        _BUSY.add(name)

    def run() -> None:
        conn = ctx.connect()
        try:
            work(conn)
        except Exception as err:
            log.exception("%s failed", name)
            db.record_event(conn, "background_failed", work=name, error=f"{type(err).__name__}: {err}"[:300])
        finally:
            conn.close()
            with _BUSY_LOCK:
                _BUSY.discard(name)

    if ctx.run_inline:
        run()
    else:
        threading.Thread(target=run, name=f"linja-{name}", daemon=True).start()


def pet_unlocks(ctx: Context, conn: sqlite3.Connection) -> dict[str, Any]:
    from linja import pet_growth

    return pet_growth.unlock_state(conn)


def pet_choose(ctx: Context, conn: sqlite3.Connection, pet: str) -> dict[str, Any]:
    """The student picks the first pet, or a new one when a place is free; it comes out at once."""
    from linja import pet_growth

    try:
        out = pet_growth.choose(conn, pet)
    except pet_growth.PetLocked as err:
        raise Conflict(t("pet.locked")) from err
    cfg = ctx.load_config()
    cfg.pet.character = pet
    ctx.save_config(cfg)
    return out


def pet_roster(ctx: Context, conn: sqlite3.Connection) -> list[dict[str, Any]]:
    from linja import pet_growth

    pet_growth.set_active(conn, ctx.load_config().pet.character)
    return pet_growth.roster(conn)


def pet_chat(ctx: Context, conn: sqlite3.Connection) -> list[dict[str, Any]]:
    from linja import pet_talk

    return pet_talk.messages(conn)


def pet_chat_post(ctx: Context, conn: sqlite3.Connection, text: str) -> dict[str, Any]:
    """The student talks to the pet: Main answers in its voice, in the background (a chat is asked for)."""
    from linja import pet_growth, pet_talk

    cfg = ctx.load_config()
    pet = pet_growth.active(conn)
    reply_id = pet_talk.post(conn, text, pet=pet)
    _once(
        ctx, f"pet-chat-{reply_id}", lambda c: pet_talk.answer(c, reply_id, lambda: ctx.backend(cfg, "main"), pet=pet)
    )
    return {"reply_id": reply_id}


def pet_quiz_question(conn: sqlite3.Connection, qid: int) -> dict[str, Any]:
    """One quiz question for the pet's quiz window (DESIGN §6: a long question opens there)."""
    from linja import pet

    q = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
    if q is None:
        raise NotFound(f"question {qid}")
    if q["kind"] not in ("true_false", "choice"):
        raise Conflict("the pet only asks true/false and choice questions")
    return translate.add_question_tr(conn, [pet.quiz_view(q)], "question_id")[0]


def pet_quiz(ctx: Context, conn: sqlite3.Connection, qid: int, given: str) -> dict[str, Any]:
    """A quiz answered in the pet's bubble counts like any practice: a one-question
    daily practice, graded by code, wrong answers analysed by the Coach as usual."""
    from linja.i18n import t
    from linja.learning import practice

    q = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
    if q is None:
        raise NotFound(f"question {qid}")
    if q["kind"] not in ("true_false", "choice"):
        raise Conflict("the pet only asks true/false and choice questions")
    pid = practice.create(conn, "daily", int(q["course_id"]), [qid], t("pet.say.quizTitle"))
    view = practice_answer(ctx, conn, pid, qid, given)
    practice.finish(conn, pid)
    attempt = view.get("attempt") or {}
    return {
        "correct": bool(attempt.get("correct")),
        "answer": view.get("answer", ""),
        "explanation": view.get("explanation", ""),
        "kind": q["kind"],
    }


def pet_quiet(conn: sqlite3.Connection) -> None:
    from linja import pet

    pet.be_quiet(conn)


# ------------------------------------------------- brief, folders, workbench


def _canvas_origin(ctx: Context) -> str | None:
    cfg = ctx.load_config()
    return origin_of(cfg.canvas.base_url) if cfg.canvas.base_url else None


def assignment_brief(ctx: Context, conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    """REQUIREMENTS §4.9.1: the formatted assignment, English first, with highlights."""
    from linja import brief

    try:
        return brief.build(conn, aid, _canvas_origin(ctx))
    except LookupError as err:
        raise NotFound(str(err)) from err


def translate_brief(ctx: Context, conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    """Chinese by the Translator, once; later calls read the saved translation."""
    from linja import brief

    cfg = ctx.load_config()
    try:
        return brief.translate(conn, aid, ctx.backend(cfg, "translator"), _canvas_origin(ctx))
    except LookupError as err:
        raise NotFound(str(err)) from err


ASSIGNMENT_AREAS = {"attachments": ("source", "attachments"), "source": ("source",), "ai": ("ai",),
                    "mine": ("mine", "draft"), "learn": ("learn",), "folder": ()}  # fmt: skip


def _newest_version(base: Path) -> Path:
    """``ai`` itself is only a container: the AI's work is in its newest ``vN``."""
    found = [(int(p.name[1:]), p) for p in base.glob("v*") if p.name[1:].isdigit() and p.is_dir()]
    return max(found)[1] if found else base


def folder_target(
    ctx: Context, conn: sqlite3.Connection, kind: str, item_id: int, area: str, rel: str = ""
) -> tuple[Path, Path]:
    """What to show in the file manager, and the folder it must lie in. Only ids, fixed
    area names and (for a file of an assignment) a path inside that area come in; the rest
    is built here from LINJA's own records (ARCHITECTURE §10)."""
    from linja.i18n import disk
    from linja.library.catalog import CATEGORIES, folder_name
    from linja.library.sync import library_root

    if kind == "assignment":
        row = conn.execute("SELECT dir FROM assignment WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise NotFound(f"assignment {item_id}")
        if rel:
            return view_path(conn, kind, item_id, area, rel), Path(row["dir"])
        if area not in ASSIGNMENT_AREAS:
            raise ValueError(f"unknown area {area!r}")
        target = Path(row["dir"]).joinpath(*ASSIGNMENT_AREAS[area])
        return (_newest_version(target) if area == "ai" else target), Path(row["dir"])
    if kind == "version":
        # One archived version (the version cards, the Files page; owner 2026-11-28): its own folder.
        row = conn.execute(
            "SELECT ar.path, a.dir FROM artifact ar JOIN assignment a ON a.id = ar.assignment_id WHERE ar.id = ?",
            (item_id,),
        ).fetchone()
        if row is None:
            raise NotFound(f"version {item_id}")
        if area != "folder":
            raise ValueError(f"unknown area {area!r}")
        path = Path(row["path"])
        if not path.exists():
            raise NotFound("the version is no longer where LINJA put it")
        return path, Path(row["dir"])
    if kind == "course":
        row = conn.execute("SELECT dir, source, folder FROM course WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise NotFound(f"course {item_id}")
        if row["source"] == "self" and area in ("materials", "collected", "view", "own"):
            # A course of one's own (REQUIREMENTS §4.15): its folders under 自学/<course>/.
            from linja.selfcourse import folders as own_folders

            where = own_folders(row)
            return (where["root"] if area == "own" else where[area]), where["root"]
        lib = library_root(Path(row["dir"]))
        if area in ("library", "folder"):
            return lib, Path(row["dir"])
        if area in CATEGORIES:
            return lib / folder_name(area), Path(row["dir"])
        if area == "knowledge":
            return Path(row["dir"]) / disk("learning.root"), Path(row["dir"])
        raise ValueError(f"unknown area {area!r}")
    if kind == "term":
        place = term.folder(ctx.data_dir)
        if place is None:
            raise NotFound("there is no semester folder yet")
        return place, place
    if kind == "library":
        row = conn.execute(
            "SELECT f.path, f.category, c.dir, c.source, c.folder FROM course_file f "
            "JOIN course c ON c.id = f.course_id "
            "WHERE f.id = ?",
            (item_id,),
        ).fetchone()
        if row is None or not row["path"]:
            raise NotFound(f"library file {item_id}")
        path = Path(row["path"])
        if not path.is_file():
            raise NotFound("the file is no longer where LINJA put it")
        if area == "top":
            # A lab's card stands for its whole folder, not for one file somewhere inside it.
            shelf = library_root(Path(row["dir"])) / folder_name(row["category"])
            if path.is_relative_to(shelf) and len(path.relative_to(shelf).parts) > 1:
                path = shelf / path.relative_to(shelf).parts[0]
        elif area != "folder":
            raise ValueError(f"unknown area {area!r}")
        return path, Path(row["folder"] if row["source"] == "self" else row["dir"])
    raise ValueError(f"unknown kind {kind!r}")


def open_folder(
    ctx: Context, conn: sqlite3.Connection, kind: str, item_id: int, area: str, rel: str = ""
) -> dict[str, Any]:
    target, base = folder_target(ctx, conn, kind, item_id, area, rel)
    # Checked before anything is created or opened: links are followed, and the result must
    # still be in this very course or assignment, so that no button shows another one's files.
    resolved = target.resolve()
    if not resolved.is_relative_to(base.resolve()):
        raise NotFound("folder is not available")
    if not resolved.exists():
        try:
            resolved.mkdir(parents=True, exist_ok=True)  # one of LINJA's own folders, still empty
        except OSError as err:
            raise NotFound(f"folder is not available: {err.strerror}") from err
    try:
        (ctx.reveal or filemanager.reveal)(resolved)
    except filemanager.FileManagerError as err:
        raise NotFound(str(err)) from err
    return {"opened": str(resolved)}


def phone_status(ctx: Context) -> dict[str, Any]:
    return phone.status() | {"firewall": phone.firewall_state()}


def phone_start(ctx: Context, conn: sqlite3.Connection) -> dict[str, Any]:
    """Open the door for one phone (REQUIREMENTS §4.14)."""
    if conn.execute("SELECT 1 FROM question WHERE retired = 0 LIMIT 1").fetchone() is None:
        raise Conflict("there are no questions yet")
    phone.start(conn, ctx.data_dir)
    return phone_status(ctx)


def phone_firewall() -> None:
    try:
        phone.allow_in_firewall()
    except PermissionError as err:
        raise Conflict(str(err)) from err


def phone_export(ctx: Context, conn: sqlite3.Connection) -> dict[str, Any]:
    path = phone.export_file(conn, ctx.data_dir, ctx.load_config().workspace_path)
    try:
        (ctx.reveal or filemanager.reveal)(path)
    except filemanager.FileManagerError:
        pass  # the page shows where it is
    return {"path": str(path)}


def report_update(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
    if updates.report(data):
        db.record_event(conn, "update_changed", state=str(data.get("state")))


def agents(conn: sqlite3.Connection) -> dict[str, Any]:
    from linja import agents as agents_mod

    return agents_mod.state(conn, sync_running(), translating=_TRANSLATING)


def slide_pdf(conn: sqlite3.Connection, file_id: int) -> Path:
    """The PDF of a library file, whatever its category. PPTX conversion is not done yet
    (owner, 2026-11-17)."""
    r = conn.execute("SELECT category, path FROM course_file WHERE id = ?", (file_id,)).fetchone()
    if r is None or not r["path"]:
        raise NotFound(f"library file {file_id}")
    path = Path(r["path"])
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise NotFound("no PDF to show for this file")
    return path


# ------------------------------------------------------- talking to the Solver


def student_context(ctx: Context, conn: sqlite3.Connection, aid: int) -> str:
    """Profile plus everything the student said in this assignment's chat: the
    student's own instructions for the Solver (REQUIREMENTS §4.11, §4.12)."""
    profile = ctx.load_config().profile.as_text()
    said = [r["body"] for r in conn.execute(
        "SELECT body FROM chat_message WHERE assignment_id = ? AND speaker = 'user' ORDER BY id", (aid,)
    )]  # fmt: skip
    orders = [r["body"] for r in conn.execute(
        "SELECT body FROM chat_message WHERE assignment_id = ? AND kind = 'instruction' ORDER BY id", (aid,)
    )]  # fmt: skip
    parts = []
    if profile:
        parts.append("Profile (use it for names, IDs and file names):\n" + profile)
    if orders:
        parts.append(
            "Main's instructions, from the student's requests, oldest first (follow them; later ones win):\n"
            + "\n".join(f"- {o}" for o in orders)
        )
    if said:
        parts.append("What the student said in the chat, oldest first:\n" + "\n".join(f"- {s}" for s in said))
    return "\n\n".join(parts)


# ------------------------------------------------------- work log in the chat

WORK_STEPS = {"ANALYZING": "main", "SOLVING": "solver", "REVIEWING": "main", "DISTILLING": "coach"}
RUN_ENDS = ("READY", "READY_PARTIAL", "BLOCKED", "FAILED")
MAX_ACTIVITY_STEPS = 200  # the newest; older Solver steps are only counted


def run_activity(ctx: Context, conn: sqlite3.Connection, aid: int) -> dict[str, Any]:
    """The latest run's steps for the chat's work log (REQUIREMENTS §4.12, ARCHITECTURE §13),
    worked out from events. Wording is the web client's; agents' own words (commands,
    notes, file names) come as ``text``."""
    from linja.scheduler.executor import parallel_runs

    row = conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"assignment {aid}")
    out: dict[str, Any] = {"run": None, "steps": [], "activity_total": 0, "queue": None}
    if row["state"] == State.QUEUED:
        order = [
            int(r[0])
            for r in conn.execute("SELECT id FROM assignment WHERE state = ? ORDER BY updated_at, id", (State.QUEUED,))
        ]
        running = conn.execute("SELECT COUNT(*) FROM run WHERE status = 'running'").fetchone()[0]
        limit = parallel_runs(ctx.load_config().executor.parallel_runs)
        out["queue"] = {
            "ahead": order.index(aid) if aid in order else 0,
            "running": int(running),
            "limit": limit,
            "blocked": usage.blocked(conn, ctx.load_config(), "start"),
        }
    run = conn.execute(
        "SELECT id, status, started_at, finished_at FROM run WHERE assignment_id = ? ORDER BY id DESC LIMIT 1", (aid,)
    ).fetchone()
    if run is None or (row["state"] == State.QUEUED and run["status"] != "running"):
        return out  # the next run has not started; the previous one's log would mislead
    out["run"] = dict(run)
    steps: list[dict[str, Any]] = []
    rounds = 0
    for ev in conn.execute(
        "SELECT at, type, payload FROM event WHERE (entity = 'run' AND entity_id = ?) "
        "OR (entity = 'assignment' AND entity_id = ? AND type = 'state_changed' AND at >= ?) ORDER BY id",
        (run["id"], aid, run["started_at"]),
    ):
        p = json.loads(ev["payload"] or "{}")
        kind, role, text, detail = ev["type"], "main", "", {}
        if kind == "state_changed":
            to = str(p.get("to") or "")
            if to in WORK_STEPS:
                rounds += to == "SOLVING"
                role, kind, detail = WORK_STEPS[to], "step", {"state": to, "round": rounds}
            elif to in RUN_ENDS:
                kind, detail = "ended", {"state": to}
            else:
                continue
        elif kind == "main_decided":
            kind, detail = "decided", {"node": p.get("node"), "action": p.get("action")}
        elif kind == "solver_activity":
            role, kind, text, detail = "solver", "activity", str(p.get("text") or ""), {"what": p.get("kind")}
        elif kind == "revision_failed":
            role = "solver"
        elif kind not in ("run_started", "run_interrupted", "run_resumed", "run_reread", "run_revising"):
            continue
        steps.append({"at": ev["at"], "role": role, "kind": kind, "text": text, "detail": detail})
    activities = [i for i, st in enumerate(steps) if st["kind"] == "activity"]
    out["activity_total"] = len(activities)
    if len(activities) > MAX_ACTIVITY_STEPS:
        dropped = set(activities[: len(activities) - MAX_ACTIVITY_STEPS])
        steps = [st for i, st in enumerate(steps) if i not in dropped]
    out["steps"] = steps
    return out


def chat_messages(conn: sqlite3.Connection, aid: int) -> list[dict[str, Any]]:
    if conn.execute("SELECT 1 FROM assignment WHERE id = ?", (aid,)).fetchone() is None:
        raise NotFound(f"assignment {aid}")
    return [dict(r) for r in conn.execute(
        "SELECT id, speaker, kind, body, status, created_at FROM chat_message WHERE assignment_id = ? ORDER BY id",
        (aid,),
    )]  # fmt: skip


MAX_CHAT_CHARS = 4000


def chat_post(conn: sqlite3.Connection, aid: int, text: str, then: str = "", ctx: Context | None = None) -> int:
    """Save the student's message and a pending Solver reply; the reply is written
    in the background (chat_reply) and announced with a chat_message event. ``then``: "redo"
    or "carry_on", the work starts now with these words as the student's goal (owner,
    2026-11-28: the buttons only lead here; nothing starts without the student's words)."""
    text = text.strip()
    if not text:
        raise ValueError("empty message")
    if len(text) > MAX_CHAT_CHARS:
        raise ValueError(f"message longer than {MAX_CHAT_CHARS} characters")
    row = conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"assignment {aid}")
    if then not in ("", "redo", "carry_on"):
        raise ValueError(f"unknown follow-up {then!r}")
    if then and State(row["state"]) not in STARTABLE:
        raise Conflict(f"assignment {aid} is {row['state']}")
    now = db.utcnow()
    conn.execute(
        "INSERT INTO chat_message (assignment_id, speaker, body, created_at) VALUES (?, 'user', ?, ?)", (aid, text, now)
    )
    cur = conn.execute(
        "INSERT INTO chat_message (assignment_id, speaker, body, status, created_at) "
        "VALUES (?, 'main', '', 'pending', ?)",
        (aid, now),
    )
    db.record_event(conn, "chat_message", "assignment", aid, speaker="user")
    if then and ctx is not None:
        # The words are saved first: every run reads the student's chat (student_context).
        if then == "redo":
            start(ctx, conn, aid, fresh=True)
        else:
            request_revision(ctx, conn, aid)
        db.record_event(conn, "chat_continue", "assignment", aid, then=then)
    return int(cur.lastrowid or 0)


def start_chat_reply(ctx: Context, aid: int, reply_id: int) -> None:
    """Answer on a thread of its own: never on a request connection, so the
    student's next click is served at once (owner, 2026-11-17)."""
    if ctx.run_inline:  # tests: deterministic, no stray threads
        chat_reply(ctx, aid, reply_id)
        return
    threading.Thread(target=chat_reply, args=(ctx, aid, reply_id), name=f"linja-chat-{aid}", daemon=True).start()


def chat_reply(ctx: Context, aid: int, reply_id: int) -> None:
    """Background: Main answers with the AI the user chose for Main (REQUIREMENTS §7),
    closes settled to-dos and instructs the Solver (owner, 2026-11-17)."""
    from linja import brief

    conn = ctx.connect()
    try:
        a = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid,)).fetchone()
        adir = Path(a["dir"])
        sections = [("Assignment", brief.english_text(a, adir, _canvas_origin(ctx)))]
        run = conn.execute("SELECT id FROM run WHERE assignment_id = ? ORDER BY id DESC LIMIT 1", (aid,)).fetchone()
        if run is not None:
            status = adir / ".linja" / "runs" / str(run["id"]) / "status.json"
            if status.is_file():
                sections.append(
                    ("The Solver's last report (status.json)", status.read_text(encoding="utf-8-sig")[:8000])
                )
        art = conn.execute(
            "SELECT version, manifest_json FROM artifact WHERE assignment_id = ? AND origin = 'ai' "
            "ORDER BY version DESC LIMIT 1",
            (aid,),
        ).fetchone()
        if art is not None:
            names = [m["path"] for m in json.loads(art["manifest_json"] or "[]")][:200]
            sections.append((f"Files in the AI version {art['version']}", "\n".join(names)))
        open_items = conn.execute(
            "SELECT id, level, body FROM todo WHERE assignment_id = ? AND status = 'open' ORDER BY id", (aid,)
        ).fetchall()
        if open_items:
            sections.append(
                ("Open to-do items (id: text)", "\n".join(f"{t['id']}: [{t['level']}] {t['body']}" for t in open_items))
            )
        last = conn.execute(
            "SELECT status, step, error FROM run WHERE assignment_id = ? ORDER BY id DESC LIMIT 1", (aid,)
        ).fetchone()
        state_line = f"The assignment's state: {a['state']}."
        if last is not None:
            state_line += f" Last run: {last['status']} at step {last['step']}"
            state_line += f" ({last['error']})." if last["error"] else "."
            if last["status"] == "failed" and last["step"] == "DISTILLING":
                state_line += (
                    " The Solver had finished and Main had accepted the work; LINJA stopped while writing study notes."
                )
        sections.append(("State", state_line))
        sections.append(("What happened recently (runs, problems)", activity_digest(conn, aid)))
        history = [(r["speaker"], r["body"]) for r in conn.execute(
            "SELECT speaker, body FROM chat_message WHERE assignment_id = ? AND status = 'done' ORDER BY id", (aid,)
        )]  # fmt: skip
        cfg = ctx.load_config()
        try:
            answer = main_role.chat_reply(ctx.backend(cfg, "main"), sections, cfg.profile.as_text(), history)
            conn.execute("UPDATE chat_message SET body = ?, status = 'done' WHERE id = ?", (answer["reply"], reply_id))
            orders = str(answer.get("solver_instructions") or "").strip()
            if orders:
                conn.execute(
                    "INSERT INTO chat_message (assignment_id, speaker, kind, body, created_at) "
                    "VALUES (?, 'main', 'instruction', ?, ?)",
                    (aid, orders[:MAX_CHAT_CHARS], db.utcnow()),
                )
            _act_on_chat(ctx, conn, aid, answer, {int(t["id"]) for t in open_items})
        except Exception as err:  # noqa: BLE001 - shown in the chat; the conversation goes on
            conn.execute(
                "UPDATE chat_message SET body = ?, status = 'failed' WHERE id = ?",
                (f"{type(err).__name__}: {err}"[:300], reply_id),
            )
        db.record_event(conn, "chat_message", "assignment", aid, speaker="main")
    finally:
        conn.close()


def _act_on_chat(ctx: Context, conn: sqlite3.Connection, aid: int, answer: dict[str, Any], open_ids: set[int]) -> None:
    """States follow the conversation (REQUIREMENTS §4.12): settled to-dos close at once;
    "go on" starts the continuation right away instead of waiting for a button."""
    for tid in answer.get("resolved_todos") or []:
        if isinstance(tid, int) and tid in open_ids:  # only this assignment's open items
            todos.resolve(conn, tid)
    todos.write_todo_md(conn, aid)
    if answer.get("continue_now"):
        try:
            orch = make_orchestrator(ctx, conn)
            row = conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()
            if (
                not str(answer.get("solver_instructions") or "").strip()
                and row is not None
                and State(row["state"]) in STARTABLE
                and orch.resumable(aid) is not None
            ):
                # Stopped by LINJA after the Solver had finished: pick up there, do not redo the work.
                orch.enqueue(aid)
            else:
                request_revision(ctx, conn, aid)
            db.record_event(conn, "chat_continue", "assignment", aid)
        except (Conflict, NotFound) as err:
            # Already running, or nothing to continue from: the reply still stands.
            db.record_event(conn, "chat_continue_skipped", "assignment", aid, reason=str(err)[:200])


def request_revision(ctx: Context, conn: sqlite3.Connection, aid: int) -> None:
    """ "Revise from the chat" (REQUIREMENTS §4.12): queued like any run."""
    row = conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"assignment {aid}")
    if State(row["state"]) not in STARTABLE:
        raise Conflict(f"assignment {aid} is {row['state']}")
    try:
        make_orchestrator(ctx, conn).enqueue_revision(aid)
    except ValueError as err:
        raise Conflict(str(err)) from err


def translate_next(ctx: Context, conn: sqlite3.Connection, skip: set[int]) -> int | None:
    """Translate one active assignment that has no up-to-date Chinese yet, nearest
    deadline first (owner, 2026-11-17: Chinese ready before the student opens it).
    Returns its id, or None when everything is translated. ``skip``: ids that failed
    in this process, so a broken one is not retried every second."""
    from linja import brief

    origin = _canvas_origin(ctx)
    rows = conn.execute(
        f"SELECT a.* FROM assignment a WHERE {activity.active_sql('a')} ORDER BY a.due_at IS NULL, a.due_at",
        (activity.now_iso(),),
    ).fetchall()
    for a in rows:
        aid = int(a["id"])
        if aid in skip:
            continue
        adir = Path(a["dir"])
        text = brief.english_text(a, adir, origin)
        if not text or brief.cached_translation(adir, text) is not None:
            continue
        try:
            brief.translate(conn, aid, ctx.backend(ctx.load_config(), "translator", gate=False), origin)
            db.record_event(conn, "translation_ready", "assignment", aid)
        except Exception as err:  # noqa: BLE001 - the student can still ask again on the page
            skip.add(aid)
            db.record_event(conn, "translation_failed", "assignment", aid, error=str(err)[:200])
        return aid
    return None


_TRANSLATING = ""  # the course whose content the Translator is on (workbench)


def translate_content(
    ctx: Context, conn: sqlite3.Connection, skip: frozenset[str] = frozenset()
) -> translate.Batch | None:
    """One batch of learning content for the Translator (ARCHITECTURE 9.2). None when
    everything is translated. Failures are the caller's to pace (quota, no network)."""
    global _TRANSLATING
    cfg = ctx.load_config()
    batch = translate.next_batch(conn, cfg.translator.older, skip, cfg.ui.chinese_since)
    if batch is None:
        return None
    row = conn.execute("SELECT code FROM course WHERE id = ?", (batch.course_id,)).fetchone()
    _TRANSLATING = row["code"] if row else ""
    try:
        translate.run(conn, batch, lambda: ctx.backend(cfg, "translator", gate=False))
    except Exception as err:
        db.record_event(conn, "translation_failed", "course", batch.course_id, kind=batch.entity, error=str(err)[:200])
        raise
    finally:
        _TRANSLATING = ""
    return batch


# ------------------------------------------------------- AI use and its limits


def usage_report(ctx: Context, conn: sqlite3.Connection, force: bool = False) -> dict[str, Any]:
    """The usage page (REQUIREMENTS §7.1). Reads the plan's windows again when the last
    reading is older than a minute."""
    cfg = ctx.load_config()
    error = usage.refresh(conn, ctx.read_windows, 0 if force else usage.FRESH_PAGE_S)
    return usage.report(conn, cfg, error)


def usage_blocked(ctx: Context, conn: sqlite3.Connection) -> dict[str, Any]:
    """What is waiting and why, from what is known already (cheap: asked on every page)."""
    cfg = ctx.load_config()
    return {w: usage.blocked(conn, cfg, w) for w in ("background", "start", "ask")}


def held_back(ctx: Context, conn: sqlite3.Connection, what: str, role: str = "coach") -> str | None:
    """Why the executor must wait with ``what``, after a look at the plan's windows when
    that matters; records when a limit starts and stops holding work back."""
    cfg = ctx.load_config()
    u = cfg.usage
    watched = what == "background" and (u.background_5h_pct or u.background_week_pct)
    if watched and cfg.backend.for_role(role)[0] == "codex":
        usage.refresh(conn, ctx.read_windows, usage.FRESH_BACKGROUND_S)
    reason = usage.blocked(conn, cfg, what, role)
    usage.note_blocked(conn, f"{what}:{role}", reason)
    return reason


# ------------------------------------------------ library downloads on request


def _canvas_client(ctx: Context) -> CanvasClient:
    cfg = ctx.load_config()
    client = ctx.canvas(cfg) if cfg.canvas.base_url else None
    if client is None:
        raise NotConfigured("canvas login")
    return client


def library_download(ctx: Context, conn: sqlite3.Connection, file_id: int) -> dict[str, Any]:
    """One listed file, straight into its library folder (REQUIREMENTS §4.9)."""
    from linja.library.sync import download_one
    from linja.sources.canvas_api import CanvasError

    try:
        path = download_one(conn, _canvas_client(ctx), file_id)
    except LookupError as err:
        raise NotFound(str(err)) from err
    except CanvasError as err:
        raise Conflict(f"Canvas did not give the file: {err}") from err
    return {"path": str(path)}


def library_download_many(
    ctx: Context, conn: sqlite3.Connection, course_id: int, category: str, folder: str | None = None
) -> dict[str, Any]:
    """Every not-yet-downloaded file of a category (or of one lab folder), each into its
    place, no zip to extract. Runs in the background; each file announces itself."""
    from linja.library.sync import DOWNLOADABLE

    _course(conn, course_id)
    client = _canvas_client(ctx)
    marks = ",".join("?" for _ in DOWNLOADABLE)
    rows = conn.execute(
        f"SELECT id, location FROM course_file WHERE course_id = ? AND category = ? AND path IS NULL "
        f"AND kind IN ('file', 'assignment_file') AND skipped_reason IN ({marks})",
        (course_id, category, *DOWNLOADABLE),
    ).fetchall()
    ids = [int(r["id"]) for r in rows if folder is None or (r["location"] or "").split("/")[0] == folder]

    def work() -> None:
        from linja.library.sync import download_one

        c = ctx.connect()
        try:
            for fid in ids:
                try:
                    download_one(c, client, fid)
                except Exception as err:  # noqa: BLE001 - one bad file must not stop the rest
                    db.record_event(c, "library_download_failed", "course_file", fid, error=str(err)[:200])
        finally:
            c.close()

    if ctx.run_inline:
        work()
    else:
        threading.Thread(target=work, name=f"linja-download-{course_id}", daemon=True).start()
    return {"queued": len(ids)}


def _list_library(ctx: Context, conn: sqlite3.Connection, course_id: int) -> None:
    """Read a course's material list from Canvas without downloading anything new (history
    courses, owner 2026-11-22). Files already on disk where LINJA would put them are linked."""
    from linja.library.sync import sync_library

    client = _canvas_client(ctx)
    course = _course(conn, course_id)
    raw = client.course_with_syllabus(str(course["external_id"]))
    opts = library_options(ctx, ctx.load_config())
    rep = sync_library(conn, client, course, raw, [], opts.max_file_mb, opts.classify, auto_download=False)
    if rep.problems:
        db.record_event(conn, "library_listing_problems", "course", course_id, problems=rep.problems[:5])


def _in_background(ctx: Context, name: str, work: Callable[[sqlite3.Connection], None]) -> None:
    def run() -> None:
        c = ctx.connect()
        try:
            work(c)
        except Exception as err:
            log.exception("%s failed", name)
            db.record_event(c, "library_listing_failed", error=f"{type(err).__name__}: {err}"[:300])
        finally:
            c.close()

    if ctx.run_inline:
        run()
    else:
        threading.Thread(target=run, name=name, daemon=True).start()


def list_history_library(ctx: Context, course_id: int) -> None:
    """When a history course is added back: its material list, not its files."""
    _in_background(ctx, f"linja-list-{course_id}", lambda c: _list_library(ctx, c, course_id))


def library_download_all(ctx: Context, conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    """Every listed file of a course, each into its place ("下载全部资料"). A history course
    has its list read first, so the student does not have to add it back."""
    from linja.library.sync import DOWNLOADABLE, download_one

    course = _course(conn, course_id)
    _canvas_client(ctx)  # fail now, with the usual message, if Canvas is not connected

    def work(c: sqlite3.Connection) -> None:
        if not course["current"]:
            _list_library(ctx, c, course_id)
        client = _canvas_client(ctx)
        marks = ",".join("?" for _ in DOWNLOADABLE)
        ids = [
            int(r[0])
            for r in c.execute(
                f"SELECT id FROM course_file WHERE course_id = ? AND path IS NULL "
                f"AND kind IN ('file', 'assignment_file') AND skipped_reason IN ({marks})",
                (course_id, *DOWNLOADABLE),
            )
        ]
        for fid in ids:
            try:
                download_one(c, client, fid)
            except Exception as err:  # noqa: BLE001 - one bad file must not stop the rest
                db.record_event(c, "library_download_failed", "course_file", fid, error=str(err)[:200])

    _in_background(ctx, f"linja-download-all-{course_id}", work)
    return {"started": True}


# --------------------------------------------- Main: reports and self-repair


# Errors worth an automatic retry: temporary, or already fixed in LINJA's code.
RETRYABLE = ("PermissionError", "WinError 32", "WinError 5", "timed out", "timeout", "Timeout", "IncompleteRead",
             "Connection", "connection", "network", "stream", "disconnected", "prompt too large", "input_too_large",
             "produced no status", "exited with")  # fmt: skip
# Errors the student (or their AI account) has to fix; retrying would only burn time.
NEEDS_STUDENT = ("usage limit", "quota", "rate limit", "model_not_found", "not supported", "not logged in", "login",
                 "PackError", "run limit reached", "was not found on this computer")  # fmt: skip
MAX_AUTO_RETRIES = 2  # per assignment per day


def classify_failure(error: str) -> str:
    if any(k in error for k in NEEDS_STUDENT):
        return "needs_student"
    if any(k in error for k in RETRYABLE):
        return "retry"
    return "unknown"


def _main_says(conn: sqlite3.Connection, aid: int, run_id: int | None, text: str) -> None:
    conn.execute(
        "INSERT INTO chat_message (assignment_id, speaker, body, run_id, created_at) VALUES (?, 'main', ?, ?, ?)",
        (aid, text, run_id, db.utcnow()),
    )
    db.record_event(conn, "chat_message", "assignment", aid, speaker="main")


def main_after_run(
    ctx: Context, conn: sqlite3.Connection, run_id: int, aid: int, status: str, error: str | None
) -> None:
    """After every run Main reports in the chat; after a failure Main decides how to
    recover (REQUIREMENTS §4.12.0, §4.12.1). LINJA only limits retries per day and
    falls back to plain words when Main itself cannot be reached."""
    if status != "failed":
        facts = [("Run result", json.dumps({"status": status}, ensure_ascii=False)),
                 ("Summary LINJA compiled", _run_summary(conn, aid, run_id, status))]  # fmt: skip
        d = main_decides(ctx, conn, run_id, aid, "run_finished", ["finish"], "finish", 0, facts, quiet=True)
        if not d.by_main or not d.report.strip():
            _main_says(conn, aid, run_id, _run_summary(conn, aid, run_id, status))
        return
    err = (error or "").strip()
    since = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    tries = conn.execute(
        "SELECT COUNT(*) FROM event WHERE type = 'auto_retry' AND entity_id = ? AND at >= ?", (aid, since)
    ).fetchone()[0]
    orch = make_orchestrator(ctx, conn)
    can_continue = orch.revisable(aid) is not None
    allowed = ["stop"]
    if tries < MAX_AUTO_RETRIES:  # guard rail: the student's quota is not burnt in a loop
        allowed = ["continue_from_version", "retry", "stop"] if can_continue else ["retry", "stop"]
    hint = classify_failure(err)  # a hint for Main, not the decision
    suggested = "stop" if hint == "needs_student" or allowed == ["stop"] else allowed[0]
    facts = [
        ("The error", err[:3000] or "(no message)"),
        ("LINJA's hint", json.dumps({"kind": hint, "automatic_retries_today": tries,
                                     "max_per_day": MAX_AUTO_RETRIES, "has_ai_version": can_continue})),
        ("Recent activity", activity_digest(conn, aid)),
    ]  # fmt: skip
    d = main_decides(ctx, conn, run_id, aid, "run_failed", allowed, suggested, 0, facts)
    if d.action == "stop":
        return
    try:
        if d.action == "continue_from_version":
            orch.enqueue_revision(aid)
        else:
            orch.enqueue(aid)
    except Exception as exc:  # noqa: BLE001 - explain instead of failing silently
        _main_says(conn, aid, run_id, tr_("main.failed.gaveUp", error=f"{err[:200]}; {exc}"[:300], n=tries))
        return
    db.record_event(conn, "auto_retry", "assignment", aid, run_id=run_id, kind=hint, action=d.action)


def tr_(key: str, **params: Any) -> str:
    from linja.i18n import t as tr

    return tr(key, **params)


def main_decides(
    ctx: Context,
    conn: sqlite3.Connection,
    run_id: int,
    aid: int,
    node: str,
    allowed: list[str],
    suggested: str,
    rounds_left: int,
    facts: list[tuple[str, str]],
    quiet: bool = False,
) -> Any:
    """Main judges one step with the AI chosen for Main, tells the student in the chat,
    leaves instructions for the Solver and closes settled to-dos (REQUIREMENTS §4.12.0).
    When Main cannot be reached LINJA keeps its default and says so (unless ``quiet``)."""
    from linja.i18n import t as tr
    from linja.roles import main as main_role

    cfg = ctx.load_config()
    open_items = conn.execute(
        "SELECT id, level, body FROM todo WHERE assignment_id = ? AND status = 'open' ORDER BY id", (aid,)
    ).fetchall()
    if open_items:
        facts = [*facts, ("Open to-do items (id: text)",
                          "\n".join(f"{t['id']}: [{t['level']}] {t['body']}" for t in open_items))]  # fmt: skip
    try:
        d = main_role.decide(
            ctx.backend(cfg, "main", gate=False), node, allowed, suggested, rounds_left, facts,
            student_context(ctx, conn, aid), tr("ai.output_language"),
        )  # fmt: skip
    except Exception as err:  # noqa: BLE001 - never let a failed judgement stop the relay
        db.record_event(conn, "main_report_failed", "run", run_id, node=node, error=str(err)[:200])
        if not quiet:
            _main_says(conn, aid, run_id, tr("main.fallback", node=tr(f"main.node.{node}"),
                                             action=tr(f"main.action.{suggested}"), error=str(err)[:200]))  # fmt: skip
        return main_role.Decision(suggested, by_main=False)
    if d.action not in allowed:
        d.action = suggested
    if d.report.strip():
        _main_says(conn, aid, run_id, d.report.strip())
    orders = d.solver_instructions.strip()
    if orders and d.action in ("revise", "continue_from_version", "retry"):
        conn.execute(
            "INSERT INTO chat_message (assignment_id, speaker, kind, body, run_id, created_at) "
            "VALUES (?, 'main', 'instruction', ?, ?, ?)",
            (aid, orders[:MAX_CHAT_CHARS], run_id, db.utcnow()),
        )
    ids = {int(t["id"]) for t in open_items}
    for tid in d.resolved_todos:
        if tid in ids:
            todos.resolve(conn, tid)
    if d.resolved_todos:
        todos.write_todo_md(conn, aid)
    return d


def _run_summary(conn: sqlite3.Connection, aid: int, run_id: int, status: str) -> str:
    from linja.i18n import t as tr

    a = conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()
    rdir = Path(a["dir"]) / ".linja" / "runs" / str(run_id)
    parts = [tr(f"main.done.{status}") if status in ("done", "partial", "blocked") else status]
    for name in ("status-r2.json", "status-r3.json", "status.json"):
        f = rdir / name
        if f.is_file():
            try:
                rep = json.loads(f.read_text(encoding="utf-8-sig"))
            except json.JSONDecodeError:
                break
            if rep.get("summary"):
                parts.append(str(rep["summary"]))
            left = [
                str(u.get("item"))
                for u in (rep.get("unfinished") or []) + (rep.get("needs_user") or [])
                if isinstance(u, dict)
            ]
            if left:
                parts.append(tr("main.done.left", items="; ".join(left[:6])))
            break
    return "\n".join(parts)


def activity_digest(conn: sqlite3.Connection, aid: int) -> str:
    """What the Solver needs to answer "what went wrong?" (REQUIREMENTS §4.12)."""
    lines = []
    for r in conn.execute(
        "SELECT id, status, step, error, started_at, finished_at FROM run WHERE assignment_id = ? "
        "ORDER BY id DESC LIMIT 4",
        (aid,),
    ):
        lines.append(
            f"run {r['id']}: {r['status']} at step {r['step']}" + (f"; error: {r['error'][:400]}" if r["error"] else "")
        )
    run_ids = [r[0] for r in conn.execute("SELECT id FROM run WHERE assignment_id = ?", (aid,))]
    if run_ids:
        marks = ",".join("?" for _ in run_ids)
        for e in conn.execute(
            f"SELECT type, payload, at FROM event WHERE entity = 'run' AND entity_id IN ({marks}) AND type IN "
            "('revision_failed', 'revision_skipped_limit', 'library_download_failed', "
            "'referenced_file_failed', 'quotes_rejected') ORDER BY id DESC LIMIT 8",
            run_ids,
        ):
            lines.append(f"{e['at']} {e['type']}: {e['payload'][:300]}")
    return "\n".join(lines) or "(no runs yet)"


def main_narrates(conn: sqlite3.Connection, aid: int, run_id: int, what: str, d: dict[str, Any]) -> None:
    """Main tells the student, in the chat, what each agent just did (owner,
    2026-11-17: the chat should carry more)."""
    from linja.i18n import t as tr

    def items(xs: list[str]) -> str:
        return tr("main.sep").join(x for x in xs if x) or tr("main.none")

    if what == "solved":
        return  # Main's decision at that step reports instead (main_decides)
    if what == "analyzed" and str(d.get("report") or "").strip():
        _main_says(conn, aid, run_id, str(d["report"]))
        return
    if what == "analyzed":
        text = tr(
            "main.progress.analyzed",
            category=d["category"],
            summary=d["summary"],
            deliverables=items(d["deliverables"]),
            materials=d["materials"],
            policy=d["policy"],
        )
        if d["human_only"]:
            text += "\n" + tr("main.progress.humanOnly", items=items(d["human_only"]))
        if not d["can_start"]:
            text += "\n" + tr("main.progress.cannotStart", reason=d["reason"])
    elif what == "ai_statement":
        sample = str(d.get("sample") or "").strip()
        text = tr("main.aiStatement.ask")
        if sample:
            text += (
                "\n\n" + tr("main.aiStatement.sample") + "\n\n" + "\n".join(f"> {line}" for line in sample.splitlines())
            )
    elif what == "files_found":
        text = tr(
            "main.progress.filesFound",
            items="\n".join(
                f"- {f['name']}"
                + (f" ({f['where']})" if f.get("where") else "")
                + (f": {f['why']}" if f.get("why") else "")
                for f in d["files"]
            ),
        )
    elif what == "solved":
        text = tr("main.progress.solved", round=d["round"], status=d["status"], summary=d["summary"] or "-")
        if d["left"]:
            text += "\n" + tr("main.done.left", items=items(d["left"]))
        if d["problems"]:
            text += "\n" + tr("main.progress.problems", items=items(d["problems"]))
        if d["failure"]:
            text += "\n" + tr("main.progress.failure", failure=d["failure"][:300])
    else:
        return
    _main_says(conn, aid, run_id, text)


# ----------------------------------------------- reading files inside LINJA

VIEW_AREAS = {"attachments": ("source", "attachments"), "ai": ("ai",), "mine": ("mine",), "learn": ("learn",)}


def _area_root(conn: sqlite3.Connection, aid: int, area: str) -> Path:
    row = conn.execute("SELECT dir FROM assignment WHERE id = ?", (aid,)).fetchone()
    if row is None:
        raise NotFound(f"assignment {aid}")
    if area not in VIEW_AREAS:
        raise ValueError(f"unknown area {area!r}")
    return Path(row["dir"]).joinpath(*VIEW_AREAS[area])


def area_files(conn: sqlite3.Connection, aid: int, area: str) -> list[dict[str, Any]]:
    """Files of one area of an assignment folder, for the viewer's file lists."""
    root = _area_root(conn, aid, area)
    if not root.is_dir():
        return []
    skip = {".linja-scratch", "__pycache__", ".ipynb_checkpoints", "_miktex"}
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and not any(part in skip for part in p.relative_to(root).parts):
            out.append({"path": p.relative_to(root).as_posix(), "size": p.stat().st_size})
        if len(out) >= 500:
            break
    return out


def view_path(conn: sqlite3.Connection, kind: str, item_id: int, area: str = "", rel: str = "") -> Path:
    """A file the viewer may show: a downloaded library file, or a file inside one
    area of an assignment folder. Paths are resolved and must stay inside."""
    if kind == "library":
        row = conn.execute("SELECT path FROM course_file WHERE id = ?", (item_id,)).fetchone()
        if row is None or not row["path"]:
            raise NotFound(f"library file {item_id}")
        path = Path(row["path"])
    elif kind == "assignment":
        root = _area_root(conn, item_id, area).resolve()
        path = (root / rel).resolve()
        if not path.is_relative_to(root):
            raise ValueError("path outside the assignment folder")
    else:
        raise ValueError(f"unknown kind {kind!r}")
    if not path.is_file():
        raise NotFound("file not found")
    return path


MAX_VIEW_TEXT = 400_000


def view_text(path: Path) -> dict[str, Any]:
    """Text of a document for the viewer (Word, PDF fallback, notebooks)."""
    from linja.workspace.extract import extract_text

    suffix = path.suffix.lower()
    if suffix == ".ipynb":
        return {"text": _notebook_markdown(path), "format": "markdown"}
    if suffix in (".md", ".markdown"):
        return {"text": path.read_text("utf-8", errors="replace")[:MAX_VIEW_TEXT], "format": "markdown"}
    if suffix in (".pdf", ".docx"):
        return {"text": extract_text(path).text[:MAX_VIEW_TEXT], "format": "plain"}
    text = path.read_text("utf-8", errors="replace")[:MAX_VIEW_TEXT]
    return {"text": text, "format": "code"}


def _notebook_markdown(path: Path) -> str:
    """A notebook as Markdown: markdown cells as they are, code in fenced blocks,
    text outputs as plain blocks (images are left out)."""
    try:
        nb = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    lang = (nb.get("metadata", {}).get("kernelspec", {}) or {}).get("language", "python")
    out = []
    for cell in nb.get("cells", []):
        src = "".join(cell.get("source", []))
        if cell.get("cell_type") == "markdown":
            out.append(src)
            continue
        out.append(f"```{lang}\n{src}\n```")
        for o in cell.get("outputs", []) or []:
            text = "".join(o.get("text", []) or o.get("data", {}).get("text/plain", []) or [])
            if text.strip():
                out.append(f"```text\n{text[:4000]}\n```")
    return "\n\n".join(out)[:MAX_VIEW_TEXT]


# ------------------------------------------------- learning units (REQUIREMENTS §4.10.0)


def _units_call(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except LookupError as err:
        raise NotFound(str(err)) from err


def course_units(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    """The course workspace's unit list. The first time, Main proposes the units."""
    from linja.learning import units

    _course(conn, course_id)
    if conn.execute("SELECT 1 FROM learning_unit WHERE course_id = ? LIMIT 1", (course_id,)).fetchone() is None:
        units.apply_proposal(conn, course_id)
    return units.listing(conn, course_id)


def propose_units(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    """The "重新提议" button: Main redoes the units the student has not edited."""
    from linja.learning import units

    _course(conn, course_id)
    units.apply_proposal(conn, course_id)
    return units.listing(conn, course_id)


def create_unit(conn: sqlite3.Connection, course_id: int, title: str) -> dict[str, Any]:
    from linja.learning import units

    _course(conn, course_id)
    uid = units.create(conn, course_id, title)
    return units.listing(conn, course_id) | {"created": uid}


def _unit_course(conn: sqlite3.Connection, unit_id: int) -> int:
    row = conn.execute("SELECT course_id FROM learning_unit WHERE id = ?", (unit_id,)).fetchone()
    if row is None:
        raise NotFound(f"unit {unit_id}")
    return int(row["course_id"])


def rename_unit(conn: sqlite3.Connection, unit_id: int, title: str) -> dict[str, Any]:
    from linja.learning import units

    course_id = _unit_course(conn, unit_id)
    units.rename(conn, unit_id, title)
    return units.listing(conn, course_id)


def set_unit_parts(conn: sqlite3.Connection, unit_id: int, parts: list[dict[str, Any]]) -> dict[str, Any]:
    from linja.learning import units

    course_id = _unit_course(conn, unit_id)
    units.set_parts(
        conn,
        unit_id,
        [units.Part(int(p["file_id"]), p.get("page_from"), p.get("page_to")) for p in parts],
    )
    return units.listing(conn, course_id)


def delete_unit(conn: sqlite3.Connection, unit_id: int) -> dict[str, Any]:
    from linja.learning import units

    course_id = _unit_course(conn, unit_id)
    units.delete(conn, unit_id)
    return units.listing(conn, course_id)


def order_units(conn: sqlite3.Connection, course_id: int, ids: list[int]) -> dict[str, Any]:
    from linja.learning import units

    _course(conn, course_id)
    units.reorder(conn, course_id, ids)
    return units.listing(conn, course_id)


def _unit_questions(conn: sqlite3.Connection, unit_id: int) -> list[int]:
    from linja.learning import units

    kps = _units_call(lambda: units.unit_point_ids(conn, unit_id))
    if not kps:
        return []
    marks = ",".join("?" for _ in kps)
    return [
        int(r[0])
        for r in conn.execute(
            f"SELECT id FROM question WHERE retired = 0 AND knowledge_point_id IN ({marks}) ORDER BY id", kps
        )
    ]


def unit_knowledge(conn: sqlite3.Connection, unit_id: int) -> dict[str, Any]:
    """The knowledge points of one unit, in the order of the material."""
    from linja.learning import units

    kps = _units_call(lambda: units.unit_point_ids(conn, unit_id))
    if not kps:
        return {"points": []}
    marks = ",".join("?" for _ in kps)
    rows = conn.execute(
        "SELECT kp.*, (SELECT COUNT(*) FROM question q WHERE q.knowledge_point_id = kp.id AND q.retired = 0) "
        "AS questions, EXISTS (SELECT 1 FROM point_skip s WHERE s.knowledge_point_id = kp.id) AS skipped "
        f"FROM knowledge_point kp WHERE kp.id IN ({marks}) ORDER BY kp.chapter, kp.id",
        kps,
    ).fetchall()
    keys = ("id", "title", "body", "importance", "source_hint", "questions", "chapter", "origin", "skipped")
    trs = translate.point_translations(conn, rows)
    return {"points": [{k: r[k] for k in keys} | {"tr": trs.get(int(r["id"]))} for r in rows]}


def unit_mistakes(conn: sqlite3.Connection, unit_id: int) -> list[dict[str, Any]]:
    course_id = _unit_course(conn, unit_id)
    ids = set(_unit_questions(conn, unit_id))
    return [m for m in mistakes(conn, course_id) if int(m["id"]) in ids]


def unit_practice(conn: sqlite3.Connection, unit_id: int, count: int) -> int:
    """The "练这个单元" button: due reviews first, then questions never answered, then the rest."""
    from linja.learning import practice

    course_id = _unit_course(conn, unit_id)
    ids = _unit_questions(conn, unit_id)
    if not ids:
        raise Conflict("this unit has no questions yet")
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT q.id, (ri.question_id IS NOT NULL AND ri.graduated = 0 AND ri.due_at <= ?) AS due, "
        "EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id) AS seen "
        f"FROM question q LEFT JOIN review_item ri ON ri.question_id = q.id WHERE q.id IN ({marks})",
        (db.utcnow(), *ids),
    ).fetchall()
    ranked = sorted(rows, key=lambda r: (not r["due"], bool(r["seen"]), r["id"]))
    title = conn.execute("SELECT title FROM learning_unit WHERE id = ?", (unit_id,)).fetchone()["title"]
    return practice.create(conn, "chapter", course_id, [int(r["id"]) for r in ranked[:count]], title)


def set_file_category(conn: sqlite3.Connection, file_id: int, category: str) -> dict[str, Any]:
    """REQUIREMENTS §4.10.0 资料分类由用户决定."""
    from linja.library.sync import library_root, set_category

    row = conn.execute("SELECT course_id FROM course_file WHERE id = ?", (file_id,)).fetchone()
    if row is None:
        raise NotFound(f"file {file_id}")
    course = _course(conn, int(row["course_id"]))
    return set_category(conn, file_id, category, library_root(Path(course["dir"])))


# ------------------------------------------------- the prompt compiler (ARCHITECTURE 9.1)


def clean_versions(ctx: Context) -> int:
    """AI versions archived with a tool's caches (a venv, a uv cache, installed packages; found
    2026-11-28 with 59009 files in one version) lose them, once, when the backend starts. The
    student's own versions are never touched (AGENTS.md rule 10). Returns how many were cleaned."""
    from linja.roles.orchestrator import drop_tool_dirs, manifest_of

    conn = ctx.connect()
    cleaned = 0
    try:
        for r in conn.execute(
            "SELECT ar.id, ar.path, a.dir FROM artifact ar JOIN assignment a ON a.id = ar.assignment_id "
            "WHERE ar.origin = 'ai'"
        ).fetchall():
            vdir = Path(r["path"])
            if not vdir.is_dir() or not vdir.resolve().is_relative_to(Path(r["dir"]).resolve()):
                continue
            try:
                gone = drop_tool_dirs(vdir)
            except OSError:
                log.exception("could not clean the version %s", vdir)
                continue
            if gone:
                conn.execute(
                    "UPDATE artifact SET manifest_json = ? WHERE id = ?", (json.dumps(manifest_of(vdir)), r["id"])
                )
                db.record_event(conn, "version_cleaned", "artifact", int(r["id"]), folders=gone)
                cleaned += 1
    finally:
        conn.close()
    return cleaned


def _lay_out_lessons(conn: sqlite3.Connection, course_id: int) -> None:
    """A course of one's own shows its lessons as folders (课程/, REQUIREMENTS §4.15 整理好的视图): laid out
    again whenever they are cut again (2026-11-28: a recut while a book was read left the view of an old
    cut of 4 lessons beside 32 in LINJA)."""
    from linja.selfcourse import view

    row = conn.execute("SELECT source FROM course WHERE id = ?", (course_id,)).fetchone()
    if row is None or row["source"] != "self":
        return
    try:
        view.rebuild(conn, course_id)
    except OSError:  # the lessons stand; the folders follow on the next look at the course
        log.exception("could not lay out the lessons of course %s", course_id)


def prepare_course(ctx: Context, conn: sqlite3.Connection, course_id: int, force: bool = False) -> None:
    """Before the Coach learns a course: its subject, its material in study order, and
    descriptions of its labs. Each step falls back to rules when the model fails."""
    from linja.learning import compiler

    cfg = ctx.load_config()

    def main() -> Any:
        return ctx.backend(cfg, "main")

    compiler.ensure_subject(conn, course_id, main, force=force)
    if force or compiler.needs_organizing(conn, course_id):
        compiler.organize(conn, course_id, main)
    # Lessons of about 40 minutes for every course (REQUIREMENTS §4.15), cut again only when
    # the material changed; without a usable Coach the rules cut them.
    from linja import usage
    from linja.selfcourse import lessons

    held = None if force else usage.blocked(conn, cfg, "background", "coach")
    cut_before = conn.execute("SELECT 1 FROM job_mark WHERE key = ?", (f"lessons:{course_id}",)).fetchone()
    if held and cut_before:
        # Background work gives way to the limit: the lessons there are kept (a rules cut would
        # replace the Coach's) and cut again when the limit lets go, the change still unmarked.
        usage.note_blocked(conn, f"lessons:{course_id}", held)
    else:
        coach = None
        if not held:
            try:
                coach = ctx.backend(cfg, "coach")
            except Exception:  # noqa: BLE001 - no model: the rules cut the lessons
                coach = None
        if lessons.cut_if_changed(conn, course_id, coach, language_name(default_language())):
            _lay_out_lessons(conn, course_id)
    try:
        compiler.write_lab_briefs(conn, course_id, ctx.backend(cfg, "coach"), language_name(default_language()))
    except Exception as err:  # noqa: BLE001 - descriptions are extra; the batch goes on
        db.record_event(conn, "lab_brief_failed", "course", course_id, error=f"{type(err).__name__}: {err}"[:300])


def subjects_list() -> list[dict[str, str]]:

    areas = prompts.areas()
    return [
        {
            "id": s["id"],
            "en": s["en"],
            "zh": s["zh"],
            "area_en": areas[s["area"]]["en"],
            "area_zh": areas[s["area"]]["zh"],
        }
        for s in prompts.subjects()
    ]


def course_subject(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    from linja.learning import compiler

    return compiler.subject_view(_course(conn, course_id))


def set_course_subject(conn: sqlite3.Connection, course_id: int, subject: str, secondary: list[str]) -> dict[str, Any]:
    from linja.learning import compiler

    _course(conn, course_id)
    return compiler.set_subject(conn, course_id, subject, secondary)


def organize_course(ctx: Context, course_id: int) -> None:
    """ "让 Main 重新整理": subject (unless the student chose it), order, units, lab notes."""
    _in_background(ctx, f"linja-organize-{course_id}", lambda c: prepare_course(ctx, c, course_id, force=True))


def course_labs(conn: sqlite3.Connection, course_id: int) -> list[dict[str, Any]]:
    from linja.learning import compiler

    _course(conn, course_id)
    return compiler.lab_briefs(conn, course_id)


def rewrite_lab_brief(ctx: Context, course_id: int, folder: str) -> None:
    from linja.learning import compiler

    cfg = ctx.load_config()
    _in_background(
        ctx,
        f"linja-lab-{course_id}",
        lambda c: compiler.write_lab_briefs(
            c,
            course_id,
            ctx.backend(cfg, "coach"),
            language_name(default_language()),
            only=folder,
        ),
    )
