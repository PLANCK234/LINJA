"""Raising the desk pet (REQUIREMENTS 桌宠养成, ARCHITECTURE §13.1).

Everything is worked out from a ledger that only grows and from the clock. Rewards come from
real study: one question counts once (a due review again), and a day has a limit, so there is
nothing to gain by clicking. Nothing is ever taken away; her needs sink slowly to a floor and
no further. The ledger holds no question content and no answers.
"""

from __future__ import annotations

import functools
import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from linja.core import petctx
from linja.core.db import record_event

ISO = "%Y-%m-%dT%H:%M:%SZ"

# ---------------------------------------------------------------------- what there is

ATTRS = ("insight", "memory", "logic", "words", "craft", "grit")
KIND_ATTR = {
    "true_false": "insight", "choice": "insight", "fill": "memory", "calculation": "logic",
    "short_answer": "words", "code": "craft",
}  # fmt: skip
MAX_LEVEL = 50
DAILY_STUDY = 40  # answers a day that count; the second half for less
STAGES = (("partner", 400, 10), ("close", 160, 5), ("familiar", 50, 2), ("new", 0, 0))  # bond, days of study

# Motions learned at a level; the rest she knows from the start and shows at their moment.
LEARNED = {
    2: "bunny", 3: "duck", 4: "study_bow", 5: "clapdance", 6: "armwave", 8: "heart_spin", 10: "hipswing",
    12: "cheerdance", 14: "ribbon_dance", 16: "twirl", 18: "disco", 20: "headbang", 23: "moonwalk", 26: "robot",
    30: "encore",
}  # fmt: skip

# Snacks: what they do, and what one costs in stars.
SNACKS: dict[str, dict[str, int]] = {
    "milk": {"fullness": 25, "joy": 4, "energy": 0, "cost": 1},
    "pudding": {"fullness": 30, "joy": 8, "energy": 0, "cost": 2},
    "bento": {"fullness": 60, "joy": 5, "energy": 10, "cost": 3},
    "tea": {"fullness": 8, "joy": 5, "energy": 35, "cost": 2},
}
# Things to wear: where, from which level, and the cost.
WEAR: dict[str, dict[str, Any]] = {
    "sprout": {"slot": "head", "level": 1, "cost": 2},
    "starpin": {"slot": "head", "level": 3, "cost": 3},
    "glasses": {"slot": "face", "level": 4, "cost": 4},
    "flower": {"slot": "head", "level": 6, "cost": 4},
    "scarf": {"slot": "neck", "level": 8, "cost": 5},
    "headphones": {"slot": "head", "level": 10, "cost": 6},
    "shades": {"slot": "face", "level": 12, "cost": 6},
    "bell": {"slot": "neck", "level": 14, "cost": 6},
    "wings": {"slot": "back", "level": 18, "cost": 10},
    "crown": {"slot": "head", "level": 22, "cost": 12},
    "halo": {"slot": "head", "level": 28, "cost": 15},
    "aura": {"slot": "back", "level": 35, "cost": 18},
}
SLOTS = ("head", "face", "neck", "back")

# Once in a while each; what a click can bring is small and does not add up.
INTERACTIONS: dict[str, dict[str, Any]] = {
    "meet": {"bond": 2, "joy": 6, "every": timedelta(hours=12)},
    "pat": {"bond": 1, "joy": 4, "every": timedelta(minutes=20), "daily": 3},
    "highfive": {"bond": 1, "joy": 3, "every": timedelta(hours=2), "daily": 2},
    "rps": {"bond": 1, "joy": 5, "energy": -2, "every": timedelta(hours=1), "daily": 3},
    "play": {"bond": 1, "joy": 5, "energy": -4, "every": timedelta(hours=2), "daily": 2},
    "dance": {"bond": 0, "joy": 2, "energy": -3, "every": timedelta(minutes=30), "daily": 4},
    "poke": {"bond": 0, "joy": -1, "every": timedelta(0), "daily": 0},
}

NEED_FLOOR = {"fullness": 18.0, "energy": 18.0, "joy": 35.0}
NEED_START = {"fullness": 72.0, "energy": 80.0, "joy": 65.0}
# Per hour. Joy drifts towards its middle from both sides; energy comes back at night.
FULL_PER_HOUR = -4.0
ENERGY_DAY, ENERGY_NIGHT = -2.2, 9.0
JOY_MIDDLE, JOY_PER_HOUR = 60.0, 4.0


# ------------------------------------------------------------------------- which pet

PETS = petctx.PETS
FORMS = ((30, 4), (15, 3), (5, 2), (1, 1))  # from which level a form is reached


def form_of(level: int) -> int:
    return next(f for at, f in FORMS if level >= at)


def active(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM pet_state WHERE key = 'active'").fetchone()
    try:
        pet = json.loads(row[0]) if row else petctx.DEFAULT
    except json.JSONDecodeError:
        pet = petctx.DEFAULT
    return pet if pet in PETS else petctx.DEFAULT


def set_active(conn: sqlite3.Connection, pet: str) -> None:
    if pet not in PETS:
        raise ValueError(f"no such pet {pet!r}")
    if active(conn) != pet:
        conn.execute(
            "INSERT INTO pet_state (key, value) VALUES ('active', ?) ON CONFLICT (key) DO UPDATE SET "
            "value = excluded.value",
            (json.dumps(pet),),
        )
        record_event(conn, "pet_growth_changed")


# ------------------------------------------------------------------ which pets are open

# REQUIREMENTS 五只桌宠 (owner, 2026-11-26): one pet to begin with; when the levels of the open
# pets add up to these, one more may be chosen.
UNLOCK_AT = (5, 12, 20, 30)


class PetLocked(ValueError):
    pass


def unlocked(conn: sqlite3.Connection) -> list[str]:
    row = conn.execute("SELECT value FROM pet_state WHERE key = 'unlocked'").fetchone()
    if row is not None:
        return [p for p in json.loads(row[0]) if p in PETS]
    # Before 2026-11-26 every pet was open: the ones with progress stay open.
    had = {r[0] for r in conn.execute("SELECT DISTINCT pet FROM pet_ledger")}
    out = [p for p in PETS if p in had]
    if out:
        _set_unlocked(conn, out)
    return out


def _set_unlocked(conn: sqlite3.Connection, pets: list[str]) -> None:
    conn.execute(
        "INSERT INTO pet_state (key, value) VALUES ('unlocked', ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (json.dumps(pets),),
    )


def unlock_state(conn: sqlite3.Connection) -> dict[str, Any]:
    """Open pets, how many more may be chosen now, and the level total that opens the next."""
    open_ = unlocked(conn)
    total = sum(level_of(_xp(conn, pet=p))[0] for p in open_)
    slots = 1 + sum(1 for x in UNLOCK_AT if total >= x)
    nxt = next((x for x in UNLOCK_AT if total < x), None)
    return {
        "unlocked": open_,
        "free": max(0, min(slots, len(PETS)) - len(open_)),
        "total_level": total,
        "next_at": nxt,
        "first": not open_,
    }


def choose(conn: sqlite3.Connection, pet: str) -> dict[str, Any]:
    """The student picks a pet: the first one, or a new one when a place is free. It comes out."""
    if pet not in PETS:
        raise ValueError(f"no such pet {pet!r}")
    st = unlock_state(conn)
    if pet not in st["unlocked"]:
        if st["free"] <= 0:
            raise PetLocked(f"{pet} is not unlocked yet")
        _set_unlocked(conn, [*st["unlocked"], pet])
        moment(conn, "unlocked", pet=pet)
    set_active(conn, pet)
    return unlock_state(conn)


def _tell_unlock(conn: sqlite3.Connection) -> None:
    """Once per new place: the pet window and the home page say a new friend may come."""
    st = unlock_state(conn)
    places = len(st["unlocked"]) + st["free"]
    told = _stored(conn, "unlock_told", 1)
    if st["unlocked"] and st["free"] > 0 and places > told:
        _store(conn, "unlock_told", places)
        moment(conn, "unlock_ready", free=st["free"])


F = TypeVar("F", bound=Callable[..., Any])


def for_pet(fn: F) -> F:
    """The pet a call is about: ``pet=`` if given, the one already meant, or the active one."""

    @functools.wraps(fn)
    def inner(conn: sqlite3.Connection, *args: Any, pet: str | None = None, **kwargs: Any) -> Any:
        if pet is None and petctx.current.get() is not None:
            return fn(conn, *args, **kwargs)
        if pet is not None and pet not in PETS:
            raise LookupError(pet)
        token = petctx.current.set(pet or active(conn))
        try:
            return fn(conn, *args, **kwargs)
        finally:
            petctx.current.reset(token)

    return inner  # type: ignore[return-value]


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime(ISO)


def _parse(text: str) -> datetime:
    return datetime.strptime(text, ISO).replace(tzinfo=UTC)


def _day(value: datetime) -> str:
    """The student's own day."""
    return value.astimezone().strftime("%Y-%m-%d")


def _day_start(now: datetime) -> str:
    return _iso(now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0))


# ------------------------------------------------------------------------- the ledger


@for_pet
def add(
    conn: sqlite3.Connection, key: str, kind: str, now: datetime, *, item: str = "", xp: int = 0, bond: int = 0,
    stars: int = 0, attr: str = "", attempt_id: int | None = None,
) -> bool:  # fmt: skip
    """One entry; False when its key is already there."""
    added = conn.execute(
        "INSERT INTO pet_ledger (pet, key, at, kind, item, xp, bond, stars, attr, attempt_id) "
        "VALUES (cur_pet(), ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        (key, _iso(now), kind, item, xp, bond, stars, attr, attempt_id),
    ).rowcount
    return bool(added)


def moment(conn: sqlite3.Connection, what: str, **payload: Any) -> None:
    """Something the pet reacts to (petLife.ts), once."""
    record_event(conn, "pet_moment", moment=what, **payload)


def level_of(xp: int) -> tuple[int, int, int]:
    """Level, experience within it, and what the next one takes."""
    level = 1
    need = 40
    while xp >= need and level < MAX_LEVEL:
        xp -= need
        level += 1
        need = 30 + 12 * level
    return level, xp, need


@for_pet
def _xp(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COALESCE(SUM(xp), 0) FROM pet_ledger WHERE pet = cur_pet()").fetchone()[0])


@for_pet
def settle_levels(conn: sqlite3.Connection, now: datetime) -> None:
    """Rewards of every level reached: a star, a snack every other level, perhaps a new dance."""
    level, _, _ = level_of(_xp(conn))
    for n in range(2, level + 1):
        if not add(conn, f"level:{n}", "level", now, item=str(n), stars=1 + (n % 5 == 0)):
            continue
        if form_of(n) != form_of(n - 1) and add(conn, f"evolve:{form_of(n)}", "evolve", now, item=str(form_of(n))):
            moment(conn, "evolve", form=form_of(n), pet=petctx.name())
        snack = list(SNACKS)[n % len(SNACKS)]
        if n % 2 == 0:
            give(conn, snack)
        moment(conn, "level_up", level=n, learned=LEARNED.get(n, ""), snack=snack if n % 2 == 0 else "")
        _tell_unlock(conn)


def _changed(conn: sqlite3.Connection) -> None:
    record_event(conn, "pet_growth_changed")


# ---------------------------------------------------------------------------- study


@for_pet
def record_study(
    conn: sqlite3.Connection, attempt: sqlite3.Row, kind: str, review: sqlite3.Row | None, now: datetime
) -> None:
    """A scored answer (practice._settle). The same question counts once, a due review each time."""
    qid, right = str(attempt["question_id"]), bool(attempt["correct"])
    due = (
        right and review is not None and not review["graduated"]
        and review["due_at"] <= attempt["created_at"] and review["updated_at"] < attempt["created_at"]
    )  # fmt: skip
    today = conn.execute(
        "SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind IN ('study', 'review') AND at >= ?",
        (_day_start(now),),
    ).fetchone()[0]
    if today < DAILY_STUDY:
        if due and review is not None:
            xp, bond, key, what, attr = 16, 3, f"review:{qid}:{review['stage']}:{review['due_at']}", "review", "grit"
        else:
            xp, bond, key, what = (10 if right else 4), (2 if right else 1), f"study:{qid}", "study"
            attr = KIND_ATTR.get(kind, "insight")
        if kind == "code":
            xp *= 2
        if today >= DAILY_STUDY // 2:
            xp = (xp + 1) // 2
        if add(conn, key, what, now, item=qid, xp=xp, bond=bond, attr=attr, attempt_id=attempt["id"]):
            _change_needs(conn, now, joy=2 if right else -0.5, energy=-0.6)
            settle_levels(conn, now)
    if right:
        streak = _run_of(_recent(conn, now), 1)
        if streak == 3 or (streak and streak % 5 == 0):
            moment(conn, "streak", n=streak)
    settle_quests(conn, now)
    _changed(conn)


def _recent(conn: sqlite3.Connection, now: datetime, minutes: int = 20) -> list[int]:
    """The latest answers, newest first: 1 right, 0 wrong."""
    return [
        int(r[0])
        for r in conn.execute(
            "SELECT correct FROM attempt WHERE correct IS NOT NULL AND created_at >= ? AND created_at <= ? "
            "ORDER BY id DESC LIMIT 40",
            (_iso(now - timedelta(minutes=minutes)), _iso(now + timedelta(minutes=1))),
        )
    ]


def _run_of(values: list[int], value: int) -> int:
    n = 0
    for v in values:
        if v != value:
            break
        n += 1
    return n


# ---------------------------------------------------------------------------- needs


GLOBAL = ("active", "seed", "unlocked", "unlock_told")  # the rest belongs to one pet


def _key(key: str) -> str:
    return key if key in GLOBAL else f"{petctx.name()}:{key}"


def _stored(conn: sqlite3.Connection, key: str, fallback: Any) -> Any:
    row = conn.execute("SELECT value FROM pet_state WHERE key = ?", (_key(key),)).fetchone()
    if row is None:
        return fallback
    try:
        return json.loads(row[0])
    except json.JSONDecodeError:
        return fallback


def _store(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO pet_state (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (_key(key), json.dumps(value)),
    )


@for_pet
def needs(conn: sqlite3.Connection, now: datetime) -> dict[str, float]:
    """Fullness, energy and joy as they are now: what was stored, moved on by the hours since."""
    saved = _stored(conn, "needs", None)
    if not isinstance(saved, dict) or "at" not in saved:
        return dict(NEED_START)
    out = {k: float(saved.get(k, NEED_START[k])) for k in NEED_START}
    hours = min(72.0, max(0.0, (now - _parse(saved["at"])).total_seconds() / 3600))
    at = _parse(saved["at"])
    while hours > 1e-9:  # an hour at a time: nights are for sleeping
        h = min(1.0, hours)
        night = at.astimezone().hour >= 23 or at.astimezone().hour < 7
        out["energy"] += (ENERGY_NIGHT if night else ENERGY_DAY) * h
        out["fullness"] += FULL_PER_HOUR * h * (0.4 if night else 1)
        step = min(JOY_PER_HOUR * h, abs(out["joy"] - JOY_MIDDLE))
        out["joy"] += step if out["joy"] < JOY_MIDDLE else -step
        for k, floor in NEED_FLOOR.items():
            out[k] = min(100.0, max(min(floor, float(saved.get(k, floor))), out[k]))
        hours -= h
        at += timedelta(hours=h)
    return out


@for_pet
def _change_needs(conn: sqlite3.Connection, now: datetime, **change: float) -> dict[str, float]:
    out = needs(conn, now)
    for k, v in change.items():
        out[k] = min(100.0, max(NEED_FLOOR[k], out[k] + v))
    _store(conn, "needs", {**{k: round(v, 2) for k, v in out.items()}, "at": _iso(now)})
    return out


# -------------------------------------------------------------------------- emotion


@for_pet
def emotion(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    """How she feels, and why. The first rule that holds; what just happened comes before how
    the day is going. ``why`` names a line in the catalogs with its numbers."""

    def feel(what: str, why: str, **params: Any) -> dict[str, Any]:
        return {"id": what, "why": why, "params": params}

    def since(minutes: float) -> str:
        return _iso(now - timedelta(minutes=minutes))

    state = needs(conn, now)
    latest = conn.execute(
        "SELECT * FROM pet_ledger WHERE pet = cur_pet() AND at >= ? AND kind IN ('level', 'friend', "
        "'quest', 'snack', 'game') "
        "ORDER BY at DESC, rowid DESC LIMIT 1",
        (since(8),),
    ).fetchone()
    answers = _recent(conn, now)
    right, wrong = _run_of(answers, 1), _run_of(answers, 0)
    if wrong >= 3:
        return feel("caring", "comfort", n=wrong)  # she is on your side, not cross
    if latest is not None and latest["kind"] == "level":
        return feel("proud", "level", n=int(latest["item"]))
    if latest is not None and latest["kind"] == "friend":
        return feel("proud", "friend")
    if right >= 3:
        return feel("excited", "streak", n=right)
    pokes = conn.execute(
        "SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind = 'interaction' AND item = 'poke' AND at >= ?",
        (since(4),),
    ).fetchone()[0]
    soothed = conn.execute(
        "SELECT 1 FROM pet_ledger WHERE pet = cur_pet() AND at >= ? AND "
        "(kind = 'snack' OR (kind = 'interaction' AND item IN ('pat', 'rps', 'highfive'))) LIMIT 1",
        (since(4),),
    ).fetchone()
    if pokes >= 8 and soothed is None:
        return feel("grumpy", "poked")
    if latest is not None and latest["kind"] == "snack":
        return feel("happy", "snack")
    if latest is not None and latest["kind"] == "quest":
        return feel("happy", "quest")
    met = conn.execute(
        "SELECT at FROM pet_ledger WHERE pet = cur_pet() AND kind = 'interaction' AND item = 'meet' "
        "ORDER BY at DESC LIMIT 2"
    ).fetchall()
    if len(met) == 2 and met[0][0] >= since(15) and _parse(met[0][0]) - _parse(met[1][0]) >= timedelta(days=3):
        return feel("touched", "reunion", n=(_parse(met[0][0]) - _parse(met[1][0])).days)
    if answers and conn.execute("SELECT 1 FROM attempt WHERE created_at >= ? LIMIT 1", (since(4),)).fetchone():
        return feel("focused", "together")
    hour = now.astimezone().hour
    if hour >= 23 or hour < 6:
        return feel("sleepy", "late")
    if state["energy"] < 30:
        return feel("sleepy", "tired")
    if state["fullness"] < 30:
        return feel("hungry", "hungry")
    met = "kind IN ('game', 'snack') OR (kind = 'interaction' AND item != 'poke')"
    last = conn.execute(f"SELECT MAX(at) FROM pet_ledger WHERE pet = cur_pet() AND ({met})").fetchone()[0]
    played = conn.execute(
        f"SELECT MAX(at) FROM pet_ledger WHERE pet = cur_pet() AND ({met}) AND item != 'meet'"
    ).fetchone()[0]
    if played is not None and played >= since(25):
        return feel("playful" if state["joy"] >= 55 else "happy", "company")
    if state["joy"] < 48 and last is not None and last < since(60 * 8):
        return feel("lonely", "quiet")
    if hour < 10 and state["energy"] > 60:
        return feel("fresh", "morning")
    if state["joy"] >= 75:
        return feel("happy", "good")
    return feel("calm", "calm")


# --------------------------------------------------------------------------- quests

QUESTS: dict[str, int] = {
    "answer": 8, "correct": 6, "review": 3, "streak": 5, "battle": 1, "care": 2, "fresh": 5, "show": 3, "meadow": 1,
}  # fmt: skip
PLAY_QUESTS = ("care", "show", "meadow")  # no study in them


@for_pet
def quests(conn: sqlite3.Connection, now: datetime) -> list[dict[str, Any]]:
    """Three small tasks for the student's day, the same all day, different tomorrow."""
    from linja.learning import practice

    day = _day(now)
    start = _day_start(now)
    kept = _stored(conn, "quests", {})
    can_study = conn.execute("SELECT 1 FROM question WHERE retired = 0 LIMIT 1").fetchone() is not None
    # Chosen once a day: a task does not change while it is being done. Only the first questions
    # ever bring the study tasks at once.
    if kept.get("day") != day or kept.get("study") != can_study:
        number = int(day.replace("-", ""))
        if can_study:
            pool = ["battle", "correct", "streak", "fresh"]
            first = "review" if len(practice._due_reviews(conn, now, None)) >= QUESTS["review"] else "answer"
            ids = [first, pool[number % len(pool)], "care"]
        else:  # just installed, or no course has questions yet
            ids = ["care", "show", "meadow"]
        kept = {"day": day, "study": can_study, "ids": ids}
        _store(conn, "quests", kept)
    chosen = [q for q in kept.get("ids", []) if q in QUESTS]

    def count(sql: str, *args: Any) -> int:
        return int(conn.execute(sql, args).fetchone()[0] or 0)

    best = run = 0
    for (value,) in conn.execute(
        "SELECT correct FROM attempt WHERE correct IS NOT NULL AND created_at >= ? ORDER BY id", (start,)
    ):
        run = run + 1 if value else 0
        best = max(best, run)
    have = {
        "answer": count(
            "SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind IN ('study', 'review') AND at >= ?", start
        ),
        "correct": count(
            "SELECT COUNT(DISTINCT question_id) FROM attempt WHERE correct = 1 AND created_at >= ?", start
        ),
        "review": count("SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind = 'review' AND at >= ?", start),
        "streak": best,
        "battle": count(
            "SELECT COUNT(*) FROM pet_battle WHERE pet = cur_pet() AND course_id IS NOT NULL AND "
            "status = 'won' AND finished_at >= ?",
            start,
        ),
        "care": count(
            "SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND at >= ? AND "
            "(kind = 'snack' OR (kind = 'interaction' AND item IN ('pat', 'highfive', 'rps')))",
            start,
        ),
        "show": count("SELECT COUNT(*) FROM pet_motion WHERE pet = cur_pet() AND first_at >= ?", start),
        "meadow": count(
            "SELECT COUNT(*) FROM pet_battle WHERE pet = cur_pet() AND course_id IS NULL AND status IN ('won', 'lost') "
            "AND finished_at >= ?",
            start,
        ),
        "fresh": count("SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind = 'study' AND at >= ?", start),
    }
    out = []
    for q in chosen:
        key = f"quest:{day}:{q}"
        done = conn.execute("SELECT 1 FROM pet_ledger WHERE pet = cur_pet() AND key = ?", (key,)).fetchone() is not None
        out.append(
            {
                "id": q,
                "have": min(have[q], QUESTS[q]),
                "need": QUESTS[q],
                "done": done or have[q] >= QUESTS[q],
                "paid": done,
            }
        )
    return out


@for_pet
def settle_quests(conn: sqlite3.Connection, now: datetime) -> None:
    day = _day(now)
    for q in quests(conn, now):
        if not q["done"] or q["paid"]:
            continue
        # Looking after her and playing are not study: a snack, no experience and no star.
        care = q["id"] in PLAY_QUESTS
        key = f"quest:{day}:{q['id']}"
        if add(conn, key, "quest", now, item=q["id"], xp=0 if care else 25, bond=2, stars=0 if care else 1):
            if care:
                give(conn, "milk")
            moment(conn, "quest_done", quest=q["id"])
            _change_needs(conn, now, joy=6)
    settle_levels(conn, now)


# ------------------------------------------------------------------ things and games


@for_pet
def give(conn: sqlite3.Connection, item: str, n: int = 1) -> None:
    conn.execute(
        "INSERT INTO pet_item (pet, item, n) VALUES (cur_pet(), ?, ?) ON CONFLICT (pet, item) DO "
        "UPDATE SET n = n + excluded.n",
        (item, n),
    )


@for_pet
def items(conn: sqlite3.Connection) -> dict[str, int]:
    return {r["item"]: int(r["n"]) for r in conn.execute("SELECT * FROM pet_item WHERE pet = cur_pet() AND n > 0")}


@for_pet
def stars(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COALESCE(SUM(stars), 0) FROM pet_ledger WHERE pet = cur_pet()").fetchone()[0])


class Refused(ValueError):
    """Not now: ``reason`` names a line in the catalogs."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@for_pet
def interact(conn: sqlite3.Connection, action: str, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    rule = INTERACTIONS.get(action)
    if rule is None:
        raise LookupError(action)
    last = conn.execute(
        "SELECT MAX(at) FROM pet_ledger WHERE pet = cur_pet() AND kind = 'interaction' AND item = ?", (action,)
    ).fetchone()[0]
    today = conn.execute(
        "SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind = 'interaction' AND item = ? AND at >= ?",
        (action, _day_start(now)),
    ).fetchone()[0]
    counts = (last is None or now - _parse(last) >= rule["every"]) and today < rule.get("daily", 99)
    if counts or action == "poke":
        key = f"interaction:{action}:{_iso(now)}"
        if add(conn, key, "interaction", now, item=action, bond=rule["bond"] if counts else 0):
            _change_needs(conn, now, **{k: rule[k] for k in ("joy", "energy") if k in rule})
            if action == "meet":
                _greet(conn, now, _parse(last) if last else None)
            settle_quests(conn, now)
            _changed(conn)
    return view(conn, now)


def _greet(conn: sqlite3.Connection, now: datetime, last: datetime | None) -> None:
    """The first time she is seen in a while."""
    if last is None:
        give(conn, "milk", 2)
        moment(conn, "hello")
        return
    days = (now.astimezone().date() - last.astimezone().date()).days
    if days >= 3:
        moment(conn, "reunion", days=days)
    elif days >= 1:
        moment(conn, "new_day")


@for_pet
def feed(conn: sqlite3.Connection, snack: str, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    if snack not in SNACKS:
        raise LookupError(snack)
    if not items(conn).get(snack):
        raise Refused("none")
    if needs(conn, now)["fullness"] > 94 and SNACKS[snack]["energy"] < 20:
        raise Refused("full")
    if not conn.execute(
        "UPDATE pet_item SET n = n - 1 WHERE pet = cur_pet() AND item = ? AND n > 0", (snack,)
    ).rowcount:
        raise Refused("none")  # another window was faster
    today = conn.execute(
        "SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind = 'snack' AND at >= ?", (_day_start(now),)
    ).fetchone()[0]
    add(conn, f"snack:{_iso(now)}:{snack}:{today}", "snack", now, item=snack, bond=2 if today < 3 else 0)
    s = SNACKS[snack]
    _change_needs(conn, now, fullness=s["fullness"], joy=s["joy"], energy=s["energy"])
    moment(conn, "fed", snack=snack)
    settle_quests(conn, now)
    _changed(conn)
    return view(conn, now)


@for_pet
def buy(conn: sqlite3.Connection, item: str, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    if item not in SNACKS and item not in WEAR:
        raise LookupError(item)
    conn.execute("BEGIN IMMEDIATE")
    try:
        cost = int((SNACKS.get(item) or WEAR[item])["cost"])
        if item in WEAR:
            if items(conn).get(item):
                raise Refused("owned")
            if level_of(_xp(conn))[0] < WEAR[item]["level"]:
                raise Refused("level")
        if stars(conn) < cost:
            raise Refused("stars")
        n = conn.execute("SELECT COUNT(*) FROM pet_ledger WHERE pet = cur_pet() AND kind = 'buy'").fetchone()[0]
        add(conn, f"buy:{item}:{n}", "buy", now, item=item, stars=-cost)
        give(conn, item)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    if item in WEAR:
        moment(conn, "new_wear", item=item)
    _changed(conn)
    return view(conn, now)


@for_pet
def wear(conn: sqlite3.Connection, item: str, now: datetime | None = None) -> dict[str, Any]:
    """Put it on, or take it off when it is on."""
    now = now or datetime.now(UTC)
    if item not in WEAR:
        raise LookupError(item)
    if not items(conn).get(item):
        raise Refused("none")
    on = dict(_stored(conn, "wear", {}))
    slot = WEAR[item]["slot"]
    if on.get(slot) == item:
        del on[slot]
    else:
        on[slot] = item
        moment(conn, "dressed", item=item)
    _store(conn, "wear", on)
    _changed(conn)
    return view(conn, now)


@for_pet
def wearing(conn: sqlite3.Connection) -> dict[str, str]:
    on = _stored(conn, "wear", {})
    return {k: v for k, v in on.items() if k in SLOTS and v in WEAR} if isinstance(on, dict) else {}


@for_pet
def saw_motions(conn: sqlite3.Connection, ids: list[str], now: datetime | None = None) -> list[str]:
    """The motions she has just shown; returns the ones seen for the first time."""
    now = now or datetime.now(UTC)
    fresh = []
    for m in dict.fromkeys(ids):
        if not m.replace("_", "").isalnum() or len(m) > 40:
            raise ValueError("not a motion")
        if conn.execute(
            "INSERT INTO pet_motion (pet, id, first_at, n) VALUES (cur_pet(), ?, ?, 1) ON CONFLICT "
            "(pet, id) DO NOTHING",
            (m, _iso(now)),
        ).rowcount:
            fresh.append(m)
        else:
            conn.execute("UPDATE pet_motion SET n = n + 1 WHERE pet = cur_pet() AND id = ?", (m,))
    if fresh:
        settle_quests(conn, now)
        _changed(conn)
    return fresh


# --------------------------------------------------------------------------- moments

# Events of the rest of LINJA that she reacts to; what she does is petLife.ts's business.
_EVENTS = {
    "assignment_discovered": "new_assignment", "run_started": "run_started", "weekly_pack_ready": "weekly_pack",
    "learning_finished": "learned", "library_changed": "new_material", "canvas_logged_in": "connected",
    "deadline_reminder": "deadline", "mistake_explained": "explained", "practice_finished": "practice_finished",
    "canvas_session_restored": "connected", "update_changed": "update", "term_changed": "new_term",
}  # fmt: skip


def moments(conn: sqlite3.Connection, after: int, now: datetime) -> dict[str, Any]:
    """What has happened since event ``after`` that is worth a reaction. ``after`` -1 (a window
    that has just opened): only where things stand."""
    newest = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM event").fetchone()[0])
    if after < 0 or after > newest:
        return {"last": newest, "moments": []}
    out: list[dict[str, Any]] = []
    for r in conn.execute(
        "SELECT * FROM event WHERE id > ? AND at >= ? ORDER BY id LIMIT 300", (after, _iso(now - timedelta(minutes=10)))
    ):
        try:
            data = json.loads(r["payload"] or "{}")
        except json.JSONDecodeError:
            continue
        if r["type"] == "pet_moment":
            out.append({"id": r["id"], **data})
        elif r["type"] == "run_finished":
            what = {"done": "run_done", "partial": "run_partial", "blocked": "run_blocked"}.get(
                str(data.get("status")), "run_failed"
            )
            out.append({"id": r["id"], "moment": what})
        elif r["type"] in _EVENTS:
            if r["type"] == "update_changed" and data.get("state") != "available":
                continue
            out.append({"id": r["id"], "moment": _EVENTS[r["type"]]})
    # A sync may change five libraries: one look is enough.
    seen: set[str] = set()
    kept = []
    for m in reversed(out):
        what = str(m.get("moment"))
        if what in seen and what not in ("level_up", "quest_done", "spirit_friend"):
            continue
        seen.add(what)
        kept.append(m)
    return {"last": newest, "moments": kept[::-1][-6:]}


# ------------------------------------------------------------------------------ view


@for_pet
def view(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    total = _xp(conn)
    level, inside, need = level_of(total)
    bond = int(conn.execute("SELECT COALESCE(SUM(bond), 0) FROM pet_ledger WHERE pet = cur_pet()").fetchone()[0])
    days = {
        _day(_parse(r[0]))
        for r in conn.execute("SELECT at FROM pet_ledger WHERE pet = cur_pet() AND "
                               "kind IN ('study', 'review')")
    }  # fmt: skip
    attrs = dict.fromkeys(ATTRS, 0)
    for r in conn.execute("SELECT attr, SUM(xp) FROM pet_ledger WHERE pet = cur_pet() AND attr != '' GROUP BY attr"):
        if r[0] in attrs:
            attrs[r[0]] = int(r[1])
    own = items(conn)
    memories = [
        {"kind": r["kind"], "at": r["at"], "item": r["item"]}
        for r in conn.execute(
            "SELECT * FROM pet_ledger WHERE pet = cur_pet() AND (kind IN ('level', 'friend', "
            "'master', 'evolve') OR key IN "
            "(SELECT MIN(key) FROM pet_ledger WHERE pet = cur_pet() AND kind IN ('study', 'review', "
            "'quest') GROUP BY kind)) "
            "ORDER BY at DESC, rowid DESC LIMIT 60"
        )
    ]
    return {
        "pet": petctx.name(),
        "form": form_of(level),
        "level": level,
        "xp": inside,
        "xp_need": need,
        "bond": bond,
        "stage": next(name for name, points, visits in STAGES if bond >= points and len(days) >= visits),
        "days": len(days),
        "run": _days_in_a_row(days, now),
        "stars": stars(conn),
        "attrs": attrs,
        "needs": {k: round(v) for k, v in needs(conn, now).items()},
        "emotion": emotion(conn, now),
        "quests": quests(conn, now),
        "snacks": [{"id": k, "n": own.get(k, 0), **v} for k, v in SNACKS.items()],
        "wear": [
            {"id": k, "slot": v["slot"], "level": v["level"], "cost": v["cost"], "owned": bool(own.get(k))}
            for k, v in WEAR.items()
        ],
        "wearing": wearing(conn),
        "learned": [m for n, m in LEARNED.items() if n <= level],
        "learns": {m: n for n, m in LEARNED.items()},
        "motions": [
            r[0] for r in conn.execute("SELECT id FROM pet_motion WHERE pet = cur_pet() ORDER BY first_at, id")
        ],
        "memories": memories,
        "follow": _follower(conn),
    }


@for_pet
def _follower(conn: sqlite3.Connection) -> dict[str, int] | None:
    species = _stored(conn, "follow", None)
    row = conn.execute("SELECT species, look FROM pet_spirit WHERE species = ?", (species,)).fetchone()
    return {"id": int(row["species"]), "look": int(row["look"])} if row is not None else None


def roster(conn: sqlite3.Connection, now: datetime | None = None) -> list[dict[str, Any]]:
    """The five, as far as each has come."""
    now = now or datetime.now(UTC)
    out = []
    open_ = unlocked(conn)
    for p in PETS:
        level, inside, need = level_of(_xp(conn, pet=p))
        out.append({"pet": p, "level": level, "form": form_of(level), "xp": inside, "xp_need": need,
                    "active": p == active(conn), "emotion": emotion(conn, now, pet=p)["id"],
                    "unlocked": p in open_})  # fmt: skip
    return out


def _days_in_a_row(days: set[str], now: datetime) -> int:
    at = now.astimezone()
    if at.strftime("%Y-%m-%d") not in days:
        at -= timedelta(days=1)  # today is not over
    n = 0
    while at.strftime("%Y-%m-%d") in days:
        n += 1
        at -= timedelta(days=1)
    return n
