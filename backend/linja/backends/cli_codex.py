"""Codex CLI adapter (ARCHITECTURE §8, ``cli_*``). Thin: build the command, pass the
prompt on stdin, read the ``--json`` event stream as it arrives, enforce a timeout,
collect usage.

Flags verified in M0 against ``codex exec --help`` (codex-cli 0.155.1) and the
official docs (docs/spikes/m0-cli-agent.local.md):

* ``--sandbox read-only`` for Main/Coach/Translator, ``workspace-write`` for the Solver.
* ``-c sandbox_workspace_write.network_access=false`` always. On Windows the
  sandbox did not block every process from the network in M0, so this is a
  best effort and prompt-data isolation (§9) remains the main defence.
* ``--output-schema`` for structured output; LINJA validates the result again.
* Usage comes from ``turn.completed.usage`` in the ``--json`` event stream.

2026-11-19 (docs/spikes/codex-calls.local.md): every call switches off what the user added
to their own Codex setup (connected apps, plugins, MCP servers, computer use, browser,
web search, the ``notify`` program) while keeping their model, reasoning effort and
sandbox settings. Chat calls also lose the shell: they only read the prompt. A chat
answer is returned as soon as ``turn.completed`` arrives; the CLI takes 1-3 s more to
exit, and its folder is handed to the next call only after that.

Codex records every working directory it runs in as a trusted project in the
user's ``~/.codex/config.toml``. All calls therefore use a few fixed scratch
directories (``chat``, ``chat-1``... and the Solver's pool) instead of one per run.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import shlex
import shutil
import subprocess
import threading
import time
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from linja.backends import Activity, BackendError, ChatResult, SolverResult, Usage
from linja.backends.schema_check import validate
from linja.core.locks import FileLock, LockBusy
from linja.workspace.paths import safe_rmtree_within

log = logging.getLogger(__name__)

NETWORK_OFF = "sandbox_workspace_write.network_access=false"
MAX_PROMPT_CHARS = 900_000  # Codex rejects inputs over 1,048,576 characters (seen on a real run)
# Chat calls run concurrently (course chat, assignment chat, Main and Coach of parallel
# runs, the Coach's batch). Enough folders that a chat never waits for one in practice.
CHAT_SLOTS = 8
# docs/spikes/codex-calls.local.md. Written as config overrides, not --disable: an unknown key
# is ignored, so a CLI that renames or drops a feature does not break every call.
OFF_ALWAYS = (
    "apps",
    "plugins",  # the computer-use REPL comes from a plugin even with computer_use off
    "multi_agent",
    "computer_use",
    "browser_use",
    "browser_use_external",
    "in_app_browser",
    "image_generation",
)
OFF_CHAT = ("shell_tool", "unified_exec")
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
# Flags such as -NoProfile may come before -Command.
_POWERSHELL = re.compile(
    r'^"?[^"]*?powershell(?:\.exe)?"?(?:\s+-(?!Command\b)\w+)*\s+-Command\s+(.+)$', re.IGNORECASE | re.DOTALL
)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console popping up under the desktop shell


def parse_usage(jsonl: str) -> Usage:
    total = Usage()
    for line in jsonl.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "turn.completed" and isinstance(ev.get("usage"), dict):
            u = ev["usage"]
            total.add(
                Usage(
                    int(u.get("input_tokens", 0)),
                    int(u.get("cached_input_tokens", 0)),
                    int(u.get("output_tokens", 0)),
                    int(u.get("reasoning_output_tokens", 0)),
                )
            )
    return total


def last_error(jsonl: str) -> str:
    """The most specific failure message in the event stream (``turn.failed`` over
    ``error``). Codex reports model and quota problems there, not on stderr."""
    found = ""
    for line in jsonl.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "turn.failed":
            err = ev.get("error")
            return str(err.get("message") if isinstance(err, dict) else err)[:400]
        if ev.get("type") == "error":
            found = str(ev.get("message", ""))[:400]
    return found


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _codex_candidates() -> list[Path]:
    """Where a Codex that is not on PATH usually is (ARCHITECTURE §8 找 Codex). A program opened
    from the macOS Finder only gets the system PATH, so Homebrew and npm are looked at by hand;
    editors' Codex extensions carry a runnable copy of their own (seen 2026-11-26)."""
    home = Path.home()
    exe = "codex.exe" if os.name == "nt" else "codex"
    found: list[Path] = []
    if os.name == "nt":
        local, roaming = os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")
        if local:
            found.append(Path(local) / "Programs" / "OpenAI" / "Codex" / "bin" / exe)
        if roaming:
            found += [Path(roaming) / "npm" / "codex.cmd", Path(roaming) / "npm" / exe]
    else:
        found += [Path(p) / exe for p in ("/opt/homebrew/bin", "/usr/local/bin")]
        found += [home / ".local" / "bin" / exe, home / ".npm-global" / "bin" / exe]
        found += sorted((home / ".nvm" / "versions" / "node").glob(f"*/bin/{exe}"), reverse=True)
        found += sorted(Path("/Applications/Codex.app/Contents").glob(f"**/{exe}"))  # not tried on a Mac
    for editor in (".vscode", ".vscode-insiders", ".cursor", ".windsurf"):
        found += sorted((home / editor / "extensions").glob(f"openai.chatgpt-*/bin/*/{exe}"), reverse=True)
    return found


def find_codex() -> str | None:
    """The Codex command to run: on PATH, or where installers and editors put it."""
    on_path = shutil.which("codex")
    if on_path:
        return on_path
    return next((str(p) for p in _codex_candidates() if p.is_file()), None)


def codex_desktop_app() -> bool:
    """The Codex desktop app is installed. Its own codex.exe under WindowsApps cannot be run by
    other programs (Access is denied, 2026-11-26), so it only tells the page what to say."""
    if os.name == "nt":
        apps = os.environ.get("LOCALAPPDATA")
        return bool(apps) and any((Path(str(apps)) / "Microsoft" / "WindowsApps").glob("OpenAI.Codex_*"))
    return Path("/Applications/Codex.app").is_dir()


def user_mcp_servers(home: Path | None = None) -> list[str] | None:
    """Names of the MCP servers in the user's Codex config (read, never written), so
    LINJA's calls can switch each one off. None when a name cannot be written as a bare
    config key; the caller then leaves the user's config out entirely."""
    try:
        data = tomllib.loads(((home or codex_home()) / "config.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return []  # no config, or one Codex itself cannot read either
    servers = data.get("mcp_servers")
    if not isinstance(servers, dict):
        return []
    names = sorted(str(k) for k in servers)
    return names if all(_BARE_KEY.match(n) for n in names) else None


def trim_args(chat: bool, home: Path | None = None, search: bool = False) -> list[str]:
    """What a LINJA call must not inherit from the user's own Codex setup (ARCHITECTURE §8, §15).
    ``search``: only the Searcher's calls search the web (REQUIREMENTS §4.1; the official values of
    ``web_search`` are disabled, cached, indexed and live)."""
    args = ["-c", "notify=[]", "-c", 'web_search="live"' if search else 'web_search="disabled"']
    for name in OFF_ALWAYS + (OFF_CHAT if chat else ()):
        args += ["-c", f"features.{name}=false"]
    servers = user_mcp_servers(home)
    if servers is None:
        # Cannot name them one by one: give up the user's model and effort rather than
        # hand untrusted course text to their tools.
        args.append("--ignore-user-config")
    else:
        for name in servers:
            args += ["-c", f"mcp_servers.{name}.enabled=false"]
    return args


def shown_command(command: str) -> str:
    """The command as the Solver wrote it, without the PowerShell wrapper Codex adds on
    Windows. The script after -Command is quoted shell-style in pieces (seen in real runs:
    ``'$env:X='"'out\\_deps'; python run.py"``), with ``\\"`` for quotes inside it."""
    m = _POWERSHELL.match(command.strip())
    if m is None:
        return command
    inner = m.group(1).strip()
    if inner[:1] not in ("'", '"'):
        return inner
    try:
        words = shlex.split(inner, posix=True)
    except ValueError:
        return inner  # not quoted the way we expect: show it as written
    return " ".join(words).replace('\\"', '"')


def activity_of(ev: dict[str, Any], workdir: Path) -> list[tuple[str, str]]:
    """Work-log lines in one event (ARCHITECTURE §8 Solver 的进度). Field names from the
    M1 runs' events.jsonl."""
    item = ev.get("item")
    if not isinstance(item, dict):
        return []
    kind, phase = item.get("type"), ev.get("type")
    if phase == "item.started" and kind == "command_execution":
        return [("command", shown_command(str(item.get("command") or "")))]
    if phase == "item.completed" and kind == "file_change" and isinstance(item.get("changes"), list):
        files = [_relative(str(c["path"]), workdir) for c in item["changes"] if isinstance(c, dict) and c.get("path")]
        return [("file", ", ".join(files))] if files else []
    if phase == "item.completed" and kind == "agent_message":
        return [("note", str(item.get("text") or ""))]
    return []


def _relative(path: str, workdir: Path) -> str:
    try:
        return Path(path).resolve().relative_to(workdir.resolve()).as_posix()
    except (ValueError, OSError):
        return Path(path).name


class _Session:
    """One ``codex exec`` whose JSONL is read as it arrives. A reader thread owns the
    pipe, so a stuck or killed process (or a child still holding the pipe) never
    blocks the caller past its deadline."""

    def __init__(self, cmd: list[str], prompt: str, timeout_s: int) -> None:
        self.started = time.monotonic()
        self.deadline = self.started + timeout_s
        self.timed_out = False
        self.lines: list[str] = []
        self._err: list[str] = []
        self._q: queue.Queue[str | None] = queue.Queue()
        self.proc = subprocess.Popen(
            [*cmd, "-"],  # prompt via stdin: no command-line length or quoting limits
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        for target, arg in ((self._feed, prompt), (self._read_out, None), (self._read_err, None)):
            threading.Thread(target=target, args=(arg,) if arg is not None else (), daemon=True).start()

    def _feed(self, prompt: str) -> None:
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.write(prompt)
            self.proc.stdin.close()
        except OSError:
            pass  # the process ended early; its exit code and stream say why

    def _read_out(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._q.put(line)
        self._q.put(None)

    def _read_err(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._err.append(line)

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    @property
    def stdout(self) -> str:
        return "".join(self.lines)

    @property
    def stderr(self) -> str:
        return "".join(self._err)

    def events(self) -> Iterator[dict[str, Any]]:
        """Events until the stream ends or the deadline passes (then the process is killed)."""
        while True:
            left = self.deadline - time.monotonic()
            try:
                line = self._q.get(timeout=max(left, 0.0)) if left > 0 else None
            except queue.Empty:
                line = None
                left = 0
            if line is None:
                if left <= 0:
                    self.timed_out = True
                    self._kill()
                return
            self.lines.append(line)
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(ev, dict):
                yield ev

    def finish(self, grace_s: float = 30.0) -> int | None:
        """Wait for the exit (killing it after ``grace_s``); None when it timed out."""
        try:
            code = self.proc.wait(timeout=grace_s)
        except subprocess.TimeoutExpired:
            self._kill()
            code = None
        while True:  # whatever the reader still had queued
            try:
                line = self._q.get(timeout=0.5)
            except queue.Empty:
                break
            if line is None:
                break
            self.lines.append(line)
        return None if self.timed_out else code

    def finish_later(self, then: Callable[[], None]) -> None:
        """Let the process exit on its own time, then run ``then`` (hand the folder back)."""

        def reap() -> None:
            try:
                self.finish()
            finally:
                then()

        threading.Thread(target=reap, name="linja-codex-reaper", daemon=True).start()

    def _kill(self) -> None:
        try:
            self.proc.kill()
        except OSError:
            pass  # already gone


def login_status(executable: str = "codex", timeout_s: int = 30) -> dict[str, object]:
    """REQUIREMENTS §7 / ARCHITECTURE §8: detect the CLI and confirm it is logged in.
    Uses `codex login status` (verified in M1) instead of a model call, so detection
    costs no quota."""
    exe = find_codex() if executable == "codex" else shutil.which(executable)
    if exe is None:
        return {
            "name": "codex", "installed": False, "logged_in": False, "detail": "", "desktop_app": codex_desktop_app()
        }  # fmt: skip
    try:
        proc = subprocess.run(
            [exe, "login", "status"],
            check=False,  # a non-zero exit means "not logged in", reported below
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        return {"name": "codex", "installed": True, "logged_in": False, "detail": type(err).__name__}
    detail = (proc.stdout.strip() or proc.stderr.strip()).splitlines()[:1]
    return {
        "name": "codex",
        "installed": True,
        "logged_in": proc.returncode == 0,
        "detail": detail[0][:200] if detail else "",
    }


# A model the account turned down, and the one that answered instead (this process).
_SWAPPED: dict[str, str] = {}
_MODEL_REFUSED = ("model_not_found", "model is not supported", "not in the accessible catalog")


def _refused_model(error: str) -> bool:
    return any(k in error for k in _MODEL_REFUSED)


class CodexBackend:
    name = "codex"

    def __init__(
        self,
        scratch_root: Path,
        model: str | None = None,
        chat_timeout_s: int = 600,
        executable: str = "codex",
        search: bool = False,
        effort: str = "",
        swap: bool = True,
        known: Any = None,
    ) -> None:
        # ``known``: what LINJA learned about this account's models (ai_models.py): callables
        # ``good() -> [ids]``, ``bad() -> {ids}`` and ``note(model, ok, error)``, kept on disk, so a
        # refused model is not tried again after a restart.
        self.known = known
        # ``swap`` False: a refused model is reported, not replaced (testing which models work).
        self.swap = swap
        self.effort = effort
        self.model = _SWAPPED.get(model or "", model) if swap else model
        self.search = search  # the Searcher's backend: web search on, everything else as for the others
        self.scratch_root = scratch_root
        self.chat_timeout_s = chat_timeout_s
        self.executable = executable

    def _launcher(self) -> list[str]:
        exe = find_codex() if self.executable == "codex" else shutil.which(self.executable)
        if exe is None:
            raise BackendError(f"'{self.executable}' was not found on this computer")
        return [exe]

    def _base(self, workdir: Path, sandbox: str, chat: bool) -> list[str]:
        cmd = [*self._launcher(), "exec", "--skip-git-repo-check", "--ephemeral", "--json", "--sandbox", sandbox]
        cmd += ["-c", NETWORK_OFF, *trim_args(chat, search=self.search and chat), "-C", str(workdir)]
        if self.model:
            cmd += ["-m", self.model]
        if self.effort and self.effort.isalpha():
            # The same key as the user's config.toml, overridden for this call only.
            cmd += ["-c", f'model_reasoning_effort="{self.effort}"']
        return cmd

    def _chat_slot(self) -> tuple[str, FileLock]:
        """A free chat folder, locked across threads and processes (core/locks.py)."""
        while True:
            for i in range(CHAT_SLOTS):
                name = "chat" if i == 0 else f"chat-{i}"
                try:
                    return name, FileLock(self.scratch_root / f"{name}.lock").acquire()
                except LockBusy:
                    continue
            time.sleep(0.1)  # all busy: wait for one

    def _next_model(self, error: str, tried: list[str]) -> bool:
        """The account refused the model (the desktop app may put one into the shared config that
        the command line cannot use): try the next one Codex lists, and remember what worked."""
        from linja.usage import codex_models

        if not self.swap or not _refused_model(error) or len(tried) >= 4:
            return False
        tried.append(self.model or "")
        if self.known is not None and self.model:
            self.known.note(self.model, False, error)
        good = self.known.good() if self.known is not None else []
        bad = self.known.bad() if self.known is not None else set()
        # Models known to answer first (fastest first), then the rest of the list never refused.
        order = [*good, *(m for m in codex_models(codex_home()) if m not in bad)]
        nxt = next((m for m in order if m not in tried), None)
        if nxt is None:
            return False
        log.warning("Codex refused the model %s; trying %s", self.model, nxt)
        self.model = nxt
        return True

    def _remember(self, tried: list[str]) -> None:
        for refused in tried:
            if self.model:
                _SWAPPED[refused] = self.model
        if tried and self.known is not None and self.model:
            self.known.note(self.model, True, "")

    def complete(
        self, prompt: str, schema: dict[str, Any] | None = None, images: list[Path] | None = None
    ) -> ChatResult:
        tried: list[str] = []
        while True:
            try:
                result = self._complete_once(prompt, schema, images)
            except BackendError as err:
                if self._next_model(str(err), tried):
                    continue
                raise
            self._remember(tried)
            return result

    def _complete_once(self, prompt: str, schema: dict[str, Any] | None, images: list[Path] | None) -> ChatResult:
        if len(prompt) > MAX_PROMPT_CHARS:
            # Fail clearly instead of letting the CLI reject it (seen: 4.9M characters).
            raise BackendError(f"prompt too large ({len(prompt)} characters, limit {MAX_PROMPT_CHARS})")
        slot, lock = self._chat_slot()
        handed_over = False
        try:
            workdir = self.scratch_root / slot
            safe_rmtree_within(workdir, self.scratch_root)
            workdir.mkdir(parents=True)
            out_file = workdir / "last_message.txt"
            cmd = [*self._base(workdir, "read-only", chat=True)]
            for n, img in enumerate(images or [], 1):
                # Pictures go with the prompt (`codex exec -i`, tried 2026-11-26 with a scanned page).
                copy = workdir / f"page-{n}{img.suffix.lower()}"
                shutil.copyfile(img, copy)
                cmd += ["-i", str(copy)]
            cmd += ["-o", str(out_file)]
            if schema is not None:
                schema_file = workdir / "schema.json"
                schema_file.write_text(json.dumps(schema), encoding="utf-8")
                cmd += ["--output-schema", str(schema_file)]
            session = _Session(cmd, prompt, self.chat_timeout_s)
            message: str | None = None
            for ev in session.events():
                kind = ev.get("type")
                item = ev.get("item")
                if kind == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
                    message = str(item.get("text") or "")
                elif kind == "turn.completed" and message is not None:
                    # The answer is complete; do not wait the extra seconds for the CLI to exit.
                    handed_over = True
                    session.finish_later(lock.release)
                    return self._result(message.strip(), session.stdout, schema)
                elif kind == "turn.failed":
                    break
            code = session.finish()
            if session.timed_out:
                raise BackendError(f"codex timed out after {self.chat_timeout_s}s")
            if code != 0 or (message is None and not out_file.exists()):
                detail = last_error(session.stdout) or session.stderr.strip()[-400:]
                raise BackendError(f"codex exited with {code}: {detail}")
            text = message if message is not None else out_file.read_text(encoding="utf-8")
            return self._result(text.strip(), session.stdout, schema)
        finally:
            if not handed_over:
                lock.release()

    @staticmethod
    def _result(text: str, events: str, schema: dict[str, Any] | None) -> ChatResult:
        usage = parse_usage(events)
        if schema is None:
            return ChatResult(text, None, usage)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as err:
            raise BackendError(f"structured output is not JSON: {err}") from err
        errors = validate(data, schema)
        if errors:
            raise BackendError("structured output failed validation: " + "; ".join(errors[:5]))
        return ChatResult(text, data, usage)

    def run(
        self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Activity | None = None
    ) -> SolverResult:
        tried: list[str] = []
        while True:
            result = self._run_once(workdir, prompt, timeout_s, log_dir, on_activity)
            if result.exit_code not in (0, None) and self._next_model(result.error or "", tried):
                continue
            if result.exit_code == 0:
                self._remember(tried)
            return result

    def _run_once(
        self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Activity | None
    ) -> SolverResult:
        log_dir.mkdir(parents=True, exist_ok=True)
        cmd = [*self._base(workdir, "workspace-write", chat=False), "-o", str(log_dir / "last_message.txt")]
        session = _Session(cmd, prompt, timeout_s)
        for ev in session.events():
            if on_activity is None:
                continue
            for kind, text in activity_of(ev, workdir):
                try:
                    on_activity(kind, text)
                except Exception:  # noqa: BLE001, S112 - the work log must never stop the Solver
                    continue
        code = session.finish()
        (log_dir / "events.jsonl").write_text(session.stdout, encoding="utf-8")
        (log_dir / "stderr.txt").write_text(session.stderr, encoding="utf-8")
        usage = parse_usage(session.stdout)
        if session.timed_out:
            return SolverResult(None, True, session.elapsed, usage)
        error = last_error(session.stdout) if code != 0 else ""
        return SolverResult(code, False, session.elapsed, usage, error)
