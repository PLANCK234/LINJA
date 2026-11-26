"""Spirits (REQUIREMENTS 知灵, ARCHITECTURE §13.1): 64 kinds, the same collection for every student.
Which of them turn up where is drawn per computer and changes every week, so any choice of courses
leads to all of them. The student makes friends by answering a unit's questions, and best friends
by winning again on other days; losing costs nothing.

A challenge in a course is an ordinary practice: every answer is recorded, judged and reviewed as
usual (learning/practice.py); this only keeps score. The meadow, for when there is nothing to
study yet, is a game of rock, paper, scissors, once a day."""

from __future__ import annotations

import json
import random
import sqlite3
from datetime import UTC, datetime
from typing import Any

from linja import pet_growth
from linja.learning import practice, translate, units

SPECIES = 64
ASKED = ("true_false", "choice", "fill")  # judged by the program, at once
HEARTS = 3
MAX_QUESTIONS = 7
BEST_FRIEND_WINS = 3
AROUND = 6  # how many kinds live in a place
THROWS = ("rock", "scissors", "paper")
BEATS = {"rock": "scissors", "scissors": "paper", "paper": "rock"}


class NothingHere(LookupError):
    """No spirit to meet: the unit has no questions of the right kinds."""


def rarity(species: int) -> int:
    """1 common, 2 uncommon, 3 rare."""
    body, top = divmod(species - 1, 8)
    roll = (body * 3 + top * 5) % 8
    return 3 if roll == 7 else 2 if roll >= 5 else 1


def _seed(conn: sqlite3.Connection) -> int:
    """This computer's own draw."""
    seed = pet_growth._stored(conn, "seed", None)
    if not isinstance(seed, int):
        seed = random.SystemRandom().randrange(2**31)
        pet_growth._store(conn, "seed", seed)
    return seed


def habitat(conn: sqlite3.Connection, course_id: int | None, unit_id: int | None, now: datetime) -> list[int]:
    """The kinds around a place this week, the commoner ones first."""
    week = now.astimezone().strftime("%G-%V")
    rng = random.Random(f"{_seed(conn)}:{course_id}:{unit_id}:{week}")
    left = list(range(1, SPECIES + 1))
    out: list[int] = []
    while len(out) < AROUND:
        pick = rng.choices(left, weights=[{1: 6, 2: 3, 3: 1}[rarity(s)] for s in left], k=1)[0]
        left.remove(pick)
        out.append(pick)
    return sorted(out, key=lambda s: (rarity(s), s))


# ----------------------------------------------------------------------------- the map


@pet_growth.for_pet
def overview(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    """Where to look, and what has been found."""
    now = now or datetime.now(UTC)
    known = {int(r["species"]): r for r in conn.execute("SELECT * FROM pet_spirit")}
    places = []
    for c in conn.execute(
        "SELECT * FROM course c WHERE (c.current = 1 OR c.pinned = 1) AND c.hidden = 0 "
        "ORDER BY c.sort_order IS NULL, c.sort_order, c.code"
    ).fetchall():
        cid = int(c["id"])
        points = _points(conn, cid)
        if not points:
            continue
        unit_of = units.point_units(conn, cid)
        counts: dict[int, int] = {}
        for p in points:
            uid = unit_of.get(int(p["id"])) or 0
            counts[uid] = counts.get(uid, 0) + 1
        listed = [
            (int(u["id"]), u["title"])
            for u in conn.execute(
                "SELECT id, title FROM learning_unit WHERE course_id = ? ORDER BY position, id", (cid,)
            )
        ]
        here = [(uid, title) for uid, title in [*listed, (0, "")] if counts.get(uid)]
        places.append(
            {
                "id": cid,
                "code": c["code"],
                "name": c["name"],
                "units": [
                    {"id": uid, "title": title, "points": counts[uid], "around": habitat(conn, cid, uid, now)}
                    for uid, title in here
                ],
            }
        )
    return {
        "meadow": {"open": not _meadow_used(conn, now), "around": habitat(conn, None, None, now)},
        "courses": places,
        "spirits": [_view(s, known.get(s)) for s in range(1, SPECIES + 1)],
    }


def _view(species: int, row: sqlite3.Row | None) -> dict[str, Any]:
    state = "unknown" if row is None else "met"
    if row is not None and row["befriended_at"]:
        state = "mastered" if row["mastered_at"] else "friend"
    return {
        "id": species,
        "look": int(row["look"]) if row is not None else species,
        "rarity": rarity(species),
        "state": state,
        "wins": int(row["wins"]) if row is not None else 0,
    }


def view_of(conn: sqlite3.Connection, species: int) -> dict[str, Any]:
    return _view(species, conn.execute("SELECT * FROM pet_spirit WHERE species = ?", (species,)).fetchone())


def _points(conn: sqlite3.Connection, course_id: int) -> list[sqlite3.Row]:
    """The knowledge points that have something to ask."""
    marks = ",".join("?" for _ in ASKED)
    return conn.execute(
        "SELECT kp.* FROM knowledge_point kp WHERE kp.course_id = ? AND EXISTS (SELECT 1 FROM question q "
        f"WHERE q.knowledge_point_id = kp.id AND q.retired = 0 AND q.kind IN ({marks})) ORDER BY kp.id",
        (course_id, *ASKED),
    ).fetchall()


@pet_growth.for_pet
def follow(conn: sqlite3.Connection, species: int | None) -> None:
    """A friend that stays with the pet; None sends it home."""
    if species is not None:
        row = conn.execute("SELECT befriended_at FROM pet_spirit WHERE species = ?", (species,)).fetchone()
        if row is None or row[0] is None:
            raise pet_growth.Refused("notFriend")
    pet_growth._store(conn, "follow", species)
    pet_growth._changed(conn)


# -------------------------------------------------------------------------- challenges


@pet_growth.for_pet
def start(
    conn: sqlite3.Connection,
    course_id: int | None,
    unit_id: int | None = None,
    now: datetime | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    rng = rng or random.Random()
    if course_id is None:
        if _meadow_used(conn, now):
            raise pet_growth.Refused("meadow")
        return _open(conn, _who(conn, habitat(conn, None, None, now), now, rng), None, None, [], 2, now, rng)
    points = _points(conn, course_id)
    if unit_id is not None:
        unit_of = units.point_units(conn, course_id)
        points = [p for p in points if (unit_of.get(int(p["id"])) or 0) == unit_id]
    if not points:
        raise NothingHere(course_id)
    ids = _questions(conn, points, rng)
    species = _who(conn, habitat(conn, course_id, unit_id or 0, now), now, rng)
    title = conn.execute("SELECT code FROM course WHERE id = ?", (course_id,)).fetchone()[0]
    pid = practice.create(conn, "chapter", course_id, ids, title, 0, now)
    return _open(conn, species, course_id, pid, ids, min(2 + rarity(species), len(ids)), now, rng)


def _who(conn: sqlite3.Connection, around: list[int], now: datetime, rng: random.Random) -> int:
    """Someone who lives here: strangers first, best friends rarely, nobody twice in a row."""
    known = {int(r["species"]): r for r in conn.execute("SELECT * FROM pet_spirit")}
    newest = conn.execute("SELECT species FROM pet_battle WHERE pet = cur_pet() ORDER BY id DESC LIMIT 1").fetchone()

    def weight(s: int) -> float:
        k = known.get(s)
        w = {1: 6.0, 2: 3.0, 3: 1.5}[rarity(s)]
        if k is None or k["befriended_at"] is None:
            w *= 3
        elif k["mastered_at"] is not None:
            w *= 0.4
        return w * (0.05 if newest is not None and newest[0] == s else 1)

    return rng.choices(around, weights=[weight(s) for s in around], k=1)[0]


def _open(
    conn: sqlite3.Connection,
    species: int,
    course_id: int | None,
    practice_id: int | None,
    ids: list[int],
    foe: int,
    now: datetime,
    rng: random.Random,
) -> dict[str, Any]:
    for old in conn.execute("SELECT id FROM pet_battle WHERE pet = cur_pet() AND status = 'open'").fetchall():
        leave(conn, int(old["id"]), now)
    at = pet_growth._iso(now)
    cur = conn.execute(
        "INSERT INTO pet_battle (pet, species, course_id, practice_id, questions_json, step, hearts, "
        "foe, foe_full, combo, "
        "status, created_at) VALUES (cur_pet(), ?, ?, ?, ?, 0, ?, ?, ?, 0, 'open', ?)",
        (species, course_id, practice_id, json.dumps(ids), HEARTS, foe, foe, at),
    )
    conn.execute(
        "INSERT INTO pet_spirit (species, look, met_at, last_at, wins) VALUES (?, ?, ?, ?, 0) "
        "ON CONFLICT (species) DO UPDATE SET last_at = excluded.last_at",
        (species, rng.randrange(1, 2**31), at, at),
    )
    pet_growth.moment(conn, "encounter")
    return battle(conn, int(cur.lastrowid or 0))


def _questions(conn: sqlite3.Connection, points: list[sqlite3.Row], rng: random.Random) -> list[int]:
    """Questions of the place: open mistakes, then new ones, then the rest; spread over its points."""
    kinds = ",".join("?" for _ in ASKED)
    ids = [int(p["id"]) for p in points]
    rows: list[sqlite3.Row] = []
    for at in range(0, len(ids), 400):
        group = ids[at : at + 400]
        marks = ",".join("?" for _ in group)
        rows += conn.execute(
            "SELECT q.id, q.knowledge_point_id AS point, (ri.question_id IS NOT NULL AND ri.graduated = 0) AS open, "
            "EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id) AS seen "
            "FROM question q LEFT JOIN review_item ri ON ri.question_id = q.id "
            f"WHERE q.retired = 0 AND q.kind IN ({kinds}) AND q.knowledge_point_id IN ({marks})",
            (*ASKED, *group),
        ).fetchall()
    rng.shuffle(rows)
    asked: dict[int, int] = {}
    ranked = []
    for r in sorted(rows, key=lambda r: (not r["open"], bool(r["seen"]))):
        nth = asked.get(r["point"], 0)
        asked[r["point"]] = nth + 1
        ranked.append(((not r["open"], bool(r["seen"]), nth), int(r["id"])))
    return [i for _, i in sorted(ranked, key=lambda x: x[0])][:MAX_QUESTIONS]


def _meadow_used(conn: sqlite3.Connection, now: datetime) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM pet_battle WHERE pet = cur_pet() AND course_id IS NULL AND status IN "
            "('won', 'lost') AND finished_at >= ?",
            (pet_growth._day_start(now),),
        ).fetchone()
        is not None
    )


def _battle(conn: sqlite3.Connection, battle_id: int) -> sqlite3.Row:
    b = conn.execute("SELECT * FROM pet_battle WHERE id = ?", (battle_id,)).fetchone()
    if b is None:
        raise LookupError(f"battle {battle_id}")
    return b  # type: ignore[no-any-return]


@pet_growth.for_pet
def battle(conn: sqlite3.Connection, battle_id: int) -> dict[str, Any]:
    b = _battle(conn, battle_id)
    ids = json.loads(b["questions_json"])
    question = None
    if b["status"] == "open" and b["step"] < len(ids):
        row = conn.execute("SELECT * FROM question WHERE id = ?", (ids[b["step"]],)).fetchone()
        if row is not None:
            question = translate.add_question_tr(conn, [practice.question_view(row)])[0]
    return {
        "id": b["id"],
        "course_id": b["course_id"],
        "game": "meadow" if b["course_id"] is None else "study",
        "status": b["status"],
        "spirit": view_of(conn, int(b["species"])),
        "hearts": b["hearts"],
        "hearts_full": HEARTS,
        "foe": b["foe"],
        "foe_full": b["foe_full"],
        "combo": b["combo"],
        "left": max(0, len(ids) - b["step"]),
        "question": question,
    }


@pet_growth.for_pet
def answer(
    conn: sqlite3.Connection,
    battle_id: int,
    given: str,
    now: datetime | None = None,
    seconds: int | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """One answer: a right one is a hit, two on a run of three; a wrong one costs a heart."""
    now = now or datetime.now(UTC)
    b = _battle(conn, battle_id)
    ids = json.loads(b["questions_json"])
    meadow = b["course_id"] is None
    if b["status"] != "open" or (not meadow and b["step"] >= len(ids)):
        raise pet_growth.Refused("over")
    if meadow and given not in THROWS:
        raise pet_growth.Refused("throw")
    # Taken before the answer is recorded: a second click must not answer the next question.
    if not conn.execute(
        "UPDATE pet_battle SET step = step + 1 WHERE id = ? AND step = ? AND status = 'open'", (battle_id, b["step"])
    ).rowcount:
        raise pet_growth.Refused("over")
    last: dict[str, Any] = {"given": given}
    right: bool | None
    if meadow:
        theirs = (rng or random.Random()).choice(THROWS)
        right = None if theirs == given else BEATS[given] == theirs
        last |= {"theirs": theirs, "question": None}
    else:
        qid = int(ids[b["step"]])
        practice.record(conn, b["practice_id"], qid, given, seconds, now)
        right = bool(
            conn.execute(
                "SELECT correct FROM attempt WHERE practice_id = ? AND question_id = ?", (b["practice_id"], qid)
            ).fetchone()[0]
        )
        q = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
        last["question"] = translate.add_question_tr(conn, [practice.question_view(q, reveal=True)])[0]
    combo = b["combo"] + 1 if right else b["combo"] if right is None else 0
    hit = (2 if combo >= 3 else 1) if right else 0
    foe = max(0, b["foe"] - hit)
    hearts = b["hearts"] - (right is False)
    status = "open"
    if foe == 0:
        status = "won"
    elif hearts <= 0:
        status = "lost"
    elif not meadow and b["step"] + 1 >= len(ids):
        # Out of questions: more than half of it was hers.
        status = "won" if b["foe_full"] - foe > b["foe_full"] / 2 else "lost"
    conn.execute(
        "UPDATE pet_battle SET hearts = ?, foe = ?, combo = ?, status = ?, finished_at = ? WHERE id = ?",
        (hearts, foe, combo, status, pet_growth._iso(now) if status != "open" else None, battle_id),
    )
    won: dict[str, Any] = {}
    if status != "open" and b["practice_id"] is not None:
        practice.finish(conn, b["practice_id"], now)
    if status == "won":
        won = _win(conn, int(b["species"]), 0 if meadow else 1, now)
    elif status == "lost":
        pet_growth.moment(conn, "battle_lost")
        pet_growth.add(conn, f"battle:{battle_id}", "game", now, item="lost", xp=0 if meadow else 3)
    pet_growth.settle_quests(conn, now)
    pet_growth._changed(conn)
    return {**battle(conn, battle_id), "last": {**last, "correct": right, "hit": hit}, "won": won}


def _win(conn: sqlite3.Connection, species: int, study: int, now: datetime) -> dict[str, Any]:
    """``study`` 0: a win in the meadow makes friends but is no study."""
    at = pet_growth._iso(now)
    k = conn.execute("SELECT * FROM pet_spirit WHERE species = ?", (species,)).fetchone()
    # Another win counts on another day: a friendship takes time.
    key = f"win:{species}:{pet_growth._day(now)}"
    counted = pet_growth.add(conn, key, "game", now, item=str(species), xp=12 * study, bond=1)
    new_friend = mastered = False
    if counted:
        conn.execute("UPDATE pet_spirit SET wins = wins + 1 WHERE species = ?", (species,))
    if k["befriended_at"] is None:
        conn.execute("UPDATE pet_spirit SET befriended_at = ? WHERE species = ?", (at, species))
        new_friend = pet_growth.add(
            conn, f"friend:{species}", "friend", now, item=str(species), xp=30 * study, bond=3, stars=1
        )
        pet_growth.moment(conn, "spirit_friend", spirit=species)
    elif k["mastered_at"] is None and int(k["wins"]) + int(counted) >= BEST_FRIEND_WINS:
        conn.execute("UPDATE pet_spirit SET mastered_at = ? WHERE species = ?", (at, species))
        mastered = pet_growth.add(
            conn, f"master:{species}", "master", now, item=str(species), xp=60 * study, bond=3, stars=2
        )
        pet_growth.moment(conn, "spirit_master", spirit=species)
    else:
        pet_growth.moment(conn, "battle_won")
    pet_growth._change_needs(conn, now, joy=4, energy=-2)
    pet_growth.settle_levels(conn, now)
    return {"friend": new_friend, "mastered": mastered, "counted": counted}


@pet_growth.for_pet
def leave(conn: sqlite3.Connection, battle_id: int, now: datetime | None = None) -> None:
    """Walking away costs nothing either; what was answered stays answered."""
    now = now or datetime.now(UTC)
    b = _battle(conn, battle_id)
    if b["status"] != "open":
        return
    conn.execute(
        "UPDATE pet_battle SET status = 'left', finished_at = ? WHERE id = ?", (pet_growth._iso(now), battle_id)
    )
    if b["practice_id"] is not None:
        practice.finish(conn, b["practice_id"], now)
