"""AI backend interfaces (ARCHITECTURE §8).

ChatBackend: text in, text or JSON out. Used by Main, Coach and Translator.
SolverBackend: runs an agent in a working directory. Used by the Solver.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class BackendError(Exception):
    """The backend itself failed (not the assignment). Leads to FAILED, not BLOCKED."""


@dataclass
class Usage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_output_tokens: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.cached_input_tokens += other.cached_input_tokens
        self.output_tokens += other.output_tokens
        self.reasoning_output_tokens += other.reasoning_output_tokens


@dataclass
class ChatResult:
    text: str
    data: Any = None
    usage: Usage = field(default_factory=Usage)


@dataclass
class SolverResult:
    exit_code: int | None
    timed_out: bool
    elapsed_s: float
    usage: Usage = field(default_factory=Usage)
    error: str = ""  # backend-reported failure (quota, model, network), if any


class ChatBackend(Protocol):
    name: str
    model: str | None

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult: ...


# (kind, text): kind is "command", "file", "note" or "plan" (ARCHITECTURE §8 Solver 的进度).
Activity = Callable[[str, str], None]


class SolverBackend(Protocol):
    name: str
    model: str | None

    def run(
        self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Activity | None = None
    ) -> SolverResult: ...
