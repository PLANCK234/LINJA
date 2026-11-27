"""Which models the student's AI accounts can really use, and a setup that does the job cheaply
(REQUIREMENTS §7 模型是选择题, owner 2026-11-27).

A provider's list says what exists, not what this account may use; so each candidate is tried with
one tiny call and only the ones that answer are offered. Main then proposes, from those, a model and
a thinking effort per role: light and low for the simple roles, stronger for the Solver (a soft
choice; rules below take over when Main cannot answer). Roles the student chose themselves are left
alone. The results are kept in the data folder, so the trying is not repeated on every start."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from linja import prompts
from linja.core.db import record_event
from linja.settings import config as cfgmod

log = logging.getLogger(__name__)

MAX_TRIED = 8  # models tried per service: the list is ordered best guess first
TTL_S = 7 * 24 * 3600  # tried again after a week, or when the student asks
_NOT_CHAT = re.compile(
    r"embed|whisper|tts|transcribe|audio|realtime|image|dall-e|moderation|search|rerank|vision-preview|ocr",
    re.IGNORECASE,
)
EFFORTS_OPENAI = ["low", "medium", "high"]

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["roles"],
    "properties": {
        "roles": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["role", "kind", "model", "effort", "why"],
                "properties": {
                    "role": {"type": "string", "enum": list(cfgmod.ROLES)},
                    "kind": {"type": "string"},
                    "model": {"type": "string"},
                    "effort": {"type": "string"},
                    "why": {"type": "string"},
                },
            },
        }
    },
}


def _cache_path(data_dir: Path) -> Path:
    return data_dir / "ai_models.json"


def load(data_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads(_cache_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data_dir: Path, data: dict[str, Any]) -> None:
    p = _cache_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


# ------------------------------------------------------------------ what each service offers


def codex_candidates(home: Path | None = None) -> list[dict[str, Any]]:
    """The models the command-line Codex lists for this account, with its own descriptions and the
    thinking efforts each supports (models_cache.json, read only)."""
    from linja.backends.cli_codex import codex_home

    try:
        cache = json.loads(((home or codex_home()) / "models_cache.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = [m for m in cache.get("models", []) if isinstance(m, dict) and m.get("slug")]
    rows = [m for m in rows if m.get("visibility", "list") == "list"]
    rows.sort(key=lambda m: m.get("priority", 99))
    return [
        {
            "id": str(m["slug"]),
            "about": str(m.get("description") or "")[:160],
            "efforts": [str(x.get("effort")) for x in m.get("supported_reasoning_levels", []) if x.get("effort")],
        }
        for m in rows
    ]


def api_candidates(ctx: Any, kind: str) -> list[dict[str, Any]]:
    """The provider's own model list (OpenAI-style ``/models``), chat models only, LINJA's
    recommendation first."""
    import urllib.request

    from linja import secrets, services

    cfg = ctx.load_config()
    p = cfg.backend.api.get(kind)
    if p is None or not p.base_url:
        return []
    if kind == "local":
        found = services.local_models(ctx)
        return [{"id": m, "about": s["name"], "efforts": []} for s in found["servers"] for m in s["models"]]
    headers = {"User-Agent": "LINJA"}
    key = secrets.get(services.api_key_name(kind))
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        req = urllib.request.Request(p.base_url.rstrip("/") + "/models", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:  # the address was checked when saved
            rows = json.loads(resp.read()).get("data", [])
    except Exception as err:  # noqa: BLE001 - no list: the hints are tried instead
        log.info("no model list from %s: %s", kind, type(err).__name__)
        rows = []
    ids = [str(r.get("id")) for r in rows if isinstance(r, dict) and r.get("id")]
    hints = [h.strip() for h in cfgmod.MODEL_HINTS.get(kind, "").split("/") if h.strip()]
    ordered = [h for h in hints if h in ids or not ids] + [i for i in ids if i not in hints]
    efforts = EFFORTS_OPENAI if kind == "openai" else []
    return [{"id": i, "about": "", "efforts": efforts} for i in ordered if not _NOT_CHAT.search(i)]


# ------------------------------------------------------------------ trying them


TEST_TIMEOUT_S = 60  # "Reply OK" takes seconds; a model that needs a minute is no use for chat
PARALLEL = 3  # models tried at once, so the survey is done before the student waits on it


def reason(error: str) -> str:
    """Why a model did not answer, in words the page shows: refused by the account, too slow, not
    signed in, or something else."""
    low = error.lower()
    if any(k in low for k in ("model_not_found", "not supported", "accessible_catalog", "does not exist", "404")):
        return "refused"
    if any(k in low for k in ("error sending request", "connection", "stream disconnected", "dns", "network")):
        return "network"  # the computer cannot reach the service: nothing is wrong with the model
    if "timed out" in low or "timeout" in low:
        return "timeout"
    if any(k in low for k in ("401", "403", "not logged in", "api key", "unauthorized")):
        return "auth"
    return "error" if error else ""


def _try(ctx: Any, kind: str, model: str) -> tuple[bool, str]:
    """One tiny call with this model; True when it answered."""
    ok, error, _ = _timed_try(ctx, kind, model)
    return ok, error


def _timed_try(ctx: Any, kind: str, model: str) -> tuple[bool, str, float]:
    from linja import services
    from linja.backends import BackendError
    from linja.backends.cli_codex import CodexBackend

    cfg = ctx.load_config()
    started = time.monotonic()
    try:
        if ctx.backend_factory is not None:
            backend = ctx.backend_factory(cfg, ctx.scratch)
        elif kind == "codex":
            # Its own folders: the tests never hold up the student's chats.
            backend = CodexBackend(ctx.scratch / "model-tests", model, TEST_TIMEOUT_S, effort="low", swap=False)
        else:
            backend = services.api_backend(cfg, kind, model)
            backend.timeout_s = TEST_TIMEOUT_S
        backend.complete("Reply with the single word OK.")
    except (BackendError, ValueError, OSError) as err:
        return False, str(err)[:200], time.monotonic() - started
    return True, "", time.monotonic() - started


def survey(ctx: Any, kind: str, force: bool = False) -> dict[str, Any]:
    """Try the service's models and keep which answered, how fast, and why the others did not.
    Returns that service's entry."""
    from concurrent.futures import ThreadPoolExecutor

    data = load(ctx.data_dir)
    known = data.get(kind)
    if known and not force and time.time() - float(known.get("at", 0)) < TTL_S:
        return dict(known)
    candidates = codex_candidates() if kind == "codex" else api_candidates(ctx, kind)
    (ctx.scratch / "model-tests").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(PARALLEL) as pool:
        results = list(pool.map(lambda c: _timed_try(ctx, kind, c["id"]), candidates[:MAX_TRIED]))
    tried = [
        {**c, "ok": ok, "error": error, "reason": reason(error), "seconds": round(secs, 1)}
        for c, (ok, error, secs) in zip(candidates[:MAX_TRIED], results, strict=True)
    ]
    data = load(ctx.data_dir)  # another note may have come in meanwhile
    entry = {"at": time.time(), "models": tried}
    data[kind] = entry
    _save(ctx.data_dir, data)
    conn = ctx.connect()
    try:
        record_event(conn, "models_surveyed", kind=kind, ok=sum(1 for t in tried if t["ok"]), tried=len(tried))
    finally:
        conn.close()
    return entry


def note(data_dir: Path, kind: str, model: str, ok: bool, error: str = "", seconds: float | None = None) -> None:
    """What a real call learned about a model (a refusal, or that it answered), kept for next time."""
    data = load(data_dir)
    entry = data.setdefault(kind, {"at": 0, "models": []})
    rows = entry.setdefault("models", [])
    row = next((m for m in rows if m.get("id") == model), None)
    if row is None:
        row = {"id": model, "about": "", "efforts": []}
        rows.append(row)
    row.update(ok=ok, error=error[:200], reason=reason(error))
    if seconds is not None:
        row["seconds"] = round(seconds, 1)
    _save(data_dir, data)


def selectable(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Models the student may pick: those that answered, and those only too slow or unreachable
    during the test (a slow network makes good models time out); never the ones refused."""
    return [m for m in rows if m.get("ok") or m.get("reason") in ("timeout", "network")]


def preferred_codex(data_dir: Path, configured: str | None) -> str | None:
    """The model a Codex call uses when none is chosen: the student's own Codex default if it is
    known to work, else the fastest model known to work, else that default (it is tried, and a
    refusal is remembered)."""
    rows = load(data_dir).get("codex", {}).get("models", [])
    ok = [m for m in rows if m.get("ok")]
    if configured and any(m["id"] == configured for m in ok):
        return configured
    if ok:
        return str(min(ok, key=lambda m: float(m.get("seconds") or 999))["id"])
    return configured


def refused_codex(data_dir: Path) -> set[str]:
    return {str(m["id"]) for m in load(data_dir).get("codex", {}).get("models", []) if m.get("reason") == "refused"}


def usable(ctx: Any) -> dict[str, list[dict[str, Any]]]:
    """The models that answered, per service."""
    return {k: [m for m in v.get("models", []) if m.get("ok")] for k, v in load(ctx.data_dir).items()}


# ------------------------------------------------------------------ the recommended setup

_LIGHT = re.compile(r"mini|flash|lite|haiku|air|turbo|small|fast|affordable|luna|easier|nano|instant", re.IGNORECASE)


def _rule_setup(models: dict[str, list[dict[str, Any]]], order: list[str]) -> dict[str, dict[str, str]]:
    """Without Main: the first service that works; its lightest-looking model for the simple roles,
    its first model for the Coach and the Solver; low thinking, medium for the Solver."""
    for kind in order:
        ms = models.get(kind) or []
        if not ms:
            continue
        light = next((m for m in ms if _LIGHT.search(f"{m['id']} {m.get('about', '')}")), ms[0])
        strong = ms[0]

        def pick(m: dict[str, Any], effort: str, kind: str = kind) -> dict[str, str]:
            e = effort if effort in m.get("efforts", []) else ""
            return {"kind": kind, "model": m["id"], "effort": e, "why": "rule"}

        return {
            "main": pick(light, "low"),
            "translator": pick(light, "low"),
            "searcher": pick(light, "low"),
            "coach": pick(strong, "low"),
            "solver": pick(strong, "medium"),
        }
    return {}


def recommend(ctx: Any, chat: Any | None, order: list[str]) -> dict[str, dict[str, str]]:
    """Main's proposal from the tested models, checked against them; the rules when Main fails."""
    models = {k: v for k, v in usable(ctx).items() if k in order and v}
    if not models:
        return {}
    fallback = _rule_setup(models, order)
    if chat is None:
        return fallback
    from linja.packs.loader import data_block

    listing = "\n".join(
        f"- kind {k} (files: {'yes' if k in SOLVER_KINDS else 'no'}): model {m['id']}"
        + (f" — {m['about']}" if m.get("about") else "")
        + (f"; answered a one-word test in {m['seconds']} s" if m.get("seconds") else "")
        + (f"; efforts: {', '.join(m['efforts'])}" if m.get("efforts") else "")
        for k in order
        for m in models.get(k, [])
    )
    _, block = data_block([("Models that answered", listing)])
    try:
        result = chat.complete(f"{prompts._read('main/models.md')}\n\n{block}\n", SCHEMA)
        items = result.data.get("roles", []) if isinstance(result.data, dict) else []
    except Exception as err:  # noqa: BLE001 - the rules choose instead
        log.info("Main could not propose models: %s", err)
        return fallback
    out = dict(fallback)
    for it in items:
        kind, model, role = str(it.get("kind")), str(it.get("model")), str(it.get("role"))
        found = next((m for m in models.get(kind, []) if m["id"] == model), None)
        if found is None or role not in cfgmod.ROLES or (role == "solver" and kind not in SOLVER_KINDS):
            continue  # only what was tested, and the Solver only where files can be worked on
        effort = str(it.get("effort") or "")
        out[role] = {
            "kind": kind,
            "model": model,
            "effort": effort if effort in found.get("efforts", []) else "",
            "why": str(it.get("why") or "")[:200],
        }
    return out


# Every service LINJA connects can work on files (Codex itself, the APIs through LINJA's own tools),
# as long as the model can call tools; the check-up (aicheck.py) tells when one cannot.
SOLVER_KINDS = frozenset(("codex", *cfgmod.API_KINDS))


def apply(ctx: Any, setup: dict[str, dict[str, str]]) -> dict[str, str]:
    """Put the setup into the roles LINJA chooses (auto or unset); the student's own stay."""
    if not setup:
        return {}
    cfg = ctx.load_config()
    changed: dict[str, str] = {}
    for role, s in setup.items():
        cur = cfg.backend.roles.get(role)
        if cur is not None and cur.kind and not cur.auto:
            continue
        new = cfgmod.RoleBackend(kind=s["kind"], model=s["model"], auto=True, effort=s.get("effort", ""))
        if cur != new:
            cfg.backend.roles[role] = new
            changed[role] = f"{s['kind']}:{s['model']}"
    if changed:
        ctx.save_config(cfg)
        conn = ctx.connect()
        try:
            record_event(conn, "roles_assigned", roles=changed)
        finally:
            conn.close()
    return changed


def set_up(ctx: Any, kinds: list[str], force: bool = False) -> dict[str, str]:
    """Try the services' models, ask Main for the setup, apply it to LINJA's own choices."""
    for kind in kinds:
        survey(ctx, kind, force)
    cfg = ctx.load_config()
    try:
        chat = ctx.backend(cfg, "main")
    except Exception:  # noqa: BLE001 - the rules choose
        chat = None
    return apply(ctx, recommend(ctx, chat, kinds))
