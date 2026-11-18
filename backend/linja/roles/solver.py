"""Solver status contract (ARCHITECTURE §7) and the orchestrator's re-check.

The Solver's self-report is not trusted: listed deliverables must exist inside
the work directory, a failed check or a DONE without deliverables downgrades to
PARTIAL, and a missing or malformed status.json counts as BLOCKED.

Not done yet: re-running the Solver's own checks (e.g. pytest). There is no
generic way to do that from status.json alone; it arrives with the coding pack's
declared verification steps (M2).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STATUSES = ("DONE", "PARTIAL", "BLOCKED")


@dataclass
class StatusReview:
    reported: str | None
    final: str
    problems: list[str] = field(default_factory=list)
    summary: str = ""
    unfinished: list[dict[str, str]] = field(default_factory=list)
    needs_user: list[dict[str, str]] = field(default_factory=list)
    deliverables: list[dict[str, Any]] = field(default_factory=list)


def _items(data: dict[str, Any], key: str) -> list[dict[str, str]]:
    out = []
    for it in data.get(key) or []:
        if isinstance(it, dict):
            out.append({"item": str(it.get("item", "")), "reason": str(it.get("reason", ""))})
    return out


def review_status(workdir: Path) -> StatusReview:
    path = workdir / "status.json"
    if not path.is_file():
        return StatusReview(None, "BLOCKED", ["status.json missing"])
    try:
        # utf-8-sig: Windows tools (PowerShell) often write a BOM; it is not an error.
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as err:
        return StatusReview(None, "BLOCKED", [f"status.json unreadable: {err}"])
    if not isinstance(data, dict):
        return StatusReview(None, "BLOCKED", ["status.json is not an object"])
    reported = data.get("status")
    if reported not in STATUSES:
        return StatusReview(str(reported), "BLOCKED", [f"invalid status {reported!r}"])

    problems: list[str] = []
    root = workdir.resolve()
    deliverables = [d for d in data.get("deliverables") or [] if isinstance(d, dict)]
    for d in deliverables:
        rel = d.get("path")
        if not rel:
            problems.append("deliverable without path")
            continue
        target = (workdir / str(rel)).resolve()
        if not target.is_relative_to(root):
            problems.append(f"deliverable outside workdir: {rel}")
        elif not target.exists():
            problems.append(f"deliverable missing: {rel}")
    for v in data.get("verification") or []:
        if isinstance(v, dict) and v.get("result") == "fail":
            problems.append(f"verification failed: {v.get('check')}")
    if reported == "DONE" and not deliverables:
        problems.append("DONE without deliverables")

    final = "PARTIAL" if reported == "DONE" and problems else reported
    return StatusReview(
        reported=reported,
        final=final,
        problems=problems,
        summary=str(data.get("summary", "")),
        unfinished=_items(data, "unfinished"),
        needs_user=_items(data, "needs_user"),
        deliverables=deliverables,
    )
