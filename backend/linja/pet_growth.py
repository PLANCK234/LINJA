"""Local desk pet progression. The ledger contains no question content or answers."""

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from linja.core.db import record_event

SKILLS = {
    "study_bow": (5, 1, 1),
    "heart_spin": (12, 2, 2),
    "ribbon_dance": (22, 4, 3),
    "encore": (40, 7, 4),
}
STAGES = (("partner", 40, 7), ("close", 22, 4), ("familiar", 12, 2), ("new", 0, 0))
INTERACTIONS = {"pat", "highfive", "rps"}


def _iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def record_study(
    conn: sqlite3.Connection, attempt: sqlite3.Row, kind: str, review: sqlite3.Row | None, now: datetime
) -> None:
    qid = str(attempt["question_id"])
    at = _iso(now)
    # Award at most once per review stage even if repeated mistakes reset the review schedule.
    due = (
        bool(attempt["correct"])
        and review is not None
        and not review["graduated"]
        and review["due_at"] <= attempt["created_at"]
        and review["updated_at"] < attempt["created_at"]
    )
    if due and review is not None:
        category, key, affinity = "review", f"review:{qid}:{review['stage']}", 3
    else:
        category, key, affinity = "study", f"study:{qid}", 2 + int(bool(attempt["correct"]))
    effort = 3 if kind == "code" else 1
    added = conn.execute(
        "INSERT INTO pet_growth (key, kind, at, item, affinity, effort, attempt_id) "
        "SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM pet_growth WHERE at > ?) "
        "AND (? = 'review' OR NOT EXISTS "
        "(SELECT 1 FROM pet_growth WHERE kind IN ('study', 'review') AND item = ?)) "
        "AND (SELECT COUNT(*) FROM pet_growth WHERE kind IN ('study', 'review') AND at >= ?) < 10 "
        "ON CONFLICT DO NOTHING",
        (key, category, at, qid, affinity, effort, attempt["id"], at, category, qid, at[:10]),
    ).rowcount
    if added:
        record_event(conn, "pet_growth_changed")


def interact(conn: sqlite3.Connection, action: str, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    if action not in INTERACTIONS:
        raise LookupError(action)
    at = _iso(now)
    added = conn.execute(
        "INSERT INTO pet_growth (key, kind, at, item, affinity) SELECT ?, 'interaction', ?, ?, 1 "
        "WHERE NOT EXISTS (SELECT 1 FROM pet_growth WHERE at > ?) "
        "AND NOT EXISTS (SELECT 1 FROM pet_growth WHERE kind = 'interaction' AND item = ? AND at > ?) "
        "ON CONFLICT DO NOTHING",
        (f"interaction:{action}:{at[:10]}", at, action, at, action, _iso(now - timedelta(hours=20))),
    ).rowcount
    if added:
        record_event(conn, "pet_growth_changed")
    return view(conn, now)


def view(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    days: dict[str, tuple[int, bool]] = {}
    unlocks: dict[str, str] = {}
    memories = []
    seen = set()
    affinity = spent = 0
    mood = "calm"
    mood_until = None
    current, recent = _iso(now), _iso(now - timedelta(minutes=20))
    for row in conn.execute("SELECT * FROM pet_growth ORDER BY at, rowid"):
        kind, at = row["kind"], row["at"]
        affinity += row["affinity"]
        spent += row["spent"]
        if kind in {"study", "review"}:
            effort, reviewed = days.get(at[:10], (0, False))
            days[at[:10]] = effort + row["effort"], reviewed or kind == "review"
        if kind == "skill":
            unlocks[row["item"]] = at
            memories.append({"kind": kind, "at": at, "skill": row["item"]})
        elif kind in {"study", "review"} and kind not in seen:
            seen.add(kind)
            memories.append({"kind": kind, "at": at})
        if kind != "skill" and recent < at <= current:
            mood = "playful" if kind == "interaction" else "happy"
            mood_until = _iso(datetime.fromisoformat(at) + timedelta(minutes=20))
    stars = sum(int(effort >= 3) + int(reviewed) for effort, reviewed in days.values()) - spent
    effort, reviewed = days.get(_iso(now)[:10], (0, False))
    stage = next(name for name, points, visits in STAGES if affinity >= points and len(days) >= visits)
    return {
        "affinity": affinity,
        "learning_days": len(days),
        "stars": stars,
        "stage": stage,
        "mood": mood,
        "mood_until": mood_until,
        "today_effort": min(3, effort),
        "today_reviewed": reviewed,
        "skills": [
            {
                "id": key,
                "affinity": points,
                "days": visits,
                "stars": cost,
                "unlocked": key in unlocks,
                "ready": key not in unlocks and affinity >= points and len(days) >= visits and stars >= cost,
            }
            for key, (points, visits, cost) in SKILLS.items()
        ],
        "memories": memories[::-1],
    }


def unlock(conn: sqlite3.Connection, skill: str, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    if skill not in SKILLS:
        raise LookupError(skill)
    conn.execute("BEGIN IMMEDIATE")
    try:
        state = view(conn, now)
        target = next(item for item in state["skills"] if item["id"] == skill)
        if target["ready"] and conn.execute("SELECT 1 FROM pet_growth WHERE at > ?", (_iso(now),)).fetchone() is None:
            conn.execute(
                "INSERT INTO pet_growth (key, kind, at, item, spent) VALUES (?, 'skill', ?, ?, ?)",
                (f"skill:{skill}", _iso(now), skill, target["stars"]),
            )
            record_event(conn, "pet_growth_changed")
            state = view(conn, now)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return state
