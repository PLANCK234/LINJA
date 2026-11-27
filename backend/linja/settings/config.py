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


MIN_FREE_FOR_COURSES = 5 * 1024**3  # bytes; a term of slides and books fits easily


def default_workspace() -> Path:
    """Where course files go when the student has not chosen (owner: keep the system drive free).
    On Windows the first other local hard drive with room (D: usually), else the home folder.
    With LINJA_HOME set (tests, servers) always the home folder."""
    if os.name != "nt" or os.environ.get("LINJA_HOME"):
        return Path.home() / "LINJA"
    import ctypes
    import shutil

    system = (os.environ.get("SystemDrive") or "C:").upper()
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if f"{letter}:" == system:
            continue
        try:
            if ctypes.WinDLL("kernel32").GetDriveTypeW(ctypes.c_wchar_p(root)) != 3:  # DRIVE_FIXED
                continue
            if shutil.disk_usage(root).free >= MIN_FREE_FOR_COURSES:
                return Path(f"{letter}:\\LINJA")
        except OSError:
            continue
    return Path.home() / "LINJA"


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


ROLES = ("main", "solver", "coach", "translator", "searcher")  # REQUIREMENTS §4.1 (searcher: 2026-11-26)
BackendKind = str  # "codex" or one of API_KINDS
# docs/spikes/openai-compat.local.md: every one checked against its provider's docs (OpenAI's page refused us).
API_KINDS: tuple[str, ...] = (
    "deepseek",
    "doubao",
    "qwen",
    "kimi",
    "glm",
    "openai",
    "gemini",
    "claude",
    "local",
    "openai_compat",
)
# Models on this computer or the student's own server often need no key (REQUIREMENTS §7.0).
KEY_OPTIONAL = frozenset({"local", "openai_compat"})
BACKEND_KINDS: tuple[str, ...] = ("codex", *API_KINDS)


@dataclass
class ApiProvider:
    """An OpenAI-compatible chat API (REQUIREMENTS §7). The key lives in the keychain."""

    base_url: str = ""
    model: str = ""
    max_tokens: int = 16_384  # Doubao's default is 4096, too short for study notes
    # How to ask for JSON: "json_object" where the provider documents it; otherwise
    # "prompt" (schema in the prompt, LINJA validates). Claude rejects json_object.
    json_mode: str = "prompt"
    token_param: str = "max_tokens"
    # How the Searcher's calls search the web (docs/spikes/openai-compat.local.md, 2026-11-26).
    search: str = ""


def default_providers() -> dict[str, ApiProvider]:
    return {
        "deepseek": ApiProvider(
            "https://api.deepseek.com", "deepseek-v4-pro", json_mode="json_object", search="deepseek_tools"
        ),
        "doubao": ApiProvider(
            "https://ark.cn-beijing.volces.com/api/v3", "", json_mode="json_object", search="web_search_options"
        ),
        "qwen": ApiProvider("https://dashscope.aliyuncs.com/compatible-mode/v1", ""),
        "kimi": ApiProvider("https://api.moonshot.cn/v1", ""),
        "glm": ApiProvider("https://open.bigmodel.cn/api/paas/v4", ""),
        "openai": ApiProvider("https://api.openai.com/v1", "", token_param="max_completion_tokens"),
        "gemini": ApiProvider("https://generativelanguage.googleapis.com/v1beta/openai", "", search="gemini_native"),
        "claude": ApiProvider("https://api.anthropic.com/v1", ""),
        # Ollama's OpenAI-compatible address (docs.ollama.com, OpenAI compatibility); LM Studio and
        # private servers are found or typed in Settings.
        "local": ApiProvider("http://localhost:11434/v1", ""),
        "openai_compat": ApiProvider("", ""),
    }


# Shown as hints next to the model field; the provider's model list is the authority.
MODEL_HINTS = {
    "deepseek": "deepseek-v4-pro / deepseek-flash",
    "doubao": "doubao-seed-2-1-pro-260915 / doubao-seed-2-1-lite-260915",
    "qwen": "qwen4-max / qwen-plus",
    "kimi": "kimi-k3.1-pro",
    "glm": "glm-5.3",
    "openai": "",
    "gemini": "gemini-4-hydrogen / gemini-3.8-flash",
    "claude": "claude-opus-5-5 / claude-sonnet-5-5",
    "local": "",
    "openai_compat": "",
}


def address_allowed(url: str) -> bool:
    """An AI's address: https anywhere; plain http only on this computer or the local network,
    where a self-hosted model usually runs without a certificate."""
    import ipaddress
    from urllib.parse import urlsplit

    parts = urlsplit(url.strip())
    if parts.scheme == "https":
        return bool(parts.hostname)
    if parts.scheme != "http" or not parts.hostname:
        return False
    host = parts.hostname
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


def recommended_model(kind: str) -> str:
    """The model LINJA uses when the student names none: the first of the hints, each service's
    strongest, so pasting a key is all it takes (REQUIREMENTS §7, 2026-11-26)."""
    return MODEL_HINTS.get(kind, "").split(" / ")[0].strip()


# Where each service hands out API keys. DeepSeek, Doubao and Claude are as their own documentation
# links them; the others are the key pages of their consoles, reached on 2026-11-26.
KEY_PAGES = {
    "deepseek": "https://platform.deepseek.com/api_keys",
    "doubao": "https://ark.volcengine.com/region:cn-beijing/apikey",
    "qwen": "https://bailian.console.aliyun.com/",
    "kimi": "https://platform.kimi.com/console/api-keys",
    "glm": "https://open.bigmodel.cn/usercenter/apikeys",
    "openai": "https://platform.openai.com/api-keys",
    "gemini": "https://aistudio.google.com/apikey",
    "claude": "https://platform.claude.com/settings/keys",
}


@dataclass
class RoleBackend:
    """Which AI one role uses (REQUIREMENTS §7). Empty fields fall back to the
    general backend settings."""

    kind: str = ""
    model: str = ""
    auto: bool = False  # chosen by LINJA (ai_roles.py), not by the student
    # How hard the model thinks (Codex: model_reasoning_effort; OpenAI: reasoning_effort); "" = its default.
    effort: str = ""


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

    def effort_for(self, role: str) -> str:
        r = self.roles.get(role) or RoleBackend()
        return r.effort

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
    # REQUIREMENTS §4.10 (owner, 2026-11-19): code answers run against hidden tests on
    # this machine; public-course pages may supplement the course. Both can be turned off.
    run_code: bool = True
    external: bool = True
    # REQUIREMENTS §4.15 (owner, 2026-11-26): the Searcher may look for public material on the web.
    collect: bool = True


@dataclass
class ExecutorSettings:
    # ARCHITECTURE §11 (owner, 2026-11-19): assignments run side by side; learning has its own lane.
    parallel_runs: int = 2  # 1-4


@dataclass
class PetSettings:
    # DESIGN §6 说话 (owner, 2026-11-19): the student decides whether and how often.
    talk: str = "sometimes"  # off | sometimes | often
    quiz: bool = True
    character: str = "berry"  # DESIGN 五只桌宠 (owner, 2026-11-26): berry | tide | cream | clock | cube
    sound: bool = True  # short sound effects, made in the page (DESIGN §6 声音)
    volume: int = 60  # 20 | 40 | 60 | 80 | 100
    # Shown on the desktop (DESIGN 首页, 2026-11-27): the home page's switch, the pet's own menu and
    # the tray all set it; the shell follows the pet_visibility event and reads it at start.
    visible: bool = True


DEFAULT_LANGUAGE = "en"


@dataclass
class UiSettings:
    """Two languages (owner, 2026-11-23; default language 2026-11-24)."""

    # What is shown now; flipping the EN / 中 switch changes only this.
    language: str = field(default_factory=lambda: DEFAULT_LANGUAGE)  # en | zh
    # What new content is written in; it is translated into the other one.
    default_language: str = field(default_factory=lambda: DEFAULT_LANGUAGE)  # en | zh
    # When Chinese first became the default. Chinese content from then on is translated
    # into English; earlier content only with translator.older.
    chinese_since: str = ""


@dataclass
class TranslatorSettings:
    # Chinese content from before ui.chinese_since is translated into English only on
    # request: it costs a lot of quota.
    older: bool = False


@dataclass
class UsageSettings:
    """The student's limits on AI use (REQUIREMENTS §7.1)."""

    paused: bool = False  # no new AI work at all
    daily_tokens: int = 0  # input + output per local day; 0 = no limit
    # Background work stops when the GPT plan's window is used this far; 0 = never.
    background_5h_pct: int = 70
    background_week_pct: int = 85
    cny_per_usd: float = 6.67  # for prices given in yuan; docs/spikes/codex-limits.local.md


@dataclass
class UpdateSettings:
    auto: bool = True  # REQUIREMENTS §9.1: look for new versions; installing always needs a click


PET_CHARACTERS = ("berry", "tide", "cream", "clock", "cube")


def _pet_settings(raw: dict[str, Any]) -> PetSettings:
    """墨团 and 可可 were replaced on 2026-11-22 (DESIGN §6); a config that still names
    them gets the default look instead of a page that draws nothing."""
    pet = PetSettings(**raw)
    if pet.character not in PET_CHARACTERS:
        pet.character = PetSettings.character
    return pet


@dataclass
class Config:
    version: int = CONFIG_VERSION
    workspace: str = field(default_factory=lambda: str(default_workspace()))
    trigger: TriggerMode = "ask"
    packs_dir: str = ""  # empty: the repository's packs/
    sync_interval_hours: float = 6.0  # ARCHITECTURE §11; 0 disables automatic sync
    # REQUIREMENTS §8.3: nothing is downloaded before the student has been told what and where.
    downloads_agreed: bool = False
    onboarded: bool = False  # REQUIREMENTS §8.3 first-run wizard completed
    desktop_shortcut: bool = True  # REQUIREMENTS §4.7.1: the semester folder's shortcut
    translate_ahead: bool = True  # REQUIREMENTS §4.9.1: Chinese briefs prepared in the background
    canvas: CanvasSettings = field(default_factory=CanvasSettings)
    backend: BackendSettings = field(default_factory=BackendSettings)
    library: LibrarySettings = field(default_factory=LibrarySettings)
    learning: LearningSettings = field(default_factory=LearningSettings)
    profile: Profile = field(default_factory=Profile)
    pet: PetSettings = field(default_factory=PetSettings)
    executor: ExecutorSettings = field(default_factory=ExecutorSettings)
    ui: UiSettings = field(default_factory=UiSettings)
    translator: TranslatorSettings = field(default_factory=TranslatorSettings)
    usage: UsageSettings = field(default_factory=UsageSettings)
    updates: UpdateSettings = field(default_factory=UpdateSettings)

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
        downloads_agreed=raw.get("downloads_agreed", False),
        onboarded=raw.get("onboarded", False),
        desktop_shortcut=raw.get("desktop_shortcut", True),
        translate_ahead=raw.get("translate_ahead", True),
        canvas=CanvasSettings(**raw.get("canvas", {})),
        backend=_backend_settings(raw.get("backend", {})),
        library=LibrarySettings(**raw.get("library", {})),
        learning=LearningSettings(**raw.get("learning", {})),
        profile=Profile(**raw.get("profile", {})),
        pet=_pet_settings(raw.get("pet", {})),
        executor=ExecutorSettings(**raw.get("executor", {})),
        ui=UiSettings(**raw.get("ui", {})),
        translator=TranslatorSettings(**raw.get("translator", {})),
        usage=UsageSettings(**raw.get("usage", {})),
        updates=UpdateSettings(**raw.get("updates", {})),
    )


def save(cfg: Config) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic on all three platforms
    return path
