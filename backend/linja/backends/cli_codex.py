"""Codex CLI adapter (ARCHITECTURE §8, ``cli_*``). Thin: build the command, pass the
prompt on stdin, enforce a timeout, collect usage.

Flags verified in M0 against ``codex exec --help`` (codex-cli 0.155.1) and the
official docs (docs/spikes/m0-cli-agent.md):

* ``--sandbox read-only`` for Main/Teacher, ``workspace-write`` for the Solver.
* ``-c sandbox_workspace_write.network_access=false`` always. On Windows the
  sandbox did not block every process from the network in M0, so this is a
  best effort and prompt-data isolation (§9) remains the main defence.
* ``--output-schema`` for structured output; LINJA validates the result again.
* Usage comes from ``turn.completed.usage`` in the ``--json`` event stream.

Codex records every working directory it runs in as a trusted project in the
user's ``~/.codex/config.toml``. All calls therefore use two fixed scratch
directories (``<data>/work/chat`` and ``<data>/work/solver``) instead of one per run.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from linja.backends import BackendError, ChatResult, SolverResult, Usage
from linja.backends.schema_check import validate
from linja.workspace.paths import safe_rmtree_within

NETWORK_OFF = "sandbox_workspace_write.network_access=false"
MAX_PROMPT_CHARS = 900_000  # Codex rejects inputs over 1,048,576 characters (seen on a real run)

# Chat calls run concurrently (the Solver answering the student while the Coach
# translates). Each needs its own folder; a small fixed pool keeps the set of
# folders Codex records as trusted projects small (see the module docstring).
_SLOTS = [threading.Lock() for _ in range(4)]


@contextmanager
def _chat_slot() -> Iterator[str]:
    while True:
        for i, lock in enumerate(_SLOTS):
            if lock.acquire(blocking=False):
                try:
                    yield "chat" if i == 0 else f"chat-{i}"
                finally:
                    lock.release()
                return
        time.sleep(0.2)  # all busy: wait for one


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


def login_status(executable: str = "codex", timeout_s: int = 30) -> dict[str, object]:
    """REQUIREMENTS §7 / ARCHITECTURE §8: detect the CLI and confirm it is logged in.
    Uses `codex login status` (verified in M1) instead of a model call, so detection
    costs no quota."""
    exe = shutil.which(executable)
    if exe is None:
        return {"name": "codex", "installed": False, "logged_in": False, "detail": ""}
    try:
        proc = subprocess.run(
            [exe, "login", "status"],
            check=False,  # a non-zero exit means "not logged in", reported below
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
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


class CodexBackend:
    name = "codex"

    def __init__(
        self, scratch_root: Path, model: str | None = None, chat_timeout_s: int = 600, executable: str = "codex"
    ) -> None:
        self.model = model
        self.scratch_root = scratch_root
        self.chat_timeout_s = chat_timeout_s
        self.executable = executable

    def _exe(self) -> str:
        exe = shutil.which(self.executable)
        if exe is None:
            raise BackendError(f"'{self.executable}' not found on PATH")
        return exe

    def _base(self, workdir: Path, sandbox: str) -> list[str]:
        cmd = [self._exe(), "exec", "--skip-git-repo-check", "--ephemeral", "--json", "--sandbox", sandbox]
        cmd += ["-c", NETWORK_OFF, "-C", str(workdir)]
        if self.model:
            cmd += ["-m", self.model]
        return cmd

    @staticmethod
    def _invoke(cmd: list[str], prompt: str, timeout_s: int) -> tuple[subprocess.CompletedProcess[str] | None, float]:
        started = time.monotonic()
        try:
            proc = subprocess.run(
                [*cmd, "-"],  # prompt via stdin: no command-line length or quoting limits
                check=False,  # a non-zero exit is reported by the caller, not raised here
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return None, time.monotonic() - started
        return proc, time.monotonic() - started

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        if len(prompt) > MAX_PROMPT_CHARS:
            # Fail clearly instead of letting the CLI reject it (seen: 4.9M characters).
            raise BackendError(f"prompt too large ({len(prompt)} characters, limit {MAX_PROMPT_CHARS})")
        with _chat_slot() as slot:
            return self._complete_in(self.scratch_root / slot, prompt, schema)

    def _complete_in(self, workdir: Path, prompt: str, schema: dict[str, Any] | None) -> ChatResult:
        safe_rmtree_within(workdir, self.scratch_root)
        workdir.mkdir(parents=True)
        out_file = workdir / "last_message.txt"
        cmd = [*self._base(workdir, "read-only"), "-o", str(out_file)]
        if schema is not None:
            schema_file = workdir / "schema.json"
            schema_file.write_text(json.dumps(schema), encoding="utf-8")
            cmd += ["--output-schema", str(schema_file)]
        proc, _ = self._invoke(cmd, prompt, self.chat_timeout_s)
        if proc is None:
            raise BackendError(f"codex timed out after {self.chat_timeout_s}s")
        if proc.returncode != 0 or not out_file.exists():
            detail = last_error(proc.stdout) or proc.stderr.strip()[-400:]
            raise BackendError(f"codex exited with {proc.returncode}: {detail}")
        text = out_file.read_text(encoding="utf-8").strip()
        usage = parse_usage(proc.stdout)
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

    def run(self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path) -> SolverResult:
        log_dir.mkdir(parents=True, exist_ok=True)
        cmd = [*self._base(workdir, "workspace-write"), "-o", str(log_dir / "last_message.txt")]
        proc, elapsed = self._invoke(cmd, prompt, timeout_s)
        if proc is None:
            return SolverResult(None, True, elapsed)
        (log_dir / "events.jsonl").write_text(proc.stdout, encoding="utf-8")
        (log_dir / "stderr.txt").write_text(proc.stderr, encoding="utf-8")
        error = last_error(proc.stdout) if proc.returncode != 0 else ""
        return SolverResult(proc.returncode, False, elapsed, parse_usage(proc.stdout), error)
