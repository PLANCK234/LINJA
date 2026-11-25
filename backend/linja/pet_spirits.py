"""Spirits: one lives in every knowledge point (REQUIREMENTS 桌宠养成, ARCHITECTURE §13.1). The
student meets them while exploring a course's units, makes friends by answering questions on
their point, and masters them by winning again on other days. Losing costs nothing.

A challenge is an ordinary practice: every answer is recorded, judged and reviewed as usual
(learning/practice.py); this only keeps score."""

from __future__ import annotations

import json
import random
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from linja import pet_growth
from linja.learning import practice, translate, units

ASKED = ("true_false", "choice", "fill")  # judged by the program, at once
HEARTS = 3
MAX_QUESTIONS = 7
MASTER_WINS = 3


class NothingHere(LookupError):
    """No spirit to meet: the unit has no questions of the right kinds."""


def _health(importance: int) -> int:
    return 3 + int(importance >= 3)


# ----------------------------------------------------------------------------- the map


def regions(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Courses and their units, with how many spirits live there and how many are friends."""
    out = []
    for c in conn.execute(
        "SELECT * FROM course c WHERE (c.current = 1 OR c.pinned = 1) AND c.hidden = 0 "
        "ORDER BY c.sort_order IS NULL, c.sort_order, c.code"
    ).fetchall():
        cid = int(c["id"])
        points = _points(conn, cid)
        if not points:
            continue
        unit_of = units.point_units(conn, cid)
        titles = {
            int(u["id"]): u["title"]
            for u in conn.execute(
                "SELECT id, title FROM learning_unit WHERE course_id = ? ORDER BY position, id", (cid,)
            )
        }
        known = _known(conn, [int(p["id"]) for p in points])
        places: dict[int, dict[str, Any]] = {
            uid: {"id": uid, "title": title, "total": 0, "met": 0, "friends": 0, "mastered": 0}
            for uid, title in titles.items()
        }
        loose = {"id": 0, "title": "", "total": 0, "met": 0, "friends": 0, "mastered": 0}
        for p in points:
            place = places.get(unit_of.get(int(p["id"])) or -1, loose)
            place["total"] += 1
            k = known.get(int(p["id"]))
            if k is not None:
                place["met"] += 1
                place["friends"] += k["befriended_at"] is not None
                place["mastered"] += k["mastered_at"] is not None
        found = [p for p in [*places.values(), loose] if p["total"]]
        out.append({"id": cid, "code": c["code"], "name": c["name"], "units": found})
    return out


def _points(conn: sqlite3.Connection, course_id: int) -> list[sqlite3.Row]:
    """The knowledge points that have something to ask."""
    marks = ",".join("?" for _ in ASKED)
    return conn.execute(
        "SELECT kp.* FROM knowledge_point kp WHERE kp.course_id = ? AND EXISTS (SELECT 1 FROM question q "
        f"WHERE q.knowledge_point_id = kp.id AND q.retired = 0 AND q.kind IN ({marks})) ORDER BY kp.id",
        (course_id, *ASKED),
    ).fetchall()


def _known(conn: sqlite3.Connection, ids: list[int]) -> dict[int, sqlite3.Row]:
    out: dict[int, sqlite3.Row] = {}
    for start in range(0, len(ids), 400):
        group = ids[start : start + 400]
        marks = ",".join("?" for _ in group)
        for r in conn.execute(f"SELECT * FROM pet_spirit WHERE point_id IN ({marks})", group):
            out[int(r["point_id"])] = r
    return out


def collection(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """The spirits of the current courses. One not met yet has no name."""
    out = []
    for c in regions(conn):
        points = _points(conn, c["id"])
        known = _known(conn, [int(p["id"]) for p in points])
        trs = translate.point_translations(conn, points)
        spirits = []
        for p in points:
            k = known.get(int(p["id"]))
            spirits.append(
                {
                    "id": int(p["id"]),
                    "rank": int(p["importance"]),
                    "state": "unknown"
                    if k is None
                    else "mastered"
                    if k["mastered_at"]
                    else "friend"
                    if k["befriended_at"]
                    else "met",
                    "wins": 0 if k is None else int(k["wins"]),
                    **({} if k is None else {"title": p["title"], "tr": trs.get(int(p["id"]))}),
                }
            )
        out.append({"id": c["id"], "code": c["code"], "name": c["name"], "spirits": spirits})
    return out


def follow(conn: sqlite3.Connection, point_id: int | None) -> None:
    """A friend that stays with the pet; None sends it home."""
    if point_id is not None:
        row = conn.execute("SELECT befriended_at FROM pet_spirit WHERE point_id = ?", (point_id,)).fetchone()
        if row is None or row[0] is None:
            raise pet_growth.Refused("notFriend")
    pet_growth._store(conn, "follow", point_id)
    pet_growth._changed(conn)


# -------------------------------------------------------------------------- challenges


def encounter(
    conn: sqlite3.Connection,
    course_id: int,
    unit_id: int | None,
    now: datetime | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Meet someone: where reviews are due or things went wrong first, then strangers, then friends
    not seen for a day."""
    now = now or datetime.now(UTC)
    rng = rng or random.Random()
    points = _points(conn, course_id)
    if unit_id is not None:
        unit_of = units.point_units(conn, course_id)
        points = [p for p in points if (unit_of.get(int(p["id"])) or 0) == unit_id]
    if not points:
        raise NothingHere(course_id)
    known = _known(conn, [int(p["id"]) for p in points])
    due = {
        int(r[0])
        for r in conn.execute(
            "SELECT DISTINCT q.knowledge_point_id FROM review_item ri JOIN question q ON q.id = ri.question_id "
            "WHERE ri.graduated = 0 AND q.retired = 0 AND q.course_id = ?",
            (course_id,),
        )
    }

    def weight(p: sqlite3.Row) -> float:
        k = known.get(int(p["id"]))
        w = 1.0 + int(p["importance"])
        if int(p["id"]) in due:
            w += 8
        if k is None or k["befriended_at"] is None:
            w += 4
        elif k["mastered_at"] is not None:
            w *= 0.15
        if k is not None and k["last_at"] >= pet_growth._iso(now - timedelta(hours=8)):
            w *= 0.1
        return w

    point = rng.choices(points, weights=[weight(p) for p in points], k=1)[0]
    ids = _questions(conn, point, course_id, now, rng)
    pid = practice.create(conn, "chapter", course_id, ids, point["title"], 0, now)
    foe = min(_health(int(point["importance"])), len(ids))
    at = pet_growth._iso(now)
    for old in conn.execute("SELECT id FROM pet_battle WHERE status = 'open'").fetchall():
        leave(conn, int(old["id"]), now)
    cur = conn.execute(
        "INSERT INTO pet_battle (course_id, point_id, practice_id, questions_json, step, hearts, foe, foe_full, "
        "combo, status, created_at) VALUES (?, ?, ?, ?, 0, ?, ?, ?, 0, 'open', ?)",
        (course_id, point["id"], pid, json.dumps(ids), HEARTS, foe, foe, at),
    )
    conn.execute(
        "INSERT INTO pet_spirit (point_id, met_at, last_at, wins) VALUES (?, ?, ?, 0) "
        "ON CONFLICT (point_id) DO UPDATE SET last_at = excluded.last_at",
        (point["id"], at, at),
    )
    pet_growth.moment(conn, "encounter")
    return battle(conn, int(cur.lastrowid or 0))


def _questions(
    conn: sqlite3.Connection, point: sqlite3.Row, course_id: int, now: datetime, rng: random.Random
) -> list[int]:
    """Questions on the point: due mistakes, then new ones, then the rest; a few from its
    neighbours when there are too few."""
    marks = ",".join("?" for _ in ASKED)

    def ask(where: str, *args: Any) -> list[int]:
        rows = conn.execute(
            "SELECT q.id, (ri.question_id IS NOT NULL AND ri.graduated = 0) AS open, "
            "EXISTS (SELECT 1 FROM attempt a WHERE a.question_id = q.id) AS seen "
            f"FROM question q LEFT JOIN review_item ri ON ri.question_id = q.id "
            f"WHERE q.retired = 0 AND q.kind IN ({marks}) AND {where}",
            (*ASKED, *args),
        ).fetchall()
        rng.shuffle(rows)
        return [int(r["id"]) for r in sorted(rows, key=lambda r: (not r["open"], bool(r["seen"])))]

    ids = ask("q.knowledge_point_id = ?", point["id"])[:MAX_QUESTIONS]
    want = _health(int(point["importance"])) + 2
    if len(ids) < want:
        more = ask(
            "q.knowledge_point_id IN (SELECT id FROM knowledge_point WHERE course_id = ? AND chapter = ? AND id != ?)",
            course_id, point["chapter"], point["id"],
        )  # fmt: skip
        ids += more[: want - len(ids)]
    return ids


def battle(conn: sqlite3.Connection, battle_id: int) -> dict[str, Any]:
    b = conn.execute("SELECT * FROM pet_battle WHERE id = ?", (battle_id,)).fetchone()
    if b is None:
        raise LookupError(f"battle {battle_id}")
    p = conn.execute("SELECT * FROM knowledge_point WHERE id = ?", (b["point_id"],)).fetchone()
    k = conn.execute("SELECT * FROM pet_spirit WHERE point_id = ?", (b["point_id"],)).fetchone()
    ids = json.loads(b["questions_json"])
    question = None
    if b["status"] == "open" and b["step"] < len(ids):
        row = conn.execute("SELECT * FROM question WHERE id = ?", (ids[b["step"]],)).fetchone()
        if row is not None:
            question = translate.add_question_tr(conn, [practice.question_view(row)])[0]
    return {
        "id": b["id"],
        "course_id": b["course_id"],
        "status": b["status"],
        "spirit": {
            "id": int(b["point_id"]),
            "title": p["title"] if p else "",
            "tr": translate.point_translations(conn, [p]).get(int(p["id"])) if p else None,
            "rank": int(p["importance"]) if p else 1,
            "friend": bool(k and k["befriended_at"]),
            "mastered": bool(k and k["mastered_at"]),
            "wins": int(k["wins"]) if k else 0,
        },
        "hearts": b["hearts"],
        "hearts_full": HEARTS,
        "foe": b["foe"],
        "foe_full": b["foe_full"],
        "combo": b["combo"],
        "left": max(0, len(ids) - b["step"]),
        "question": question,
    }


def answer(
    conn: sqlite3.Connection, battle_id: int, given: str, now: datetime | None = None, seconds: int | None = None
) -> dict[str, Any]:
    """One answer: hers is a hit, two on a run of three; a wrong one costs a heart."""
    now = now or datetime.now(UTC)
    b = conn.execute("SELECT * FROM pet_battle WHERE id = ?", (battle_id,)).fetchone()
    if b is None:
        raise LookupError(f"battle {battle_id}")
    ids = json.loads(b["questions_json"])
    if b["status"] != "open" or b["step"] >= len(ids):
        raise pet_growth.Refused("over")
    qid = int(ids[b["step"]])
    # Taken before the answer is recorded: a second click must not answer the next question.
    if not conn.execute(
        "UPDATE pet_battle SET step = step + 1 WHERE id = ? AND step = ? AND status = 'open'", (battle_id, b["step"])
    ).rowcount:
        raise pet_growth.Refused("over")
    practice.record(conn, b["practice_id"], qid, given, seconds, now)
    q = conn.execute("SELECT * FROM question WHERE id = ?", (qid,)).fetchone()
    right = bool(
        conn.execute(
            "SELECT correct FROM attempt WHERE practice_id = ? AND question_id = ?", (b["practice_id"], qid)
        ).fetchone()[0]
    )
    combo = b["combo"] + 1 if right else 0
    hit = (2 if combo >= 3 else 1) if right else 0
    foe = max(0, b["foe"] - hit)
    hearts = b["hearts"] - (0 if right else 1)
    step = b["step"] + 1
    status = "open"
    if foe == 0:
        status = "won"
    elif hearts <= 0:
        status = "lost"
    elif step >= len(ids):
        # Out of questions: more than half of it was hers.
        status = "won" if b["foe_full"] - foe > b["foe_full"] / 2 else "lost"
    conn.execute(
        "UPDATE pet_battle SET hearts = ?, foe = ?, combo = ?, status = ?, finished_at = ? WHERE id = ?",
        (hearts, foe, combo, status, pet_growth._iso(now) if status != "open" else None, battle_id),
    )
    won: dict[str, Any] = {}
    if status != "open":
        practice.finish(conn, b["practice_id"], now)
    if status == "won":
        won = _win(conn, int(b["point_id"]), now)
    elif status == "lost":
        pet_growth.moment(conn, "battle_lost")
        pet_growth.add(conn, f"battle:{battle_id}", "game", now, item="lost", xp=3)
    pet_growth.settle_quests(conn, now)
    pet_growth._changed(conn)
    view = translate.add_question_tr(conn, [practice.question_view(q, reveal=True)])[0]
    return {
        **battle(conn, battle_id),
        "last": {"correct": right, "hit": hit, "given": given, "question": view},
        "won": won,
    }


def _win(conn: sqlite3.Connection, point_id: int, now: datetime) -> dict[str, Any]:
    at = pet_growth._iso(now)
    k = conn.execute("SELECT * FROM pet_spirit WHERE point_id = ?", (point_id,)).fetchone()
    day = pet_growth._day(now)
    # Another win counts towards mastery on another day: that is when one knows what stayed.
    counted = pet_growth.add(conn, f"win:{point_id}:{day}", "game", now, item=str(point_id), xp=12, bond=1)
    new_friend = mastered = False
    if counted:
        conn.execute("UPDATE pet_spirit SET wins = wins + 1 WHERE point_id = ?", (point_id,))
    if k["befriended_at"] is None:
        conn.execute("UPDATE pet_spirit SET befriended_at = ? WHERE point_id = ?", (at, point_id))
        new_friend = pet_growth.add(
            conn, f"friend:{point_id}", "friend", now, item=str(point_id), xp=30, bond=3, stars=1
        )
        pet_growth.moment(conn, "spirit_friend", spirit=point_id)
    elif k["mastered_at"] is None and int(k["wins"]) + int(counted) >= MASTER_WINS:
        conn.execute("UPDATE pet_spirit SET mastered_at = ? WHERE point_id = ?", (at, point_id))
        mastered = pet_growth.add(conn, f"master:{point_id}", "master", now, item=str(point_id), xp=60, bond=3, stars=2)
        pet_growth.moment(conn, "spirit_master", spirit=point_id)
    else:
        pet_growth.moment(conn, "battle_won")
    pet_growth._change_needs(conn, now, joy=4, energy=-2)
    pet_growth.settle_levels(conn, now)
    return {"friend": new_friend, "mastered": mastered, "counted": counted}


def leave(conn: sqlite3.Connection, battle_id: int, now: datetime | None = None) -> None:
    """Walking away costs nothing either; what was answered stays answered."""
    now = now or datetime.now(UTC)
    b = conn.execute("SELECT * FROM pet_battle WHERE id = ?", (battle_id,)).fetchone()
    if b is None:
        raise LookupError(f"battle {battle_id}")
    if b["status"] != "open":
        return
    conn.execute(
        "UPDATE pet_battle SET status = 'left', finished_at = ? WHERE id = ?", (pet_growth._iso(now), battle_id)
    )
    practice.finish(conn, b["practice_id"], now)
