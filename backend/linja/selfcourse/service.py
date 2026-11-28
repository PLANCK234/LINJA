"""Courses of one's own, for the API (REQUIREMENTS §4.15): the work that calls models runs in the
background, the page reads its state back. Every model call goes through the student's usage limits
(ARCHITECTURE §8.1) with the role that does it."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

from linja import command, params, services
from linja.backends.openai_compat import SearchUnavailable
from linja.core.db import record_event, utcnow
from linja.i18n import default_language, language_name, t
from linja.learning import skips
from linja.selfcourse import SelfCourseError, collect, create, folders, is_self, lessons, overview, plan, scan, view

log = logging.getLogger(__name__)


def _course(conn: sqlite3.Connection, course_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    if row is None:
        raise services.NotFound(f"course {course_id}")
    return row


def _own(conn: sqlite3.Connection, course_id: int) -> sqlite3.Row:
    row = _course(conn, course_id)
    if not is_self(row):
        raise services.Conflict(f"course {course_id} is not a course of one's own")
    return row


def _language() -> str:
    return language_name(default_language())


def new_course(ctx: services.Context, conn: sqlite3.Connection, name: str, goal: str = "") -> dict[str, Any]:
    cfg = ctx.load_config()
    try:
        course_id = create(conn, cfg.workspace_path, name, goal)
    except SelfCourseError as err:
        raise services.Conflict(str(err)) from err
    refresh(ctx, course_id)  # a folder made beforehand may already hold material
    return details(conn, course_id)


def details(conn: sqlite3.Connection, course_id: int) -> dict[str, Any]:
    _own(conn, course_id)
    out = overview(conn, course_id)
    out["plan"] = plan.state(conn, course_id)
    n, done = conn.execute(
        "SELECT COUNT(*), SUM(done_at IS NOT NULL) FROM learning_unit WHERE course_id = ?", (course_id,)
    ).fetchone()
    out["lessons"] = {"count": n, "done": done or 0, "how": lessons.last_plan(conn, course_id)}
    from linja.selfcourse import scope

    out["index"] = scope.index(conn, course_id)  # 资料目录, with what is in the scope
    out["study"] = scope.settings(conn, course_id)
    # What is being done for this course right now: looking at the folder, planning, collecting.
    out["busy"] = sorted(
        w for w in ("refresh", "plan", "collect", "scan", "scope") if f"{w}:{course_id}" in services._BUSY
    )
    from linja.selfcourse import scanread

    reading = {r["id"]: r for r in scanread.progress(conn, course_id)}
    for f in out["files"]:
        f["reading"] = reading.get(f["id"])
    return out


# ------------------------------------------------------------------ the folder and the lessons


def refresh(ctx: services.Context, course_id: int, replan: bool = False) -> None:
    """Look in the folders; when something changed (or ``replan``), Main orders the material, the
    Coach cuts it into lessons, the view is laid out again and the new material is learned."""
    services._once(ctx, f"refresh:{course_id}", lambda c: _refresh(ctx, c, course_id, replan))


def _refresh(ctx: services.Context, conn: sqlite3.Connection, course_id: int, replan: bool) -> None:
    from linja import usage
    from linja.learning import batches

    cfg = ctx.load_config()
    report = scan(conn, course_id)
    read_scans(ctx, conn, course_id)  # also picks up reading that a limit stopped earlier
    if not (report.touched or report.removed or replan):
        return
    services.prepare_course(ctx, conn, course_id)  # orders the material and cuts lessons if it changed
    if replan:
        coach = None
        if usage.blocked(conn, cfg, "ask", "coach") is None:  # the student asked: not background work
            try:
                coach = ctx.backend(cfg, "coach")
            except Exception as err:  # noqa: BLE001 - no model: the rules cut the lessons, said in the event
                log.info("no Coach for the lessons: %s", err)
        lessons.plan(conn, course_id, coach, _language(), asked=True)  # the student asked
    count = conn.execute("SELECT COUNT(*) FROM learning_unit WHERE course_id = ?", (course_id,)).fetchone()[0]
    view.rebuild(conn, course_id)
    if report.touched and plan.wanted(conn, course_id):
        try:
            plan.match_new(conn, course_id, report.touched, ctx.backend(cfg, "main"))
        except Exception as err:  # noqa: BLE001 - the to-do stays open; the student can tick it
            log.info("could not match new files: %s", err)
    if cfg.learning.auto and count:
        ids = [
            int(r[0])
            for r in conn.execute(
                "SELECT id FROM course_file WHERE course_id = ? AND path IS NOT NULL AND category = 'slides'",
                (course_id,),
            )
        ]
        batches.request(conn, course_id, "materials_changed", ids)


def read_scans(ctx: services.Context, conn: sqlite3.Connection, course_id: int) -> bool:
    """Scanned pages and photos are read by Main in the background (selfcourse/scanread.py); the
    lessons are cut again as their text arrives. True when reading started or is going on."""
    from linja.selfcourse import scanread

    if f"scan:{course_id}" in services._BUSY:
        return True
    if not scanread.candidates(conn, course_id):
        return False
    services._once(ctx, f"scan:{course_id}", lambda c: scanread.read_course(ctx, c, course_id))
    return True


def reread(ctx: services.Context, conn: sqlite3.Connection, course_id: int, file_id: int) -> dict[str, Any]:
    """ "Read again" on one file: after a failure, or when the student finds the text wrong."""
    from linja.selfcourse import scanread

    _own(conn, course_id)
    row = conn.execute(
        "SELECT * FROM course_file WHERE id = ? AND course_id = ? AND path IS NOT NULL", (file_id, course_id)
    ).fetchone()
    if row is None:
        raise services.NotFound(f"file {file_id}")
    course = _course(conn, course_id)
    cdir = Path(course["dir"])
    from linja.selfcourse import lessons as _lessons

    if Path(str(row["path"])).suffix.lower() == ".pdf":
        pages, problem = _lessons.read_pages_checked(Path(str(row["path"])))
        scanread.note(cdir, file_id, str(row["content_hash"]), problem)
        if problem:
            return details(conn, course_id)
        if not scanread.state(cdir, file_id):
            # Not taken as a scan before: read every page without text now.
            _lessons.store_pages(cdir, file_id, pages)
            scanread.force(cdir, file_id, str(row["content_hash"]), len(pages))
    scanread.reset(cdir, file_id)
    read_scans(ctx, conn, course_id)
    return details(conn, course_id)


def replan(ctx: services.Context, conn: sqlite3.Connection, course_id: int) -> None:
    _own(conn, course_id)
    refresh(ctx, course_id, replan=True)


def lesson_brief(ctx: services.Context, conn: sqlite3.Connection, unit_id: int) -> dict[str, Any]:
    """The lesson's brief; written in the background the first time it is asked for."""
    unit = conn.execute("SELECT * FROM learning_unit WHERE id = ?", (unit_id,)).fetchone()
    if unit is None:
        raise services.NotFound(f"lesson {unit_id}")
    course_id = int(unit["course_id"])
    if unit["weight"] == "minor" and unit["chosen_at"] is None:
        # The student opened an optional lesson: it is in their path now, read and prepared like
        # the others (REQUIREMENTS §4.15 分轻重).
        conn.execute("UPDATE learning_unit SET chosen_at = ? WHERE id = ?", (utcnow(), unit_id))
        record_event(conn, "lesson_chosen", "course", course_id, unit=unit_id)
        if ctx.load_config().learning.auto:
            from linja.learning import batches

            batches.request(conn, course_id, "materials_changed", _unit_files(conn, unit_id))
    left = lessons.unread_pages(conn, unit_id)
    if left and not unit["brief"]:
        # Its pages first; the brief is written from them once they are read.
        from linja.selfcourse import scanread

        cdir = Path(_course(conn, course_id)["dir"])
        for fid in _unit_files(conn, unit_id):
            scanread.wake(cdir, fid)
        read_scans(ctx, conn, course_id)
        return {"id": unit_id, "brief": "", "writing": True, "reading": left}
    if not unit["brief"]:
        cfg = ctx.load_config()

        def work(c: sqlite3.Connection) -> None:
            lessons.write_brief(c, unit_id, ctx.backend(cfg, "coach"), _language())
            view.rebuild(c, int(unit["course_id"]))

        services._once(ctx, f"brief:{unit_id}", work)
    return {"id": unit_id, "brief": unit["brief"], "writing": not unit["brief"]}


def _unit_files(conn: sqlite3.Connection, unit_id: int) -> list[int]:
    return [
        int(r[0]) for r in conn.execute("SELECT DISTINCT course_file_id FROM unit_part WHERE unit_id = ?", (unit_id,))
    ]


def lesson_done(ctx: services.Context, conn: sqlite3.Connection, unit_id: int, done: bool) -> dict[str, Any]:
    """A lesson finished: the next ones are prepared (REQUIREMENTS §4.15 填鸭式的路)."""
    from linja.learning import batches

    unit = conn.execute("SELECT * FROM learning_unit WHERE id = ?", (unit_id,)).fetchone()
    if unit is None:
        raise services.NotFound(f"lesson {unit_id}")
    lessons.mark_done(conn, unit_id, done)
    course_id = int(unit["course_id"])
    if done and ctx.load_config().learning.auto:
        waiting = conn.execute(
            "SELECT COUNT(*) FROM learning_unit WHERE course_id = ? AND learned = 0 AND planned_by IN ('coach', 'cut')",
            (course_id,),
        ).fetchone()[0]
        if waiting:
            files = [
                int(r[0])
                for r in conn.execute(
                    "SELECT DISTINCT course_file_id FROM unit_part p JOIN learning_unit u ON u.id = p.unit_id "
                    "WHERE u.course_id = ? AND u.learned = 0",
                    (course_id,),
                )
            ]
            batches.request(conn, course_id, "materials_changed", files)
    record_event(conn, "lesson_done", "course", course_id, unit=unit_id, done=done)
    return {"id": unit_id, "done": done}


def today(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """The next lesson of each course in lessons, for 今天的课."""
    out = []
    for c in conn.execute(
        "SELECT DISTINCT c.* FROM course c JOIN learning_unit u ON u.course_id = c.id "
        "WHERE c.hidden = 0 AND u.planned_by IN ('coach', 'cut') ORDER BY c.pinned DESC, c.id"
    ).fetchall():
        nxt = lessons.next_lesson(conn, int(c["id"]))
        total, done = conn.execute(
            "SELECT COUNT(*), SUM(done_at IS NOT NULL) FROM learning_unit WHERE course_id = ?", (c["id"],)
        ).fetchone()
        out.append(
            {
                "course_id": c["id"],
                "course": c["name"],
                "self": is_self(c),
                "total": total,
                "done": done or 0,
                "next": None
                if nxt is None
                else {"id": nxt["id"], "title": nxt["title"], "minutes": nxt["minutes"], "stage": nxt["stage_title"]},
            }
        )
    return out


# ------------------------------------------------------------------ planning and collecting


def plan_say(ctx: services.Context, conn: sqlite3.Connection, course_id: int, text: str) -> dict[str, Any]:
    """The student talks with the Coach about the course plan; answered in the background."""
    from linja import usage

    _own(conn, course_id)
    cfg = ctx.load_config()
    reason = usage.blocked(conn, cfg, "ask", "coach")
    if reason is not None:
        raise services.Conflict(t(f"usage.blocked.{reason}"))

    def work(c: sqlite3.Connection) -> None:
        try:
            answer = plan.say(c, course_id, text, ctx.backend(cfg, "coach"), _language())
        except Exception as err:  # noqa: BLE001 - shown on the page as it is; nothing made up
            st = plan.state(c, course_id)
            plan._save(
                c,
                course_id,
                "failed",
                st["plan"],
                [*st["talk"], {"who": "user", "text": text.strip()[:2000]}, {"who": "error", "text": f"{err}"[:300]}],
            )
            return
        found = (answer["plan"].get("materials") or {}).get("find") or []
        # Collected once, when the plan is first made: later turns of the talk do not search again.
        if answer["done"] and answer["first"] and found and cfg.learning.collect:
            topic = "; ".join(f"{x.get('what', '')} ({x.get('search', '')})" for x in found[:8])
            _collect(ctx, c, course_id, topic, answer["plan"].get("goal", ""))
        if answer["scope"] or answer["recut"]:
            _cut_scope(ctx, c, course_id, everything=answer["recut"])

    services._once(ctx, f"plan:{course_id}", work)
    return plan.state(conn, course_id) | {"waiting": True}


def _cut_scope(ctx: services.Context, conn: sqlite3.Connection, course_id: int, everything: bool = False) -> None:
    """Cut what the scope now holds (only its new or changed parts unless ``everything``), lay the
    lessons out and prepare them. The student asked: only a pause or the day's limit holds it back."""
    from linja import usage
    from linja.learning import batches

    cfg = ctx.load_config()
    coach = None
    if usage.blocked(conn, cfg, "ask", "coach") is None:
        try:
            coach = ctx.backend(cfg, "coach")
        except Exception as err:  # noqa: BLE001 - no model: the rules cut, said in the cut's notes
            log.info("no Coach for the lessons: %s", err)
    lessons.plan(conn, course_id, coach, _language(), asked=everything)
    view.rebuild(conn, course_id)
    read_scans(ctx, conn, course_id)  # pages of the new parts are read when they are scans
    if cfg.learning.auto:
        ids = [int(r[0]) for r in conn.execute("SELECT id FROM course_file WHERE course_id = ?", (course_id,))]
        batches.request(conn, course_id, "materials_changed", ids)


def set_scope(
    ctx: services.Context, conn: sqlite3.Connection, course_id: int, parts: list[dict[str, Any]]
) -> dict[str, Any]:
    """The student ticked chapters in the index (REQUIREMENTS §4.15): the scope is theirs; what is
    new in it is cut in the background."""
    from linja.selfcourse import scope

    _own(conn, course_id)
    chosen = [
        scope.Part(int(p["file_id"]), int(p.get("from") or 0), int(p.get("to") or 0), str(p.get("depth") or "normal"))
        for p in parts
    ]
    problems = scope.replace(conn, course_id, chosen, "user")
    services._once(ctx, f"scope:{course_id}", lambda c: _cut_scope(ctx, c, course_id))
    return details(conn, course_id) | {"problems": problems}


def collect_now(ctx: services.Context, conn: sqlite3.Connection, course_id: int, topic: str, details: str = "") -> None:
    from linja import usage

    _own(conn, course_id)
    cfg = ctx.load_config()
    if not cfg.learning.collect:
        raise services.Conflict(t("self.collect_off"))
    reason = usage.blocked(conn, cfg, "ask", "searcher")
    if reason is not None:
        raise services.Conflict(t(f"usage.blocked.{reason}"))
    services._once(ctx, f"collect:{course_id}", lambda c: _collect(ctx, c, course_id, topic, details))


def _collect(ctx: services.Context, conn: sqlite3.Connection, course_id: int, topic: str, details: str) -> None:
    cfg = ctx.load_config()
    course = _course(conn, course_id)
    kind, _ = cfg.backend.for_role("searcher")
    limit = int(params.get(conn, "collect.max_files"))
    provider = cfg.backend.api.get(kind)
    can_search = kind == "codex" or bool(provider and provider.search)
    try:
        found = collect.find(ctx.backend(cfg, "searcher"), course, topic, details, _language(), can_search, limit)
    except SearchUnavailable as err:
        # Not enabled for this account (Doubao's search must be turned on in its console), or not
        # for this model: ask without searching, and say how to turn it on.
        record_event(conn, "searcher_note", "course", course_id, note=t("self.search_off", why=str(err)[:200]))
        found = collect.find(
            ctx.backend(cfg, "searcher", search=False), course, topic, details, _language(), False, limit
        )
    collect.save(conn, course_id, found["links"])
    record_event(conn, "searcher_note", "course", course_id, note=found["note"], missing=found["missing"])
    _refresh(ctx, conn, course_id, replan=False)


# ------------------------------------------------------------------ the home page


def home_say(ctx: services.Context, conn: sqlite3.Connection, text: str) -> dict[str, Any]:
    """REQUIREMENTS §8.1 首页: the student talks to Main, who looks like their pet. What can be done at
    once is done (a course, collecting, skipping, the rules) and the pet says so; anything else the
    pet answers in its own voice from what LINJA knows (pet_talk)."""
    from linja import pet_growth, pet_talk

    text = text.strip()
    if not text:
        raise services.Conflict("empty message")
    out = say(ctx, conn, text)
    req = out["request"]
    pet = pet_growth.active(conn)
    done = ""
    if out.get("reply"):
        done = out["reply"]
    elif out.get("course_id"):
        # REQUIREMENTS §8.1 “我想学某某”: where it is, where the material goes, the Coach's questions,
        # and whether to collect from the web; a missing AI is said with what to click.
        course = _course(conn, int(out["course_id"]))
        if req["intent"] == "collect":
            done = t("home.did.collect", name=course["name"])
        else:
            done = t("home.did.course", name=course["name"], path=str(folders(course)["materials"]))
        if not services.ai_ready(ctx):
            done += "\n\n" + t("home.did.noAi")
    elif out.get("adjusted") or out.get("refused"):
        done = t(
            "home.did.adjust", what="; ".join(f"{a['key']} = {a['value']}" for a in out.get("adjusted", [])) or "-"
        )
        if out.get("refused"):
            done += " " + t("home.did.refused", why="; ".join(out["refused"])[:300])
    elif out.get("skipped") is not None:
        names = ", ".join(s["title"] for s in out["skipped"])
        done = t("home.did.skip", names=names) if names else t("home.did.skip_none")
    if done:
        # Said at once, in the conversation, with a link to where it happened.
        pet_talk.say_now(conn, text, done, pet=pet, page="courses" if out.get("course_id") else "none")
        return out | {"answered": True}
    reply_id = pet_talk.post(conn, text, pet=pet)
    cfg = ctx.load_config()
    services._once(
        ctx,
        f"pet-chat-{reply_id}",
        lambda c: pet_talk.answer(c, reply_id, lambda: ctx.backend(cfg, "main", timeout_s=pet_talk.TIMEOUT_S), pet=pet),
    )
    return out | {"reply_id": reply_id}


# ------------------------------------------------------------------ the student's words


def say(ctx: services.Context, conn: sqlite3.Connection, text: str, course_id: int | None = None) -> dict[str, Any]:
    """One line from the student, anywhere: Main turns it into a request (main/command.md), then
    LINJA does what it can at once and tells the page where the rest goes."""
    cfg = ctx.load_config()
    course = _course(conn, course_id) if course_id is not None else None
    try:
        main = ctx.backend(cfg, "main")
    except Exception:  # noqa: BLE001 - no model: the words go on as they are
        main = None
    req = command.parse(conn, text, main, f"{course['name']} (id {course['id']})" if course is not None else "")
    out: dict[str, Any] = {"request": req.view()}
    if req.unavailable:
        # The words could not be understood: tell the student why, and let the page fall back
        # (a course by that name) instead of doing nothing.
        out["unavailable"] = t("command.unavailable", why=req.unavailable)
    if req.intent == "refuse":
        out["reply"] = t("command.refused") if req.reason in ("", "obvious") else req.reason
    elif req.intent == "create_course":
        made = new_course(ctx, conn, req.topic or text[:60], "")
        out["course_id"] = made["id"]
        plan_say(ctx, conn, made["id"], text)
    elif req.intent == "collect":
        if course is None or not is_self(course):
            # "Collect material for PDE" right after making the PDE course goes into that course.
            known = _course_named(conn, req.topic)
            if known is not None:
                course_id = int(known["id"])
            else:
                course_id = new_course(ctx, conn, req.topic or text[:60], "")["id"]
            out["course_id"] = course_id
        else:
            course_id = int(course["id"])
        collect_now(ctx, conn, int(course_id), req.topic or text, req.details)
    elif req.intent == "skip_point" and course is not None:
        out["skipped"] = _skip_by_words(conn, int(course["id"]), req.topic, req.details)
    elif req.intent == "adjust":
        done, refused = params.adjust(conn, req.adjust)
        out["adjusted"], out["refused"] = done, refused
    return out


def _course_named(conn: sqlite3.Connection, topic: str) -> sqlite3.Row | None:
    """The student's own course the words are about: its name in them, or them in its name; with
    no words, the newest one."""
    rows = [r for r in conn.execute("SELECT * FROM course WHERE source = 'self' AND hidden = 0 ORDER BY id DESC")]
    words = topic.strip().lower()
    if not words:
        return rows[0] if rows else None
    return next((r for r in rows if r["name"].lower() in words or words in r["name"].lower()), None)


def _skip_by_words(conn: sqlite3.Connection, course_id: int, topic: str, why: str) -> list[dict[str, Any]]:
    """The knowledge points whose title holds the words the student used; at most five."""
    words = [w for w in topic.split() if len(w) > 1] or [topic]
    rows = conn.execute(
        "SELECT id, title FROM knowledge_point WHERE course_id = ? AND "
        + " AND ".join("title LIKE ?" for _ in words)
        + " AND id NOT IN (SELECT knowledge_point_id FROM point_skip) LIMIT 5",
        (course_id, *[f"%{w}%" for w in words]),
    ).fetchall()
    reason = why if why in skips.REASONS else "known"
    return [skips.skip(conn, int(r["id"]), reason) | {"title": r["title"]} for r in rows]
