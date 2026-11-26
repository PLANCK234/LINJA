"""Runs a code answer against its hidden tests (REQUIREMENTS §4.10 code questions;
ARCHITECTURE §7 "代码运行", §15).

The student's code comes first and the tests follow in the same source file. Each
test prints one line, ``PASS <name>`` or ``FAIL <name>: ...``. The tests are written
by the Coach from untrusted course content, so they are untrusted too: they run in
a throwaway folder under the workspace scratch area, with a time limit, without a
shell and with a trimmed environment. Only what this machine already has is used;
nothing is installed.
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from linja.i18n import t

LANGUAGES = ("python", "javascript", "c", "cpp", "java")
COMPILE_TIMEOUT_S = 30
RUN_TIMEOUT_S = 10
MAX_OUTPUT = 20_000
_LINE = re.compile(r"^\s*(PASS|FAIL)\b[ :]*(.*)$", re.MULTILINE)
# Kept so compilers and interpreters work (and per-user Python packages are found);
# everything else, API keys in the environment included, is left out.
_ENV_KEEP = (
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "APPDATA", "LOCALAPPDATA",
    "USERPROFILE", "HOME", "LANG", "LC_ALL", "JAVA_HOME",
)  # fmt: skip


@dataclass
class RunResult:
    ran: bool  # False: no runtime for this language here, or running code is turned off
    passed: int = 0
    total: int = 0
    output: str = ""
    error: str = ""  # "compile", "timeout", "exit N", "no_runtime", "disabled"

    @property
    def all_passed(self) -> bool:
        return self.ran and self.total > 0 and self.passed == self.total and not self.error

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class _Toolchain:
    filename: str
    compile: Callable[[Path], list[str]] | None
    run: Callable[[Path], list[str]]


def _which(*names: str) -> str | None:
    for name in names:
        found = shutil.which(name)
        # The Microsoft Store placeholder "python.exe" opens the Store instead of running.
        if found and "windowsapps" not in found.lower():
            return found
    return None


def _exe(d: Path) -> Path:
    return d / ("main.exe" if os.name == "nt" else "main")


def toolchain(language: str) -> _Toolchain | None:
    if language == "python":
        # The student's own Python (with the packages they installed) when there is one.
        py = _which("python3", "python") or sys.executable
        return _Toolchain("main.py", None, lambda d: [py, "-B", "main.py"])
    if language == "javascript":
        node = _which("node")
        return _Toolchain("main.js", None, lambda d: [node, "main.js"]) if node else None
    if language in ("c", "cpp"):
        cc = _which("gcc", "clang") if language == "c" else _which("g++", "clang++")
        if not cc:
            return None
        src = "main.c" if language == "c" else "main.cpp"
        extra = [] if language == "c" else ["-std=c++17"]
        return _Toolchain(src, lambda d: [cc, *extra, "-O1", src, "-o", str(_exe(d)), "-lm"], lambda d: [str(_exe(d))])
    if language == "java":
        javac, java = _which("javac"), _which("java")
        if not (javac and java):
            return None
        return _Toolchain(
            "Main.java", lambda d: [javac, "-encoding", "UTF-8", "Main.java"], lambda d: [java, "-cp", ".", "Main"]
        )
    return None


def available() -> dict[str, bool]:
    return {lang: toolchain(lang) is not None for lang in LANGUAGES}


def ask_for_missing(conn: sqlite3.Connection, languages: set[str]) -> list[str]:
    """Code questions in a language this computer cannot run: tell the student what to install
    (REQUIREMENTS §4.10 代码题的运行环境), once; a to-do whose language is now there is done."""
    from linja.core import todos

    missing = []
    for lang in sorted(languages & set(LANGUAGES)):
        ref = f"runtime:{lang}"
        if toolchain(lang) is not None:
            for r in conn.execute("SELECT id FROM todo WHERE status = 'open' AND source_ref = ?", (ref,)).fetchall():
                todos.resolve(conn, int(r["id"]))
            continue
        missing.append(lang)
        if conn.execute("SELECT 1 FROM todo WHERE status = 'open' AND source_ref = ?", (ref,)).fetchone() is None:
            todos.add(conn, todos.NewTodo(todos.Kind.RUNTIME, "info", t(f"todo.runtime.{lang}"), source_ref=ref))
    return missing


def _env(d: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in _ENV_KEEP}
    env |= {"TEMP": str(d), "TMP": str(d), "TMPDIR": str(d), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    return env


def _exec(argv: list[str], d: Path, timeout_s: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=d,
        env=_env(d),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
        stdin=subprocess.DEVNULL,
        # The server may run without a console (desktop shell): no window per run.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _cap(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n…"


def run(language: str, code: str, tests: str, scratch: Path, timeout_s: int = RUN_TIMEOUT_S) -> RunResult:
    tc = toolchain(language)
    if tc is None:
        return RunResult(ran=False, error="no_runtime")
    d = scratch / "code" / uuid.uuid4().hex
    d.mkdir(parents=True)
    try:
        (d / tc.filename).write_text(f"{code.rstrip()}\n\n{tests.strip()}\n", encoding="utf-8")
        if tc.compile is not None:
            try:
                built = _exec(tc.compile(d), d, COMPILE_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                return RunResult(ran=True, error="timeout", output="compile timed out")
            if built.returncode != 0:
                return RunResult(ran=True, error="compile", output=_cap(built.stdout + built.stderr))
        try:
            proc = _exec(tc.run(d), d, timeout_s)
        except subprocess.TimeoutExpired as err:
            out = err.stdout.decode("utf-8", "replace") if isinstance(err.stdout, bytes) else (err.stdout or "")
            passed, total = _count(out)
            return RunResult(ran=True, passed=passed, total=total, error="timeout", output=_cap(out))
        out = proc.stdout + (f"\n--- stderr ---\n{proc.stderr}" if proc.stderr.strip() else "")
        passed, total = _count(proc.stdout)
        error = f"exit {proc.returncode}" if proc.returncode != 0 else ""
        return RunResult(ran=True, passed=passed, total=total, output=_cap(out), error=error)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _count(stdout: str) -> tuple[int, int]:
    marks = [m.group(1) for m in _LINE.finditer(stdout)]
    return marks.count("PASS"), len(marks)
