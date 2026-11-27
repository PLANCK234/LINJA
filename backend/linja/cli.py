"""Command line for M1: ``linja init | login | logout | sync | list | run | todo``.

The CLI is a thin client over the same modules the API (M3) will use. All
user-facing text comes from the i18n catalog.
"""

from __future__ import annotations

import argparse
import getpass
import os
import socket
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from linja import usage
from linja.backends.cli_codex import CodexBackend
from linja.core import db, todos
from linja.core.locks import LockBusy, assignment_lock, take_solver_slot
from linja.core.states import STARTABLE, State, TransitionError
from linja.i18n import set_default_language, set_language, t
from linja.packs import loader
from linja.roles.orchestrator import Orchestrator, recover_interrupted
from linja.scheduler.sync import SyncAuthError
from linja.settings import config as cfgmod
from linja.settings import secrets
from linja.sources import local
from linja.sources.canvas_api import CanvasClient, CanvasError, origin_of


def _out(msg: str = "") -> None:
    print(msg)


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def local_time(utc_iso: str | None) -> str:
    """Stored in UTC, shown in the user's local zone (AGENTS.md code rules)."""
    if not utc_iso:
        return t("cli.no_due")
    dt = datetime.fromisoformat(utc_iso)  # accepts the trailing Z since Python 3.11
    return dt.astimezone().strftime("%Y-%m-%d %H:%M")


def _conn() -> sqlite3.Connection:
    return db.connect(cfgmod.data_dir() / "linja.db")


def _client(cfg: cfgmod.Config) -> CanvasClient | None:
    if not cfg.canvas.base_url:
        _err(t("cli.not_initialized"))
        return None
    host = origin_of(cfg.canvas.base_url).removeprefix("https://")
    secret = secrets.get(secrets.canvas_secret_name(host, cfg.canvas.auth))
    if not secret:
        _err(t("cli.not_logged_in"))
        return None
    return CanvasClient(cfg.canvas.base_url, cfg.canvas.auth, secret)


def _packs_dir(cfg: cfgmod.Config) -> Path:
    return Path(cfg.packs_dir).expanduser() if cfg.packs_dir else loader.default_packs_dir()


# ----------------------------------------------------------------- commands


def cmd_init(args: argparse.Namespace) -> int:
    cfg = cfgmod.load()
    try:
        cfg.canvas.base_url = origin_of(args.canvas_url)
    except ValueError:
        _err(t("cli.bad_url"))
        return 2
    cfg.canvas.auth = args.auth
    if args.workspace:
        cfg.workspace = str(Path(args.workspace).expanduser().resolve())
    if args.trigger:
        cfg.trigger = args.trigger
    if args.model is not None:
        cfg.backend.model = args.model or None
    if args.packs_dir:
        cfg.packs_dir = str(Path(args.packs_dir).expanduser().resolve())
    path = cfgmod.save(cfg)
    _out(t("cli.init_done", path=path, workspace=cfg.workspace))
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    cfg = cfgmod.load()
    if not cfg.canvas.base_url:
        _err(t("cli.not_initialized"))
        return 2
    prompt = t("cli.prompt_token") if cfg.canvas.auth == "token" else t("cli.prompt_cookie")
    secret = getpass.getpass(prompt)
    if not secret.strip():
        _err(t("cli.empty_secret"))
        return 2
    client = CanvasClient(cfg.canvas.base_url, cfg.canvas.auth, secret)
    try:
        n = len(client.list_courses())
    except CanvasError as err:
        _err(t("cli.login_failed", detail=str(err)))
        return 1
    secrets.set(secrets.canvas_secret_name(client.host, cfg.canvas.auth), secret)
    _out(t("cli.login_ok", courses=n))
    return 0


def cmd_logout(args: argparse.Namespace) -> int:
    cfg = cfgmod.load()
    if cfg.canvas.base_url:
        host = origin_of(cfg.canvas.base_url).removeprefix("https://")
        secrets.delete(secrets.canvas_secret_name(host, cfg.canvas.auth))
    _out(t("cli.logout_done"))
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    cfg = cfgmod.load()
    client = _client(cfg)
    if client is None:
        return 2
    conn = _conn()
    _out(t("cli.sync_start"))
    try:
        # Same path as the service: course library with Main's classifier, learning batches.
        from linja import services

        courses = set(args.course) if args.course else None
        rep = services.sync(services.Context(data_dir=cfgmod.data_dir()), conn, courses)
    except SyncAuthError:
        _err(t("cli.sync_auth_failed"))
        return 1
    except CanvasError as err:
        _err(t("cli.sync_failed", detail=str(err)))
        return 1
    _out(t("cli.sync_done", courses=rep.courses, new=rep.new, changed=rep.changed, unchanged=rep.unchanged))
    _out(t("cli.sync_files", attachments=rep.attachments, materials=rep.materials))
    for p in rep.problems:
        _out(t("cli.sync_problem", detail=p))
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    cfg = cfgmod.load()
    text = args.text or ""
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8", errors="replace")
    try:
        aid = local.add_assignment(
            _conn(),
            cfg.workspace_path,
            args.title,
            text,
            [Path(f) for f in args.file or []],
            cfg.trigger,
            args.course or local.DEFAULT_COURSE,
            args.due,
        )
    except local.LocalSourceError as err:
        _err(t("cli.add_failed", detail=str(err)))
        return 2
    _out(t("cli.add_done", id=aid))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    conn = _conn()
    sql = (
        "SELECT a.id, a.title, a.due_at, a.state, c.code, "
        "(SELECT COUNT(*) FROM todo t WHERE t.assignment_id = a.id AND t.status = 'open' AND t.level = 'blocking') "
        "AS blocking FROM assignment a JOIN course c ON c.id = a.course_id"
    )
    params: tuple[str, ...] = ()
    if args.course:
        sql += " WHERE c.external_id = ?"
        params = (args.course,)
    sql += " ORDER BY a.due_at IS NULL, a.due_at"
    rows = list(conn.execute(sql, params))
    if not rows:
        _out(t("cli.list_empty"))
        return 0
    for r in rows:
        flag = t("cli.list_needs_you", n=r["blocking"]) if r["blocking"] else ""
        state = t("state." + r["state"])
        _out(f"{r['id']:>5}  {local_time(r['due_at']):<16}  {state:<8}  {r['code']}  {r['title']}  {flag}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    cfg = cfgmod.load()
    conn = _conn()
    row = conn.execute("SELECT id, title, state FROM assignment WHERE id = ?", (args.assignment,)).fetchone()
    if row is None:
        _err(t("cli.no_such_assignment", id=args.assignment))
        return 2
    packs_dir = _packs_dir(cfg)
    if "general" not in loader.available(packs_dir):
        _err(t("cli.no_general_pack", path=packs_dir))
        return 2
    scratch = cfgmod.data_dir() / "work"
    reason = usage.blocked(conn, cfg, "start")
    if reason:
        _err(t(f"cli.limit.{reason}"))
        return 2
    raw = CodexBackend(scratch, cfg.backend.model, cfg.backend.chat_timeout_s)
    model = cfg.backend.model or usage.codex_default_model()
    main_ai = usage.Metered(raw, _conn, "main", "codex", model)
    solver_ai = usage.Metered(raw, _conn, "solver", "codex", model)
    canvas = _client(cfg)  # optional: without a login, referenced course files become TODOs

    def fetch_file(ref: str, dest: Path) -> Path:
        assert canvas is not None
        return canvas.download(canvas.get_file(ref), dest)

    try:
        with assignment_lock(cfgmod.data_dir(), args.assignment):
            n = recover_interrupted(conn, cfgmod.data_dir(), held=args.assignment)
            if n:
                _out(t("cli.recovered", n=n))
            row = conn.execute("SELECT state FROM assignment WHERE id = ?", (args.assignment,)).fetchone()
            if State(row["state"]) not in STARTABLE:
                _err(t("cli.cannot_start", state=t("state." + row["state"])))
                return 2
            _out(t("cli.run_start"))
            work_name, slot = take_solver_slot(cfgmod.data_dir())
            orch = Orchestrator(
                conn,
                main_ai,
                solver_ai,
                packs_dir,
                scratch,
                args.timeout or cfg.backend.solver_timeout_s,
                fetch_file if canvas is not None else None,
                cfg.backend.max_run_tokens,
                cfg.backend.max_run_minutes,
                work_name=work_name,
            )
            with slot:
                if not args.fresh and orch.resumable(args.assignment) is not None:
                    _out(t("cli.run_resume"))
                outcome = orch.run(args.assignment, fresh=args.fresh)
    except LockBusy as err:
        _err(t("cli.locked", path=str(err)))
        return 1
    except TransitionError as err:
        _err(t("cli.cannot_start", state=str(err)))
        return 2
    _out(t("cli.run_result." + outcome.state.value, version=outcome.version or "-"))
    if outcome.message and outcome.state in (State.BLOCKED, State.FAILED):
        _out(t("cli.run_reason", reason=outcome.message))
    blocking = [r for r in todos.open_todos(conn, args.assignment) if r["level"] == "blocking"]
    if blocking:
        _out(t("cli.run_todos", n=len(blocking)))
    return 0 if outcome.state in (State.READY, State.READY_PARTIAL, State.BLOCKED) else 1


def cmd_show(args: argparse.Namespace) -> int:
    conn = _conn()
    a = conn.execute(
        "SELECT a.*, c.code FROM assignment a JOIN course c ON c.id = a.course_id WHERE a.id = ?", (args.assignment,)
    ).fetchone()
    if a is None:
        _err(t("cli.no_such_assignment", id=args.assignment))
        return 2
    _out(f"{a['code']}  {a['title']}")
    _out(t("cli.show_state", state=t("state." + a["state"]), due=local_time(a["due_at"])))
    _out(t("cli.show_dir", path=a["dir"]))
    for v in conn.execute(
        "SELECT version, origin, path, created_at FROM artifact WHERE assignment_id = ? ORDER BY id", (a["id"],)
    ):
        _out(t("cli.show_version", origin=v["origin"], version=v["version"], at=local_time(v["created_at"])))
    open_items = todos.open_todos(conn, a["id"])
    blocking = sum(1 for x in open_items if x["level"] == "blocking")
    _out(t("cli.show_todos", blocking=blocking, info=len(open_items) - blocking))
    return 0


def cmd_todo(args: argparse.Namespace) -> int:
    conn = _conn()
    if args.action == "done":
        if args.id is None:
            _err(t("cli.todo_need_id"))
            return 2
        ok = todos.resolve(conn, args.id)
        if ok:
            aid = conn.execute("SELECT assignment_id FROM todo WHERE id = ?", (args.id,)).fetchone()["assignment_id"]
            if aid is not None:
                todos.write_todo_md(conn, aid)
        _out(t("cli.todo_resolved") if ok else t("cli.todo_not_open", id=args.id))
        return 0 if ok else 1
    rows = todos.open_todos(conn)
    if not rows:
        _out(t("cli.todo_empty"))
        return 0
    for r in rows:
        where = f"{r['course_code']} {r['assignment_title']}" if r["assignment_title"] else t("cli.todo_global")
        level = t(f"todo.level.{r['level']}")
        _out(f"[{r['id']}] {level} | {where} | {local_time(r['due_at'])}")
        _out(f"    {todos.shown(r)['body']}")
        if r["excerpt"]:
            for line in str(r["excerpt"]).splitlines():
                _out(f"    > {line}")
            if r["source_ref"]:
                _out(f"    > —— {r['source_ref']}")
    return 0


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def cmd_serve(args: argparse.Namespace) -> int:
    """`linja serve`: the backend on its own, no desktop shell needed (ARCHITECTURE §1, §13)."""
    import json
    import secrets as pysecrets

    import uvicorn

    from linja.api.app import create_app
    from linja.services import default_context

    if os.environ.get("LINJA_PACKAGED") and sys.platform != "win32":
        _login_shell_path()
    env_token = os.environ.get("LINJA_API_TOKEN")
    if args.host not in LOOPBACK and not env_token:
        # §13: listening beyond this machine requires an explicitly configured token.
        _err(t("cli.serve_needs_token"))
        return 2
    token = env_token or pysecrets.token_urlsafe(32)
    ctx = default_context()
    run_dir = ctx.data_dir / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    info = run_dir / "api.json"
    running = _running_backend(info)
    if running:
        _out(t("cli.serve_running", url=running))
        return 0
    try:
        sock = listen(args.host, args.port)
    except PortBusy as err:
        _err(t("cli.serve_port_busy", port=err.port, reason=err.reason))
        return 2
    port = sock.getsockname()[1]
    if args.port is None and port != DEFAULT_PORT:
        _out(t("cli.serve_port_moved", wanted=DEFAULT_PORT, port=port))
    host = f"[{args.host}]" if ":" in args.host else args.host
    url = f"http://{host}:{port}"
    # Written only once the port is ours, so api.json never points at a port someone else holds.
    info.write_text(json.dumps({"url": url, "token": token}), encoding="utf-8")
    try:
        info.chmod(0o600)  # owner-only where the platform supports it
    except OSError:
        pass
    _out(t("cli.serve_start", url=url, info=info))
    try:
        web = Path(__file__).resolve().parents[2] / "apps" / "web" / "dist"
        app = create_app(ctx, token, dashboard_dir=web if web.is_dir() else None)
        # uvicorn serves the socket it is given (Server.run(sockets=...), uvicorn 0.54 source).
        config = uvicorn.Config(app, host=args.host, port=port, log_level="warning")
        uvicorn.Server(config).run(sockets=[sock])
    finally:
        sock.close()
        info.unlink(missing_ok=True)
    return 0


DEFAULT_PORT = 8765


class PortBusy(Exception):
    def __init__(self, port: int, reason: str) -> None:
        super().__init__(f"port {port}: {reason}")
        self.port, self.reason = port, reason


def listen(host: str, port: int | None) -> socket.socket:
    """Take the port before telling anyone about it (ARCHITECTURE §13). With no port asked for,
    8765 is the first choice and any free port the next: another program holding 8765 left
    LINJA unable to start on a friend's Mac (2026-11-26). Windows also refuses ports it has
    reserved for itself (WSAEACCES), which is treated the same way."""
    wanted = DEFAULT_PORT if port is None else port
    try:
        return _bind(host, wanted)
    except OSError as err:
        if port is not None:
            raise PortBusy(port, err.strerror or str(err)) from err
    try:
        return _bind(host, 0)  # the system picks a free one
    except OSError as err:
        raise PortBusy(0, err.strerror or str(err)) from err


def _bind(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            # Without it Windows lets another program bind the same port over us.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined]
        elif sys.platform.startswith("linux"):
            # Linux never lets two listeners share an address with it; it only allows a quick restart.
            # macOS would let us bind 127.0.0.1 under another program's wildcard listener, so not there.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(2048)
    except OSError:
        sock.close()
        raise
    return sock


def _running_backend(info: Path) -> str | None:
    """The address of a backend already serving this data folder, if its token still works."""
    import json
    import urllib.error
    import urllib.request

    try:
        data = json.loads(info.read_text(encoding="utf-8"))
        url, token = str(data["url"]), str(data["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not url.startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:")):
        return None
    request = urllib.request.Request(f"{url}/api/todos", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=3) as response:  # loopback only, checked above
            return url if response.status == 200 else None
    except (OSError, urllib.error.URLError, ValueError):
        return None


def _login_shell_path() -> None:
    """A program started from the Dock or a menu has not read the student's shell profile,
    so `codex` and the like would not be found (ARCHITECTURE §14.1)."""
    import subprocess

    shell = os.environ.get("SHELL") or "/bin/sh"
    mark = "LINJA_PATH="  # profiles print greetings
    try:
        out = subprocess.run(
            [shell, "-ilc", f'printf "\\n{mark}%s\\n" "$PATH"'],
            capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL, check=False,
        ).stdout  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return
    found = [line.removeprefix(mark) for line in out.splitlines() if line.startswith(mark)]
    if found and found[-1].strip():
        parts = [*found[-1].split(os.pathsep), *os.environ.get("PATH", "").split(os.pathsep)]
        os.environ["PATH"] = os.pathsep.join(dict.fromkeys(p for p in parts if p))


def cmd_ai_check(args: argparse.Namespace) -> int:
    """REQUIREMENTS §7 模型体检: LINJA's own tasks on one AI, printed item by item."""
    from linja.services import ai_check_now, default_context

    ctx = default_context()
    conn = ctx.connect()
    try:
        report = ai_check_now(ctx, conn, args.kind, [x for x in args.only.split(",") if x] or None)
    finally:
        conn.close()
    _out(t("cli.check_head", kind=report["kind"], model=report["model"] or "-"))
    for item in report["items"]:
        mark = "OK  " if item["ok"] else "FAIL"
        _out(f"{mark} {item['id']:<10} {item['seconds']:>6.1f}s {item['tokens']:>7} tok  {item['detail']}")
    return 0 if report["ok"] else 1


def cmd_dashboard(args: argparse.Namespace) -> int:
    """Open the Dashboard of a running `linja serve` in the browser. The token goes in
    the URL fragment, which browsers never send to the server."""
    import json
    import webbrowser

    from linja.services import default_context

    info = default_context().data_dir / "run" / "api.json"
    if not info.is_file():
        _err(t("cli.dashboard_not_running"))
        return 2
    data = json.loads(info.read_text(encoding="utf-8"))
    url = f"{data['url']}/#token={data['token']}"
    if args.print_url:
        _out(url)
    else:
        webbrowser.open(url)
        _out(t("cli.dashboard_opened", url=data["url"]))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="linja", description=t("cli.description"))
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init", help=t("cli.help.init"))
    s.add_argument("--canvas-url", required=True)
    s.add_argument("--auth", choices=["token", "cookie"], required=True)
    s.add_argument("--workspace")
    s.add_argument("--trigger", choices=["ask", "manual"])
    s.add_argument("--packs-dir")
    s.add_argument("--model", help=t("cli.help.model"))
    s.set_defaults(fn=cmd_init)
    sub.add_parser("login", help=t("cli.help.login")).set_defaults(fn=cmd_login)
    sub.add_parser("logout", help=t("cli.help.logout")).set_defaults(fn=cmd_logout)
    s = sub.add_parser("sync", help=t("cli.help.sync"))
    s.add_argument("--course", action="append")
    s.set_defaults(fn=cmd_sync)
    s = sub.add_parser("add", help=t("cli.help.add"))
    s.add_argument("--title", required=True)
    s.add_argument("--text")
    s.add_argument("--text-file")
    s.add_argument("--file", action="append")
    s.add_argument("--course")
    s.add_argument("--due", help="2026-12-01T23:59")
    s.set_defaults(fn=cmd_add)
    s = sub.add_parser("list", help=t("cli.help.list"))
    s.add_argument("--course")
    s.set_defaults(fn=cmd_list)
    s = sub.add_parser("run", help=t("cli.help.run"))
    s.add_argument("assignment", type=int)
    s.add_argument("--timeout", type=int)
    s.add_argument("--fresh", action="store_true", help=t("cli.help.fresh"))
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("serve", help=t("cli.help.serve"))
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=None, help=t("cli.help.port"))
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("dashboard", help=t("cli.help.dashboard"))
    s.add_argument("--print-url", action="store_true")
    s.set_defaults(fn=cmd_dashboard)
    s = sub.add_parser("show", help=t("cli.help.show"))
    s.add_argument("assignment", type=int)
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("ai-check", help=t("cli.help.ai_check"))
    s.add_argument("kind", help="codex, deepseek, doubao, gemini, ...")
    s.add_argument("--only", default="", help="reply,json,command,lessons,questions,search,solver")
    s.set_defaults(fn=cmd_ai_check)
    s = sub.add_parser("todo", help=t("cli.help.todo"))
    s.add_argument("action", nargs="?", choices=["list", "done"], default="list")
    s.add_argument("id", nargs="?", type=int)
    s.set_defaults(fn=cmd_todo)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # A real console handles Unicode itself; pipes and files get UTF-8 instead of
        # the legacy Windows code page, which cannot encode Chinese.
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")
    ui = cfgmod.load().ui
    set_language(ui.language)
    set_default_language(ui.default_language)
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args))
    except secrets.SecretError as err:
        _err(t("cli.keychain_error", detail=str(err)))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
