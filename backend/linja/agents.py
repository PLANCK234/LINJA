"""What the four agents are doing right now, for the workbench (REQUIREMENTS §7,
ARCHITECTURE §14 "工作台", DESIGN "工作台"). Derived from the database on each call;
nothing here is stored, so it can never disagree with the runs themselves.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from linja.i18n import t
from linja.settings.config import ROLES

AWAKE_FOR = timedelta(minutes=10)  # after this long without work an agent dozes off
EDGES = [("main", "solver"), ("solver", "coach"), ("coach", "translator"), ("main", "coach"), ("main", "searcher")]
STEP_ROLE = {"QUEUED": "main", "ANALYZING": "main", "SOLVING": "solver", "REVIEWING": "main", "DISTILLING": "coach"}
# Events that show a role did something, by role (the latest one counts).
ACTIVITY = {
    "main": ("library_changed", "sync_completed", "run_started"),
    "solver": ("revision_failed",),
    "coach": ("learning_finished",),
    "translator": ("translation_ready",),
    "searcher": ("material_collected",),
}


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _last_active(conn: sqlite3.Connection, role: str) -> str | None:
    types = ACTIVITY[role]
    marks = ",".join("?" for _ in types)
    row = conn.execute(f"SELECT MAX(at) FROM event WHERE type IN ({marks})", types).fetchone()
    step_states = [s for s, r in STEP_ROLE.items() if r == role]
    smarks = ",".join("?" for _ in step_states)
    step = conn.execute(
        f"SELECT MAX(at) FROM event WHERE type = 'state_changed' AND json_extract(payload, '$.frm') IN ({smarks})",
        step_states,
    ).fetchone()
    found = [x for x in (row[0], step[0]) if x]
    return max(found) if found else None


def state(
    conn: sqlite3.Connection, sync_running: bool = False, now: datetime | None = None, translating: str = ""
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    agents: dict[str, dict[str, Any]] = {}
    for role in ROLES:
        last = _last_active(conn, role)
        awake = last is not None and last >= _iso(now - AWAKE_FOR)
        agents[role] = {
            "role": role,
            "state": "idle" if awake else "sleeping",
            "task": t("agents.idle") if awake else t("agents.sleeping"),
            "assignment_id": None,
            "course_id": None,
        }
    edges = [{"from": a, "to": b, "active": False, "back": False} for a, b in EDGES]

    def work(role: str, task: str, **ids: Any) -> None:
        agents[role].update(state="working", task=task, **ids)

    def flow(a: str, b: str, back: bool = False) -> None:
        for e in edges:
            if {e["from"], e["to"]} == {a, b}:
                e["active"], e["back"] = True, back

    run = conn.execute(
        "SELECT r.*, a.title, a.course_id FROM run r JOIN assignment a ON a.id = r.assignment_id "
        "WHERE r.status = 'running' ORDER BY r.id DESC LIMIT 1"
    ).fetchone()
    if run is not None:
        role = STEP_ROLE.get(run["step"] or "QUEUED", "main")
        work(role, t(f"agents.task.{role}", title=run["title"]), assignment_id=run["assignment_id"])
        if role == "solver":
            if run["rounds"] > 1:
                flow("main", "solver", back=True)  # sent back for revision
            else:
                flow("main", "solver")
        elif role == "coach":
            flow("solver", "coach")

    batch = conn.execute(
        "SELECT b.*, c.code FROM learning_batch b JOIN course c ON c.id = b.course_id "
        "WHERE b.status = 'running' LIMIT 1"
    ).fetchone()
    if batch is not None and agents["coach"]["state"] != "working":
        work("coach", t("agents.task.learning", course=batch["code"]), course_id=batch["course_id"])
        if batch["reason"] == "materials_changed":
            flow("main", "coach")

    if translating and agents["translator"]["state"] != "working":
        work("translator", t("agents.task.translating", course=translating))
        flow("coach", "translator")

    # The Searcher collecting material for a course of one's own (REQUIREMENTS §4.15).
    from linja import services

    collecting = sorted(n for n in services._BUSY if n.startswith("collect:"))
    if collecting:
        cid = int(collecting[0].split(":")[1])
        row = conn.execute("SELECT name FROM course WHERE id = ?", (cid,)).fetchone()
        work("searcher", t("agents.task.searching", course=row["name"] if row else ""), course_id=cid)
        flow("main", "searcher")

    if sync_running and agents["main"]["state"] != "working":
        work("main", t("agents.task.sync"))

    return {"agents": [agents[r] for r in ROLES], "edges": edges}
