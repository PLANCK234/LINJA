"""Non-secret settings. Secrets never go here (AGENTS.md rule 9); see secrets.py."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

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


ROLES = ("main", "solver", "teacher", "coach")  # REQUIREMENTS §4.1
BackendKind = Literal["codex", "deepseek", "doubao", "openai_compat"]
API_KINDS: tuple[str, ...] = ("deepseek", "doubao", "openai_compat")  # docs/spikes/openai-compat.md
BACKEND_KINDS: tuple[str, ...] = ("codex", *API_KINDS)


@dataclass
class ApiProvider:
    """An OpenAI-compatible chat API (REQUIREMENTS §7). The key lives in the keychain."""

    base_url: str = ""
    model: str = ""
    max_tokens: int = 16_384  # Doubao's default is 4096, too short for study notes


def default_providers() -> dict[str, ApiProvider]:
    return {
        "deepseek": ApiProvider("https://api.deepseek.com", "deepseek-v4-pro"),
        "doubao": ApiProvider("https://ark.cn-beijing.volces.com/api/v3", ""),  # model ID chosen by the user
        "openai_compat": ApiProvider("", ""),
    }


@dataclass
class RoleBackend:
    """Which AI one role uses (REQUIREMENTS §7). Empty fields fall back to the
    general backend settings."""

    kind: str = ""
    model: str = ""


@dataclass
class BackendSettings:
    kind: BackendKind = "codex"
    model: str | None = None
    solver_timeout_s: int = 1800
    chat_timeout_s: int = 600
    max_run_tokens: int = 0  # input + output tokens per run; 0 = no limit
    max_run_minutes: int = 120  # wall-clock per run, checked before each step
    # Per-role choices (REQUIREMENTS §7, ARCHITECTURE §8); a missing role uses kind/model.
    roles: dict[str, RoleBackend] = field(default_factory=dict)
    api: dict[str, ApiProvider] = field(default_factory=default_providers)

    def for_role(self, role: str) -> tuple[str, str | None]:
        """The (backend kind, model) a role actually uses."""
        r = self.roles.get(role) or RoleBackend()
        kind = r.kind or self.kind
        if kind in API_KINDS:
            provider = self.api.get(kind) or ApiProvider()
            return kind, r.model or provider.model or None
        return kind, r.model or self.model or None


def _backend_settings(raw: dict[str, Any]) -> BackendSettings:
    roles: dict[str, RoleBackend] = {}
    for role, value in (raw.get("roles") or {}).items():
        if role not in ROLES:
            continue
        # Older configs stored only a model name per role.
        roles[role] = RoleBackend(model=value) if isinstance(value, str) else RoleBackend(**value)
    api = default_providers()
    for kind, value in (raw.get("api") or {}).items():
        if kind in API_KINDS and isinstance(value, dict):
            api[kind] = ApiProvider(**{**api[kind].__dict__, **value})
    return BackendSettings(**{**raw, "roles": roles, "api": api})


@dataclass
class Profile:
    """The student's own details (REQUIREMENTS §4.11). Not credentials, so not in the
    keychain, but never logged or put into events either."""

    name: str = ""
    student_id: str = ""
    email: str = ""
    notes: str = ""  # anything else agents should know (group number, preferred language, ...)

    def as_text(self) -> str:
        lines = [f"{label}: {value}" for label, value in (
            ("Name", self.name), ("Student ID", self.student_id), ("Email", self.email), ("Other", self.notes)
        ) if value.strip()]  # fmt: skip
        return "\n".join(lines)


@dataclass
class LibrarySettings:
    enabled: bool = True  # REQUIREMENTS §4.9: download and sort all course material
    max_file_mb: int = 200


@dataclass
class LearningSettings:
    auto: bool = True  # REQUIREMENTS §4.10: Coach runs after the library changes
    max_batch_tokens: int = 400_000  # per course per batch; 0 = no limit
    daily_min: int = 10
    daily_max: int = 40


@dataclass
class Config:
    version: int = CONFIG_VERSION
    workspace: str = field(default_factory=lambda: str(Path.home() / "LINJA"))
    trigger: TriggerMode = "ask"
    packs_dir: str = ""  # empty: the repository's packs/
    sync_interval_hours: float = 6.0  # ARCHITECTURE §11; 0 disables automatic sync
    onboarded: bool = False  # REQUIREMENTS §8.3 first-run wizard completed
    translate_ahead: bool = True  # REQUIREMENTS §4.9.1: Chinese briefs prepared in the background
    canvas: CanvasSettings = field(default_factory=CanvasSettings)
    backend: BackendSettings = field(default_factory=BackendSettings)
    library: LibrarySettings = field(default_factory=LibrarySettings)
    learning: LearningSettings = field(default_factory=LearningSettings)
    profile: Profile = field(default_factory=Profile)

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
        translate_ahead=raw.get("translate_ahead", True),
        canvas=CanvasSettings(**raw.get("canvas", {})),
        backend=_backend_settings(raw.get("backend", {})),
        library=LibrarySettings(**raw.get("library", {})),
        learning=LearningSettings(**raw.get("learning", {})),
        profile=Profile(**raw.get("profile", {})),
    )


def save(cfg: Config) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic on all three platforms
    return path
