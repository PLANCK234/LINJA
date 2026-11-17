"""Desktop pet state (ARCHITECTURE §14, DESIGN.md §6). The pet window only renders what
this returns; deciding *what* the pet shows is business logic and lives here (§1).

Bubble copy follows DESIGN §6 and §8: facts and the next step, at most two buttons,
no exclamation marks.
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from linja.core import activity
from linja.core.states import IN_PROGRESS
from linja.i18n import t

ISO = "%Y-%m-%dT%H:%M:%SZ"


@dataclass
class Bubble:
    text: str
    actions: list[dict[str, str]] = field(default_factory=list)  # {label, href}, at most two
    sticky: bool = False  # "needs you" and urgent stay until dismissed (DESIGN §6)


@dataclass
class PetState:
    state: str  # idle | new_assignment | working | done | needs_you | deadline | submission
    urgent: bool = False
    target: str = "#/"  # where clicking the pet should go
    bubble: Bubble | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _iso(dt: datetime) -> str:
    return dt.strftime(ISO)


def pet_state(conn: sqlite3.Connection, focus: bool = False, now: datetime | None = None) -> PetState:
    now = now or datetime.now(UTC)

    # 1. Submission result that is not a confirmed success.
    sub = conn.execute(
        "SELECT s.status, a.id, a.title FROM submission s JOIN assignment a ON a.id = s.assignment_id "
        "WHERE s.status IN ('UNCONFIRMED', 'FAILED') AND s.updated_at >= ? ORDER BY s.id DESC LIMIT 1",
        (_iso(now - timedelta(days=2)),),
    ).fetchone()
    if sub is not None:
        return PetState(
            "submission",
            urgent=True,
            target=f"#/assignments/{sub['id']}",
            bubble=Bubble(
                t(f"pet.submission.{sub['status']}", title=sub["title"]),
                [{"label": t("pet.open"), "href": f"#/assignments/{sub['id']}"}],
                sticky=True,
            ),
        )

    # 2. Something only the student can do.
    blocking = conn.execute(
        "SELECT t.assignment_id, a.title FROM todo t LEFT JOIN assignment a ON a.id = t.assignment_id "
        "WHERE t.status = 'open' AND t.level = 'blocking' "
        f"AND (t.assignment_id IS NULL OR {activity.active_sql('a')}) ORDER BY a.due_at IS NULL, a.due_at, t.id",
        (activity.now_iso(now),),
    ).fetchall()
    if blocking:
        first = blocking[0]
        href = f"#/assignments/{first['assignment_id']}" if first["assignment_id"] else "#/"
        text = t("pet.needs_you", n=len(blocking), title=first["title"] or t("cli.todo_global"))
        return PetState(
            "needs_you",
            target=href,
            bubble=Bubble(text, [{"label": t("pet.open"), "href": href}], sticky=True),
        )

    # 3. Due within 3 hours and not submitted.
    def due_within(hours: int) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT a.id, a.title, a.due_at FROM assignment a WHERE a.due_at > ? AND a.due_at <= ? AND NOT EXISTS "
            "(SELECT 1 FROM submission s WHERE s.assignment_id = a.id AND s.status = 'CONFIRMED') "
            f"AND {activity.active_sql('a')} ORDER BY a.due_at LIMIT 1",
            (_iso(now), _iso(now + timedelta(hours=hours)), activity.now_iso(now)),
        ).fetchone()

    soon = due_within(3)
    if soon is not None:
        return PetState(
            "deadline",
            urgent=True,
            target=f"#/assignments/{soon['id']}",
            bubble=Bubble(
                t("pet.deadline", title=soon["title"]),
                [{"label": t("pet.open"), "href": f"#/assignments/{soon['id']}"}],
                sticky=True,
            ),
        )

    def quiet(state: PetState) -> PetState:
        # Focus mode: only urgent bubbles (DESIGN §6).
        if focus:
            state.bubble = None
        return state

    # 4. Working.
    placeholders = ",".join("?" for _ in IN_PROGRESS)
    working = conn.execute(
        f"SELECT COUNT(*) FROM assignment WHERE state IN ({placeholders})", tuple(IN_PROGRESS)
    ).fetchone()[0]
    if working:
        return PetState("working")  # no bubble while working (DESIGN §6 table)

    # 5. Newly discovered, waiting for a decision.
    new = conn.execute(
        "SELECT a.id, a.title FROM assignment a WHERE a.state = 'AWAITING_GO' AND a.discovered_at >= ? "
        f"AND {activity.active_sql('a')} ORDER BY a.id DESC",
        (_iso(now - timedelta(days=1)), activity.now_iso(now)),
    ).fetchall()
    if new:
        return quiet(
            PetState(
                "new_assignment",
                target=f"#/assignments/{new[0]['id']}",
                bubble=Bubble(
                    t("pet.new", n=len(new), title=new[0]["title"]),
                    [{"label": t("pet.open"), "href": f"#/assignments/{new[0]['id']}"}],
                ),
            )
        )

    # 6. Just finished.
    done = conn.execute(
        "SELECT r.status, a.id, a.title FROM run r JOIN assignment a ON a.id = r.assignment_id "
        "WHERE r.finished_at >= ? AND r.status IN ('done', 'partial') ORDER BY r.id DESC LIMIT 1",
        (_iso(now - timedelta(minutes=10)),),
    ).fetchone()
    if done is not None:
        return quiet(
            PetState(
                "done",
                target=f"#/assignments/{done['id']}",
                bubble=Bubble(t(f"pet.done.{done['status']}", title=done["title"])),
            )
        )

    # 7. Due within 24 hours.
    later = due_within(24)
    if later is not None:
        return quiet(
            PetState(
                "deadline",
                target=f"#/assignments/{later['id']}",
                bubble=Bubble(t("pet.deadline_day", title=later["title"])),
            )
        )

    return PetState("idle")
