"""Who uses which AI, chosen for the student (REQUIREMENTS §7 接好 AI 后五个角色立即分好工,
ARCHITECTURE §8 自动分工).

As soon as one AI works, every role that has no working AI gets the strongest one that does,
so the first question to Main never fails because Main still points at a backend the student
does not have. What the student chose in "Who uses which AI" stays, unless it stopped working."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Iterable
from typing import Any

from linja.core.db import record_event
from linja.settings import config as cfgmod

log = logging.getLogger(__name__)

# Strongest first. Codex leads: it signs in with a plan, needs no key and does files itself.
PREFERENCE: tuple[str, ...] = (
    "codex", "claude", "openai", "gemini", "deepseek", "kimi", "qwen", "glm", "doubao", "openai_compat", "local",
)  # fmt: skip

# Kinds whose last connection test failed in this process; they are passed over until one passes.
_FAILED: set[str] = set()
_LOCK = threading.Lock()


def tested(kind: str, ok: bool) -> None:
    with _LOCK:
        if ok:
            _FAILED.discard(kind)
        else:
            _FAILED.add(kind)


def ready_kinds(found: Iterable[dict[str, Any]]) -> list[str]:
    """Kinds that can answer now: a signed-in command-line agent, or an API with a key (or, for a
    model of one's own, an address and a model). Strongest first; failed tests left out."""
    ready = {str(b["name"]) for b in found if b.get("installed") and b.get("logged_in")}
    with _LOCK:
        return [k for k in PREFERENCE if k in ready and k not in _FAILED]


def _searches(cfg: cfgmod.Config, kind: str) -> bool:
    if kind == "codex":
        return True
    provider = cfg.backend.api.get(kind)
    return bool(provider and provider.search)


def plan(cfg: cfgmod.Config, usable: list[str]) -> dict[str, str]:
    """The roles to change and the kind each gets. Pure: nothing is saved."""
    if not usable:
        return {}
    best = usable[0]
    # The Searcher prefers an AI that can search the web, if there is one at all.
    searcher = next((k for k in usable if _searches(cfg, k)), best)
    out: dict[str, str] = {}
    for role in cfgmod.ROLES:
        chosen = cfg.backend.roles.get(role)
        want = searcher if role == "searcher" else best
        kind = (chosen.kind if chosen is not None and chosen.kind else "") or cfg.backend.kind
        own = chosen is not None and bool(chosen.kind) and not chosen.auto
        if own and kind in usable:
            continue  # the student's choice, and it works
        if chosen is not None and chosen.auto and kind == want:
            continue
        # Otherwise LINJA chooses, and moves its own earlier choice up when a stronger AI arrives.
        # A role that only followed the general setting is written down too, so "who uses which"
        # shows a choice.
        out[role] = want
    return out


def ensure(ctx: Any, found: Iterable[dict[str, Any]] | None = None) -> dict[str, str]:
    """Give every role without a working AI the strongest working one; saved at once. Returns the
    roles that changed (empty when nothing did). ``ctx`` is a services.Context."""
    if found is None:
        from linja import services

        found = services.backends(ctx, assign=False)
    usable = ready_kinds(found)
    cfg = ctx.load_config()
    changes = plan(cfg, usable)
    if not changes and (not usable or cfg.backend.kind in usable):
        return {}
    for role, kind in changes.items():
        cfg.backend.roles[role] = cfgmod.RoleBackend(kind=kind, model="", auto=True)
    if usable and cfg.backend.kind not in usable:
        cfg.backend.kind, cfg.backend.model = usable[0], None
    ctx.save_config(cfg)
    if changes:
        conn = ctx.connect()
        try:
            record_event(conn, "roles_assigned", roles=changes)
        finally:
            conn.close()
        log.info("roles given an AI: %s", changes)
    return changes


# ------------------------------------------------------------------ a model when none is named

_SKIP = re.compile(r"mini|nano|audio|realtime|tts|transcribe|search|image|instruct|embed|oss|pro\b|preview|codex")
_VERSION = re.compile(r"^gpt-(\d+(?:\.\d+)?)")


def pick_model(kind: str, ids: list[str]) -> str:
    """A model for a service LINJA has no default for, from its own list: for OpenAI the newest
    general GPT model, otherwise the first one that is not for embeddings. The connection test
    right after tells whether it answers."""
    if kind == "openai":
        best: tuple[float, int, str] | None = None
        for mid in ids:
            m = _VERSION.match(mid)
            if m is None or _SKIP.search(mid):
                continue
            key = (float(m.group(1)), -len(mid), mid)  # newest; the plain name over dated snapshots
            if best is None or key > best:
                best = key
        return best[2] if best else ""
    return next((m for m in ids if "embed" not in m.lower()), "")
