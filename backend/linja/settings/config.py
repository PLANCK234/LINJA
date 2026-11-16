"""Non-secret settings. Secrets never go here (AGENTS.md rule 9); see secrets.py."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

AuthKind = Literal["token", "cookie"]
TriggerMode = Literal["ask", "manual"]  # "auto" needs the scheduler (M4); not offered yet

CONFIG_VERSION = 1


def data_dir() -> Path:
    """Per-user data directory for config, database and scratch space.

    ``LINJA_HOME`` overrides it (tests, server deployments)."""
    override = os.environ.get("LINJA_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "LINJA"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "LINJA"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "linja"


@dataclass
class CanvasSettings:
    base_url: str = ""
    auth: AuthKind = "cookie"


@dataclass
class BackendSettings:
    kind: Literal["codex"] = "codex"
    model: str | None = None
    solver_timeout_s: int = 1800
    chat_timeout_s: int = 600
    max_run_tokens: int = 0  # input + output tokens per run; 0 = no limit
    max_run_minutes: int = 120  # wall-clock per run, checked before each step


@dataclass
class Config:
    version: int = CONFIG_VERSION
    workspace: str = field(default_factory=lambda: str(Path.home() / "LINJA"))
    trigger: TriggerMode = "ask"
    packs_dir: str = ""  # empty: the repository's packs/
    sync_interval_hours: float = 6.0  # ARCHITECTURE §11; 0 disables automatic sync
    onboarded: bool = False  # REQUIREMENTS §8.3 first-run wizard completed
    canvas: CanvasSettings = field(default_factory=CanvasSettings)
    backend: BackendSettings = field(default_factory=BackendSettings)

    @property
    def workspace_path(self) -> Path:
        return Path(self.workspace).expanduser()


def config_path() -> Path:
    return data_dir() / "config.json"


def load() -> Config:
    path = config_path()
    if not path.exists():
        return Config()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Config(
        version=raw.get("version", CONFIG_VERSION),
        workspace=raw.get("workspace", Config().workspace),
        trigger=raw.get("trigger", "ask"),
        packs_dir=raw.get("packs_dir", ""),
        sync_interval_hours=raw.get("sync_interval_hours", 6.0),
        onboarded=raw.get("onboarded", False),
        canvas=CanvasSettings(**raw.get("canvas", {})),
        backend=BackendSettings(**raw.get("backend", {})),
    )


def save(cfg: Config) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic on all three platforms
    return path
