"""HTTP API and event stream (ARCHITECTURE §13).

REST under /api, Server-Sent Events at /api/events fed from the append-only Event
table. Clients (desktop pet, Dashboard) hold no business logic and never touch the
database or workspace directly (§1); everything goes through `linja.services`.

Auth: every route except /api/health needs the local token as
``Authorization: Bearer <token>``. /api/events also accepts ``?token=`` because the
browser's EventSource cannot set headers.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import sqlite3
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from linja import __version__, pet_growth, pet_spirits, phone, services, updates
from linja import params as rules
from linja.core.db import record_event
from linja.i18n import set_default_language, set_language, t
from linja.learning import skips
from linja.scheduler.executor import Executor
from linja.scheduler.scheduler import Scheduler
from linja.scheduler.sync import SyncAuthError
from linja.selfcourse import service as self_service
from linja.sources import local
from linja.sources.canvas_api import CanvasError


class HiddenBody(BaseModel):
    hidden: bool


class LearnChoiceBody(BaseModel):
    chosen: list[int]
    asked: list[int]


class StartBody(BaseModel):
    fresh: bool = False


class LocalAssignmentBody(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(default="", max_length=200_000)
    course: str = "local"
    due_at: str | None = None


class PolicyBody(BaseModel):
    mode: str
    minutes: int = 0


class LoginBody(BaseModel):
    secret: str = Field(min_length=1, max_length=20_000)


class SyncBody(BaseModel):
    courses: list[str] | None = None


class PracticeBody(BaseModel):
    kind: str = "daily"
    course_id: int | None = None
    unit_id: int | None = None  # "练这个单元" (REQUIREMENTS §4.10.0)
    chapter: str | None = None
    count: int = Field(default=20, ge=1, le=100)
    time_limit_min: int = Field(default=0, ge=0, le=600)


class UnitTitleBody(BaseModel):
    title: str = Field(default="", max_length=120)


class UnitPartBody(BaseModel):
    file_id: int
    page_from: int | None = Field(default=None, ge=1)
    page_to: int | None = Field(default=None, ge=1)


class UnitPartsBody(BaseModel):
    parts: list[UnitPartBody] = Field(max_length=200)


class SubjectBody(BaseModel):
    subject: str
    secondary: list[str] = Field(default_factory=list, max_length=2)


class LabBody(BaseModel):
    folder: str = Field(min_length=1, max_length=300)


class FileCategoryBody(BaseModel):
    category: str


class CourseOrderBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class FlagBody(BaseModel):
    value: bool


class ChatBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class AssignmentChatBody(ChatBody):
    then: Literal["", "redo", "carry_on"] = ""  # the work starts with these words (REQUIREMENTS §4.12)


class CourseChatBody(ChatBody):
    slide_id: int | None = None  # the slide open next to the chat, read first (ARCHITECTURE §13)


class DownloadBody(BaseModel):
    category: str
    folder: str | None = None


class KeyBody(BaseModel):
    key: str = Field(min_length=1, max_length=4000)


class SyncStartBody(BaseModel):
    workspace: str = ""  # where the course files go; only before the first sync


class MotionsBody(BaseModel):
    ids: list[str] = Field(max_length=100)


class FollowBody(BaseModel):
    spirit: int | None = None


class BattleBody(BaseModel):
    course_id: int | None = None  # None: the meadow
    unit_id: int | None = None


class BattleAnswerBody(BaseModel):
    answer: str = Field(max_length=2000)
    seconds: int | None = None


class OpenBody(BaseModel):
    kind: str
    id: int
    area: str = "folder"
    path: str = ""  # a file inside that area (assignments)


LOCAL_CLIENTS = {"127.0.0.1", "::1", "localhost"}


class AnswerBody(BaseModel):
    question_id: int
    answer: str = Field(max_length=20_000)
    seconds: int | None = Field(default=None, ge=0)


class PetQuizBody(BaseModel):
    question_id: int
    answer: str = Field(min_length=1, max_length=200)


class PeekBody(BaseModel):
    question_id: int


class JudgeBody(BaseModel):
    question_id: int
    knew: bool


class ExplainBody(BaseModel):
    asked: str = Field("", max_length=500)
    practice_id: int | None = None


class CheckBody(BaseModel):
    answers: list[AnswerBody] = Field(default_factory=list, max_length=200)


class NewCourseBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    goal: str = Field(default="", max_length=500)


class SayBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    course_id: int | None = None


class ScopePart(BaseModel):
    file_id: int
    from_: int = Field(0, alias="from")
    to: int = 0
    depth: Literal["deep", "normal", "light"] = "normal"


class ScopeBody(BaseModel):
    parts: list[ScopePart] = Field(max_length=500)


class CollectBody(BaseModel):
    topic: str = Field(min_length=1, max_length=500)
    details: str = Field(default="", max_length=800)


class ChoosePetBody(BaseModel):
    pet: str = Field(min_length=1, max_length=20)


class CheckRunBody(BaseModel):
    only: list[str] = Field(default_factory=list, max_length=10)


class SkipBody(BaseModel):
    reason: str = Field(pattern=r"^(known|unimportant|outdated)$")


class DoneBody(BaseModel):
    done: bool = True


class ParamBody(BaseModel):
    value: Any


class ExamBody(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


def create_app(
    ctx: services.Context, token: str, run_workers: bool = True, dashboard_dir: Path | None = None
) -> FastAPI:
    if len(token) < 16:
        raise ValueError("API token too short")
    ui = ctx.load_config().ui
    set_language(ui.language)
    set_default_language(ui.default_language)
    executor = Executor(ctx)
    scheduler = Scheduler(ctx, target_factory=ctx.submission_target)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if run_workers:
            executor.start()
            scheduler.start()
            # Housekeeping that may take a minute on a big folder: never in the way of the first page.
            threading.Thread(target=services.clean_versions, args=(ctx,), name="linja-clean", daemon=True).start()
        yield
        if run_workers:
            scheduler.stop()
            executor.stop()

    app = FastAPI(title="LINJA", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.executor = executor
    app.state.scheduler = scheduler

    def check(supplied: str | None) -> None:
        if not supplied or not hmac.compare_digest(supplied, token):
            raise HTTPException(401, "missing or wrong token")

    def auth(request: Request) -> None:
        header = request.headers.get("authorization", "")
        check(header[7:] if header.lower().startswith("bearer ") else None)

    def conn() -> Iterator[sqlite3.Connection]:
        c = ctx.connect()
        try:
            yield c
        finally:
            c.close()

    Auth = Depends(auth)
    Conn = Depends(conn)

    def translate(err: Exception) -> HTTPException:
        if isinstance(err, (services.NotFound, LookupError)):
            return HTTPException(404, str(err))
        if isinstance(err, services.Conflict):
            return HTTPException(409, str(err))
        if isinstance(err, services.NotConfigured):
            return HTTPException(412, f"not configured: {err}")
        if isinstance(err, SyncAuthError):
            return HTTPException(502, t("todo.connection_expired"))
        if isinstance(err, (ValueError, local.LocalSourceError)):
            return HTTPException(422, str(err))
        if isinstance(err, CanvasError):
            return HTTPException(502, f"canvas: {err}")
        raise err

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    # ------------------------------------------------------------ courses of one's own (§4.15)

    @app.post("/api/self-courses", dependencies=[Auth])
    def self_new(body: NewCourseBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.new_course(ctx, c, body.name, body.goal))  # type: ignore[no-any-return]

    @app.get("/api/self-courses/{course_id}", dependencies=[Auth])
    def self_details(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.details(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/self-courses/{course_id}/scan", status_code=202, dependencies=[Auth])
    def self_scan(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, bool]:
        _call(lambda: self_service.details(c, course_id))
        self_service.refresh(ctx, course_id)
        return {"started": True}

    @app.post("/api/self-courses/{course_id}/files/{file_id}/reread", dependencies=[Auth])
    def self_reread(course_id: int, file_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.reread(ctx, c, course_id, file_id))  # type: ignore[no-any-return]

    @app.post("/api/self-courses/{course_id}/replan", status_code=202, dependencies=[Auth])
    def self_replan(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, bool]:
        _call(lambda: self_service.replan(ctx, c, course_id))
        return {"started": True}

    @app.put("/api/self-courses/{course_id}/scope", dependencies=[Auth])
    def self_scope(course_id: int, body: ScopeBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        parts = [{"file_id": p.file_id, "from": p.from_, "to": p.to, "depth": p.depth} for p in body.parts]
        return _call(lambda: self_service.set_scope(ctx, c, course_id, parts))  # type: ignore[no-any-return]

    @app.post("/api/self-courses/{course_id}/plan", dependencies=[Auth])
    def self_plan(course_id: int, body: ChatBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.plan_say(ctx, c, course_id, body.text))  # type: ignore[no-any-return]

    @app.post("/api/self-courses/{course_id}/collect", status_code=202, dependencies=[Auth])
    def self_collect(course_id: int, body: CollectBody, c: sqlite3.Connection = Conn) -> dict[str, bool]:
        _call(lambda: self_service.collect_now(ctx, c, course_id, body.topic, body.details))
        return {"started": True}

    @app.get("/api/lessons/today", dependencies=[Auth])
    def lessons_today(c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return self_service.today(c)

    @app.get("/api/units/{unit_id}/brief", dependencies=[Auth])
    def unit_brief(unit_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.lesson_brief(ctx, c, unit_id))  # type: ignore[no-any-return]

    @app.post("/api/units/{unit_id}/done", dependencies=[Auth])
    def unit_done(unit_id: int, body: DoneBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.lesson_done(ctx, c, unit_id, body.done))  # type: ignore[no-any-return]

    @app.post("/api/home/say", dependencies=[Auth])
    def home_say(body: ChatBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.home_say(ctx, c, body.text))  # type: ignore[no-any-return]

    @app.post("/api/say", dependencies=[Auth])
    def say(body: SayBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: self_service.say(ctx, c, body.text, body.course_id))  # type: ignore[no-any-return]

    # Skipped knowledge points (REQUIREMENTS §4.10.2).
    @app.post("/api/points/{point_id}/skip", dependencies=[Auth])
    def point_skip(point_id: int, body: SkipBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: skips.skip(c, point_id, body.reason))  # type: ignore[no-any-return]

    @app.delete("/api/points/{point_id}/skip", dependencies=[Auth])
    def point_restore(point_id: int, c: sqlite3.Connection = Conn) -> dict[str, bool]:
        _call(lambda: skips.restore(c, point_id))
        return {"restored": True}

    @app.get("/api/skips", dependencies=[Auth])
    def skipped(course: int | None = None, q: str = "", c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return skips.listing(c, course, q)

    # The learning rules Main and the student may tune (REQUIREMENTS §4.1 Main 能调控软件).
    @app.get("/api/params", dependencies=[Auth])
    def params_list(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return rules.listing(c)

    @app.put("/api/params/{key}", dependencies=[Auth])
    def params_set(key: str, body: ParamBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: rules.set_value(c, key, body.value, "user", "set in Settings"))  # type: ignore[no-any-return]

    @app.post("/api/params/changes/{change_id}/undo", dependencies=[Auth])
    def params_undo(change_id: int, c: sqlite3.Connection = Conn) -> dict[str, bool]:
        _call(lambda: rules.undo(c, change_id))
        return {"undone": True}

    @app.get("/api/today", dependencies=[Auth])
    def today(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.today(c)

    @app.get("/api/assignments", dependencies=[Auth])
    def assignments(course: str | None = None, all: bool = False, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return services.list_assignments(c, course, include_inactive=all)

    @app.put("/api/assignments/{aid}/hidden", dependencies=[Auth])
    def assignment_hidden(aid: int, body: HiddenBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.hide_assignment(c, aid, body.hidden))  # type: ignore[no-any-return]

    @app.get("/api/assignments/{aid}", dependencies=[Auth])
    def assignment(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            return services.assignment_detail(c, aid)
        except Exception as err:
            raise translate(err) from err

    @app.get("/api/assignments/{aid}/flow", dependencies=[Auth])
    def flow(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            return services.flow(c, aid)
        except Exception as err:
            raise translate(err) from err

    @app.get("/api/assignments/{aid}/documents", dependencies=[Auth])
    def documents(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            return services.documents(c, aid)
        except Exception as err:
            raise translate(err) from err

    @app.post("/api/assignments/{aid}/start", status_code=202, dependencies=[Auth])
    def start(aid: int, body: StartBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            services.start(ctx, c, aid, body.fresh)
        except Exception as err:
            raise translate(err) from err
        return {"queued": aid}

    @app.post("/api/assignments", status_code=201, dependencies=[Auth])
    def add_local(body: LocalAssignmentBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            aid = services.add_local(
                ctx, c, title=body.title, text=body.text, files=[], course_code=body.course, due_at=body.due_at
            )
        except Exception as err:
            raise translate(err) from err
        return {"id": aid}

    @app.post("/api/assignments/{aid}/candidate/{artifact_id}", dependencies=[Auth])
    def candidate(aid: int, artifact_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            services.set_candidate(c, aid, artifact_id)
        except Exception as err:
            raise translate(err) from err
        return {"candidate": artifact_id}

    @app.post("/api/assignments/{aid}/submit", dependencies=[Auth])
    def submit_route(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            return services.submit_now(ctx, c, aid)
        except Exception as err:
            raise translate(err) from err

    @app.put("/api/{scope}s/{scope_id}/fallback", dependencies=[Auth])
    def fallback(scope: str, scope_id: int, body: PolicyBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        if scope not in ("course", "assignment"):
            raise HTTPException(404, "unknown scope")
        try:
            return services.set_fallback(c, scope, scope_id, body.mode, body.minutes)
        except Exception as err:
            raise translate(err) from err

    @app.get("/api/{scope}s/{scope_id}/fallback", dependencies=[Auth])
    def fallback_get(scope: str, scope_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        if scope not in ("course", "assignment"):
            raise HTTPException(404, "unknown scope")
        return services.fallback_info(c, scope, scope_id)

    @app.get("/api/assignments/{aid}/mine", dependencies=[Auth])
    def mine_status(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            return services.mine_status(c, aid)
        except Exception as err:
            raise translate(err) from err

    @app.post("/api/assignments/{aid}/mine/seed/{artifact_id}", dependencies=[Auth])
    def mine_seed(aid: int, artifact_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            return services.mine_seed(c, aid, artifact_id)
        except Exception as err:
            raise translate(err) from err

    @app.post("/api/assignments/{aid}/mine/snapshot", status_code=201, dependencies=[Auth])
    def mine_snapshot(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            return services.mine_snapshot(c, aid)
        except Exception as err:
            raise translate(err) from err

    @app.get("/api/files", dependencies=[Auth])
    def files(c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        out = []
        for f in services.list_files(c):
            f["manifest"] = json.loads(f.pop("manifest_json"))
            out.append(f)
        return out

    @app.get("/api/todos", dependencies=[Auth])
    def todo_list(c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return services.list_todos(c)

    @app.post("/api/todos/{todo_id}/done", dependencies=[Auth])
    def todo_done(todo_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            services.resolve_todo(c, todo_id)
        except Exception as err:
            raise translate(err) from err
        return {"done": todo_id}

    @app.post("/api/sources/canvas/sync", dependencies=[Auth])
    def sync(body: SyncBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        try:
            rep = services.sync(ctx, c, set(body.courses) if body.courses else None)
        except Exception as err:
            raise translate(err) from err
        return rep.__dict__

    @app.get("/api/update", dependencies=[Auth])
    def update(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return updates.view(c)

    @app.post("/api/system/update", dependencies=[Auth])
    def system_update(body: dict[str, Any], c: sqlite3.Connection = Conn) -> dict[str, Any]:
        """The shell's word about new versions (ARCHITECTURE §14.1)."""
        _call(lambda: services.report_update(c, body))
        return {"ok": True}

    @app.get("/api/sync/status", dependencies=[Auth])
    def sync_status(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.sync_status(ctx, c)

    @app.post("/api/sync/start", status_code=202, dependencies=[Auth])
    def sync_start(body: SyncStartBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.start_sync(ctx, c, body.workspace))  # type: ignore[no-any-return]

    @app.post("/api/sources/canvas/login", dependencies=[Auth])
    def canvas_login(body: LoginBody) -> dict[str, Any]:
        try:
            return services.canvas_login(ctx, body.secret)
        except Exception as err:
            raise translate(err) from err

    @app.get("/api/sources/canvas/schools", dependencies=[Auth])
    def canvas_schools(q: str = "") -> dict[str, Any]:
        """Find a school's Canvas address by its name (Settings and the first-run guide)."""
        try:
            return services.find_schools(ctx, q)
        except Exception as err:
            raise translate(err) from err

    @app.delete("/api/sources/canvas/login", dependencies=[Auth])
    def canvas_logout() -> dict[str, Any]:
        return services.canvas_logout(ctx)

    # ---- course library and learning (REQUIREMENTS §4.9, §4.10)

    def _call(fn: Any) -> Any:
        try:
            return fn()
        except Exception as err:
            raise translate(err) from err

    @app.get("/api/courses", dependencies=[Auth])
    def courses(c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return services.courses(c)

    # The course list (ARCHITECTURE §13 课程列表): history, order, hide, add back.
    @app.get("/api/courses/history", dependencies=[Auth])
    def course_history(c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return services.courses(c, history=True)

    # REQUIREMENTS §4.10 先问整理哪些课: the multiple-choice question on the Courses page.
    @app.get("/api/courses/learn-choice", dependencies=[Auth])
    def learn_choice(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.learn_choice(c)

    @app.post("/api/courses/learn-choice", dependencies=[Auth])
    def choose_learning(body: LearnChoiceBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.choose_learning(c, body.chosen, body.asked))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/learn/stop", dependencies=[Auth])
    def stop_learning(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.stop_learning(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/order", dependencies=[Auth])
    def course_order(body: CourseOrderBody, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.order_courses(c, body.ids))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/hidden", dependencies=[Auth])
    def course_hidden(course_id: int, body: FlagBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.set_course_flag(c, course_id, "hidden", body.value))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/pinned", dependencies=[Auth])
    def course_pinned(course_id: int, body: FlagBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        lists = _call(lambda: services.set_course_flag(c, course_id, "pinned", body.value))
        row = c.execute("SELECT current FROM course WHERE id = ?", (course_id,)).fetchone()
        if body.value and row is not None and not row["current"]:
            try:
                services.list_history_library(ctx, course_id)  # its material list, no downloads
            except services.NotConfigured:
                pass  # no Canvas yet: the next sync lists it
        return lists  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/library/download-all", status_code=202, dependencies=[Auth])
    def library_download_all(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.library_download_all(ctx, c, course_id))  # type: ignore[no-any-return]

    @app.get("/api/courses/{course_id}/library", dependencies=[Auth])
    def course_library(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.course_library(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/library/{file_id}/download", dependencies=[Auth])
    def library_download(file_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.library_download(ctx, c, file_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/library/download", status_code=202, dependencies=[Auth])
    def library_download_many(course_id: int, body: DownloadBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(  # type: ignore[no-any-return]
            lambda: services.library_download_many(ctx, c, course_id, body.category, body.folder)
        )

    @app.get("/api/assignments/{aid}/area/{area}", dependencies=[Auth])
    def area_files(aid: int, area: str, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.area_files(c, aid, area))  # type: ignore[no-any-return]

    @app.get("/api/view", dependencies=[Auth])
    def view(
        kind: str, id: int, area: str = "", path: str = "", text: bool = False, c: sqlite3.Connection = Conn
    ) -> Any:
        """A file for the in-app viewer (raw bytes, or extracted text with text=true)."""
        target = _call(lambda: services.view_path(c, kind, id, area, path))
        if text:
            return services.view_text(target)
        return FileResponse(target, content_disposition_type="inline")

    @app.get("/api/library/{file_id}/pdf", dependencies=[Auth])
    def library_pdf(file_id: int, c: sqlite3.Connection = Conn) -> FileResponse:
        """Slides are read inside LINJA (REQUIREMENTS §4.9); everything else opens in a folder."""
        path = _call(lambda: services.slide_pdf(c, file_id))
        return FileResponse(path, media_type="application/pdf", content_disposition_type="inline")

    @app.get("/api/library/{file_id}", dependencies=[Auth])
    def library_preview(file_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.library_preview(c, file_id))  # type: ignore[no-any-return]

    # ---- learning units (REQUIREMENTS §4.10.0)
    @app.get("/api/courses/{course_id}/units", dependencies=[Auth])
    def course_units(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.course_units(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/units/propose", dependencies=[Auth])
    def propose_units(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.propose_units(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/units", status_code=201, dependencies=[Auth])
    def create_unit(course_id: int, body: UnitTitleBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.create_unit(c, course_id, body.title))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/units/order", dependencies=[Auth])
    def order_units(course_id: int, body: CourseOrderBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.order_units(c, course_id, body.ids))  # type: ignore[no-any-return]

    @app.patch("/api/units/{unit_id}", dependencies=[Auth])
    def rename_unit(unit_id: int, body: UnitTitleBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.rename_unit(c, unit_id, body.title))  # type: ignore[no-any-return]

    @app.put("/api/units/{unit_id}/parts", dependencies=[Auth])
    def unit_parts(unit_id: int, body: UnitPartsBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        parts = [p.model_dump() for p in body.parts]
        return _call(lambda: services.set_unit_parts(c, unit_id, parts))  # type: ignore[no-any-return]

    @app.delete("/api/units/{unit_id}", dependencies=[Auth])
    def delete_unit(unit_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.delete_unit(c, unit_id))  # type: ignore[no-any-return]

    @app.get("/api/units/{unit_id}/knowledge", dependencies=[Auth])
    def unit_knowledge(unit_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.unit_knowledge(c, unit_id))  # type: ignore[no-any-return]

    @app.get("/api/units/{unit_id}/mistakes", dependencies=[Auth])
    def unit_mistakes(unit_id: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        services.resume_mistakes(ctx, c)
        return _call(lambda: services.unit_mistakes(c, unit_id))  # type: ignore[no-any-return]

    @app.patch("/api/library/{file_id}", dependencies=[Auth])
    def file_category(file_id: int, body: FileCategoryBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.set_file_category(c, file_id, body.category))  # type: ignore[no-any-return]

    # ---- the prompt compiler (ARCHITECTURE 9.1)
    @app.get("/api/subjects", dependencies=[Auth])
    def subjects() -> list[dict[str, str]]:
        return services.subjects_list()

    @app.get("/api/courses/{course_id}/subject", dependencies=[Auth])
    def course_subject(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.course_subject(c, course_id))  # type: ignore[no-any-return]

    @app.patch("/api/courses/{course_id}/subject", dependencies=[Auth])
    def set_course_subject(course_id: int, body: SubjectBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.set_course_subject(c, course_id, body.subject, body.secondary))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/organize", status_code=202, dependencies=[Auth])
    def organize_course(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, bool]:
        _call(lambda: services.course_subject(c, course_id))  # 404 for an unknown course
        services.organize_course(ctx, course_id)
        return {"started": True}

    @app.get("/api/courses/{course_id}/labs", dependencies=[Auth])
    def course_labs(course_id: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.course_labs(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/labs/brief", status_code=202, dependencies=[Auth])
    def rewrite_lab(course_id: int, body: LabBody, c: sqlite3.Connection = Conn) -> dict[str, bool]:
        _call(lambda: services.course_subject(c, course_id))
        services.rewrite_lab_brief(ctx, course_id, body.folder)
        return {"started": True}

    @app.get("/api/courses/{course_id}/knowledge", dependencies=[Auth])
    def knowledge(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.knowledge(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/learn", status_code=202, dependencies=[Auth])
    def learn(course_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return {"batch_id": _call(lambda: services.request_learning(c, course_id))}

    # ---- the course window (REQUIREMENTS §4.10.0)
    @app.get("/api/courses/{course_id}/chat", dependencies=[Auth])
    def course_chat(course_id: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.course_chat_messages(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/chat", status_code=202, dependencies=[Auth])
    def course_chat_post(course_id: int, body: CourseChatBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        reply_id = _call(lambda: services.course_chat_post(c, course_id, body.text))
        services.start_course_chat_reply(ctx, course_id, reply_id, body.slide_id)
        return {"reply_id": reply_id}

    @app.get("/api/courses/{course_id}/slides", dependencies=[Auth])
    def course_slides(course_id: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return services.course_slides(c, course_id)

    # ---- weekly packs and exam dates (REQUIREMENTS §4.10, 2026-11-19)
    @app.get("/api/courses/{course_id}/weekly", dependencies=[Auth])
    def weekly_packs(course_id: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.weekly_packs(c, course_id))  # type: ignore[no-any-return]

    @app.get("/api/courses/{course_id}/exams", dependencies=[Auth])
    def course_exams(course_id: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.course_exams(c, course_id))  # type: ignore[no-any-return]

    @app.post("/api/courses/{course_id}/exams", dependencies=[Auth])
    def add_exam(course_id: int, body: ExamBody, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.add_course_exam(c, course_id, body.title, body.date))  # type: ignore[no-any-return]

    @app.delete("/api/courses/{course_id}/exams/{exam_id}", dependencies=[Auth])
    def delete_exam(course_id: int, exam_id: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.delete_course_exam(c, course_id, exam_id))  # type: ignore[no-any-return]

    @app.get("/api/assignments/{aid}/brief", dependencies=[Auth])
    def assignment_brief(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.assignment_brief(ctx, c, aid))  # type: ignore[no-any-return]

    @app.post("/api/assignments/{aid}/translate", dependencies=[Auth])
    def translate_brief(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.translate_brief(ctx, c, aid))  # type: ignore[no-any-return]

    def local_only(request: Request) -> None:
        # Only meaningful on the student's own computer (ARCHITECTURE §10, §13).
        host = request.client.host if request.client else ""
        if host not in LOCAL_CLIENTS | ctx.local_clients:
            raise HTTPException(403, "only on this computer")

    @app.get("/api/phone", dependencies=[Auth])
    def phone_status() -> dict[str, Any]:
        return services.phone_status(ctx)

    @app.post("/api/phone/start", dependencies=[Auth, Depends(local_only)])
    def phone_start(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.phone_start(ctx, c))  # type: ignore[no-any-return]

    @app.post("/api/phone/stop", dependencies=[Auth])
    def phone_stop() -> dict[str, Any]:
        phone.stop()
        return {"open": False}

    @app.post("/api/phone/firewall", dependencies=[Auth, Depends(local_only)])
    def phone_firewall() -> dict[str, Any]:
        _call(services.phone_firewall)
        return {"asked": True}

    @app.post("/api/phone/export", dependencies=[Auth, Depends(local_only)])
    def phone_export(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.phone_export(ctx, c))  # type: ignore[no-any-return]

    @app.post("/api/open", dependencies=[Auth, Depends(local_only)])
    def open_folder(body: OpenBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.open_folder(ctx, c, body.kind, body.id, body.area, body.path))  # type: ignore[no-any-return]

    @app.get("/api/assignments/{aid}/activity", dependencies=[Auth])
    def run_activity(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.run_activity(ctx, c, aid))  # type: ignore[no-any-return]

    @app.get("/api/assignments/{aid}/chat", dependencies=[Auth])
    def chat_list(aid: int, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return _call(lambda: services.chat_messages(c, aid))  # type: ignore[no-any-return]

    @app.post("/api/assignments/{aid}/chat", status_code=202, dependencies=[Auth])
    def chat_post(aid: int, body: AssignmentChatBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        reply_id = _call(lambda: services.chat_post(c, aid, body.text, then=body.then, ctx=ctx))
        # The Solver may think for a minute; the student's requests must not wait for it.
        services.start_chat_reply(ctx, aid, reply_id)
        return {"reply_id": reply_id}

    @app.post("/api/assignments/{aid}/revise", status_code=202, dependencies=[Auth])
    def revise(aid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        _call(lambda: services.request_revision(ctx, c, aid))
        return {"queued": aid}

    @app.get("/api/backends/models", dependencies=[Auth])
    def backend_models() -> dict[str, Any]:
        return services.models_view(ctx)

    @app.post("/api/backends/models/test", status_code=202, dependencies=[Auth])
    def backend_models_test() -> dict[str, Any]:
        return services.models_retest(ctx)

    @app.post("/api/backends/models/setup", status_code=202, dependencies=[Auth])
    def backend_models_setup(body: FlagBody) -> dict[str, Any]:
        return services.models_setup(ctx, body.value)

    @app.get("/api/backends/local/models", dependencies=[Auth])
    def local_models() -> dict[str, Any]:
        """Model servers on this computer (Ollama, LM Studio) and the models they have."""
        return services.local_models(ctx)

    @app.post("/api/backends/codex/login", dependencies=[Auth])
    def codex_login() -> dict[str, Any]:
        """Start `codex login`: the browser opens for the student to sign in."""
        try:
            return services.codex_login()
        except Exception as err:
            raise translate(err) from err

    @app.put("/api/backends/{kind}/key", dependencies=[Auth])
    def set_api_key(kind: str, body: KeyBody) -> dict[str, Any]:
        # The key goes to the keychain only (AGENTS.md rule 9); it is never echoed back.
        return _call(lambda: services.set_api_key(kind, body.key))  # type: ignore[no-any-return]

    @app.delete("/api/backends/{kind}/key", dependencies=[Auth])
    def delete_api_key(kind: str) -> dict[str, Any]:
        return _call(lambda: services.delete_api_key(kind))  # type: ignore[no-any-return]

    # The model check-up (REQUIREMENTS §7 模型体检): LINJA's own tasks, once each, in the background.
    @app.post("/api/backends/{kind}/check", status_code=202, dependencies=[Auth])
    def ai_check(kind: str, body: CheckRunBody) -> dict[str, Any]:
        return _call(lambda: services.ai_check_start(ctx, kind, body.only))  # type: ignore[no-any-return]

    @app.get("/api/backends/{kind}/check", dependencies=[Auth])
    def ai_check_state(kind: str) -> dict[str, Any]:
        return services.ai_check_state(kind)

    @app.post("/api/backends/{kind}/test", dependencies=[Auth])
    def test_api(kind: str) -> dict[str, Any]:
        return _call(lambda: services.test_api_backend(ctx, kind))  # type: ignore[no-any-return]

    @app.get("/api/usage", dependencies=[Auth])
    def usage(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.usage_report(ctx, c)

    @app.get("/api/usage/blocked", dependencies=[Auth])
    def usage_blocked(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.usage_blocked(ctx, c)

    @app.post("/api/usage/refresh", dependencies=[Auth])
    def usage_refresh(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.usage_report(ctx, c, force=True)

    @app.get("/api/agents", dependencies=[Auth])
    def agents(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.agents(c)

    @app.get("/api/practice/summary", dependencies=[Auth])
    def practice_summary(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.practice_summary(c)

    @app.get("/api/practice/mistakes", dependencies=[Auth])
    def practice_mistakes(course_id: int | None = None, c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        services.resume_mistakes(ctx, c, course_id)
        return services.mistakes(c, course_id)

    @app.post("/api/practice/mistakes/{qid}/retry", dependencies=[Auth])
    def retry_mistake(qid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.save_mistake(ctx, c, qid))  # type: ignore[no-any-return]

    @app.post("/api/practice/{pid}/mistakes/{qid}", dependencies=[Auth])
    def save_mistake(pid: int, qid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.save_mistake(ctx, c, qid, pid))  # type: ignore[no-any-return]

    @app.post("/api/practice", status_code=201, dependencies=[Auth])
    def practice_start(body: PracticeBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.practice_start(ctx, c, body.model_dump()))  # type: ignore[no-any-return]

    @app.get("/api/practice/{pid}", dependencies=[Auth])
    def practice_view(pid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.practice_view(ctx, c, pid))  # type: ignore[no-any-return]

    @app.post("/api/practice/{pid}/answer", dependencies=[Auth])
    def practice_answer(pid: int, body: AnswerBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(  # type: ignore[no-any-return]
            lambda: services.practice_answer(ctx, c, pid, body.question_id, body.answer, body.seconds)
        )

    @app.post("/api/practice/{pid}/peek", dependencies=[Auth])
    def practice_peek(pid: int, body: PeekBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.practice_peek(ctx, c, pid, body.question_id))  # type: ignore[no-any-return]

    @app.post("/api/practice/{pid}/judge", dependencies=[Auth])
    def practice_judge(pid: int, body: JudgeBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.practice_judge(ctx, c, pid, body.question_id, body.knew))  # type: ignore[no-any-return]

    @app.post("/api/questions/{qid}/explain", status_code=202, dependencies=[Auth])
    def question_explain(qid: int, body: ExplainBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.question_explain(ctx, c, qid, body.asked, body.practice_id))  # type: ignore[no-any-return]

    @app.post("/api/practice/{pid}/check", dependencies=[Auth])
    def practice_check(pid: int, body: CheckBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        answers = [a.model_dump() for a in body.answers]
        return _call(lambda: services.practice_check(ctx, c, pid, answers))  # type: ignore[no-any-return]

    @app.post("/api/practice/{pid}/finish", dependencies=[Auth])
    def practice_finish(pid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.practice_finish(ctx, c, pid))  # type: ignore[no-any-return]

    @app.get("/api/pet", dependencies=[Auth])
    def pet(focus: bool = False, after: int = -1, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        """``after``: the last event the pet has reacted to; what happened since is in ``moments``."""
        return services.pet_view(ctx, c, focus, after)

    @app.get("/api/pet/unlocks", dependencies=[Auth])
    def pet_unlocks(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return services.pet_unlocks(ctx, c)

    @app.post("/api/pet/choose", dependencies=[Auth])
    def pet_choose(body: ChoosePetBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_choose(ctx, c, body.pet))  # type: ignore[no-any-return]

    @app.get("/api/pet/roster", dependencies=[Auth])
    def pet_roster(c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return services.pet_roster(ctx, c)

    @app.get("/api/pet/chat", dependencies=[Auth])
    def pet_chat(c: sqlite3.Connection = Conn) -> list[dict[str, Any]]:
        return services.pet_chat(ctx, c)

    @app.post("/api/pet/chat", dependencies=[Auth])
    def pet_chat_post(body: ChatBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_chat_post(ctx, c, body.text))  # type: ignore[no-any-return]

    @app.get("/api/pet/growth", dependencies=[Auth])
    def growth(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return pet_growth.view(c)

    @app.post("/api/pet/growth/interactions/{action}", dependencies=[Auth])
    def growth_interaction(action: str, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_do(lambda: pet_growth.interact(c, action)))  # type: ignore[no-any-return]

    @app.post("/api/pet/growth/feed/{snack}", dependencies=[Auth])
    def growth_feed(snack: str, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_do(lambda: pet_growth.feed(c, snack)))  # type: ignore[no-any-return]

    @app.post("/api/pet/growth/buy/{item}", dependencies=[Auth])
    def growth_buy(item: str, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_do(lambda: pet_growth.buy(c, item)))  # type: ignore[no-any-return]

    @app.post("/api/pet/growth/wear/{item}", dependencies=[Auth])
    def growth_wear(item: str, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_do(lambda: pet_growth.wear(c, item)))  # type: ignore[no-any-return]

    @app.post("/api/pet/growth/motions", dependencies=[Auth])
    def growth_motions(body: MotionsBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return {"fresh": _call(lambda: pet_growth.saw_motions(c, body.ids))}

    @app.get("/api/pet/spirits", dependencies=[Auth])
    def spirits(c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return pet_spirits.overview(c)

    @app.post("/api/pet/spirits/follow", dependencies=[Auth])
    def spirit_follow(body: FollowBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        _call(lambda: services.pet_do(lambda: pet_spirits.follow(c, body.spirit)))
        return pet_growth.view(c)

    @app.post("/api/pet/battles", dependencies=[Auth])
    def battle_start(body: BattleBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_do(lambda: pet_spirits.start(c, body.course_id, body.unit_id)))  # type: ignore[no-any-return]

    @app.get("/api/pet/battles/{battle_id}", dependencies=[Auth])
    def battle_view(battle_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_do(lambda: pet_spirits.battle(c, battle_id)))  # type: ignore[no-any-return]

    @app.post("/api/pet/battles/{battle_id}/answer", dependencies=[Auth])
    def battle_answer(battle_id: int, body: BattleAnswerBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_battle_answer(ctx, c, battle_id, body.answer, body.seconds))  # type: ignore[no-any-return]

    @app.post("/api/pet/battles/{battle_id}/leave", dependencies=[Auth])
    def battle_leave(battle_id: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        _call(lambda: services.pet_do(lambda: pet_spirits.leave(c, battle_id)))
        return {"left": battle_id}

    @app.get("/api/pet/line", dependencies=[Auth])
    def pet_line(focus: bool = False, c: sqlite3.Connection = Conn) -> dict[str, Any] | None:
        return services.pet_line(ctx, c, focus)

    @app.get("/api/pet/quiz/{qid}", dependencies=[Auth])
    def pet_quiz_question(qid: int, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_quiz_question(c, qid))  # type: ignore[no-any-return]

    @app.post("/api/pet/quiz", dependencies=[Auth])
    def pet_quiz(body: PetQuizBody, c: sqlite3.Connection = Conn) -> dict[str, Any]:
        return _call(lambda: services.pet_quiz(ctx, c, body.question_id, body.answer))  # type: ignore[no-any-return]

    @app.post("/api/pet/quiet", dependencies=[Auth])
    def pet_quiet(c: sqlite3.Connection = Conn) -> dict[str, bool]:
        services.pet_quiet(c)
        return {"quiet": True}

    @app.post("/api/system/wake", dependencies=[Auth])
    def wake() -> dict[str, Any]:
        """The desktop shell reports a resume from sleep: catch up now (§11, §14)."""
        c = ctx.connect()
        try:
            record_event(c, "wake_reported")
        finally:
            c.close()
        return {"done": scheduler.tick()}

    @app.get("/api/backends", dependencies=[Auth])
    def backends() -> list[dict[str, Any]]:
        return services.backends(ctx)

    @app.get("/api/settings", dependencies=[Auth])
    def settings() -> dict[str, Any]:
        return services.get_settings(ctx)

    @app.patch("/api/settings", dependencies=[Auth])
    def update_settings(changes: dict[str, Any]) -> dict[str, Any]:
        try:
            return services.update_settings(ctx, changes)
        except Exception as err:
            raise translate(err) from err

    def events_auth(request: Request, token_q: str | None = Query(default=None, alias="token")) -> None:
        # Runs before streaming starts, so a bad token is a clean 401, not a broken stream.
        header = request.headers.get("authorization", "")
        check(header[7:] if header.lower().startswith("bearer ") else token_q)

    @app.get("/api/events", response_class=EventSourceResponse, dependencies=[Depends(events_auth)])
    async def events(
        request: Request,
        after: int = Query(default=0, ge=-1, description="-1 = only new events"),
        limit: int = Query(default=0, ge=0, description="stop after N events (0 = stream forever)"),
    ) -> AsyncIterator[ServerSentEvent]:
        """Push every new Event row. Reconnecting clients resume via Last-Event-ID."""
        last = int(request.headers.get("last-event-id") or after)
        c0 = ctx.connect()
        try:
            if last < 0:  # -1: only events from now on
                last = int(c0.execute("SELECT COALESCE(MAX(id), 0) FROM event").fetchone()[0])
        finally:
            c0.close()
        sent = 0
        idle = 0
        c = ctx.connect()
        try:
            while True:
                rows = c.execute("SELECT * FROM event WHERE id > ? ORDER BY id LIMIT 200", (last,)).fetchall()
                for r in rows:
                    last = r["id"]
                    payload = {
                        "type": r["type"],
                        "at": r["at"],
                        "entity": r["entity"],
                        "entity_id": r["entity_id"],
                        "payload": json.loads(r["payload"]),
                    }
                    yield ServerSentEvent(data=payload, event=r["type"], id=str(r["id"]))
                    sent += 1
                    if limit and sent >= limit:
                        return
                if await request.is_disconnected():
                    return
                if not rows:
                    idle += 1
                    if idle % 10 == 1:
                        yield ServerSentEvent(comment="keep-alive")
                    # A chat reply should show the moment it is written (REQUIREMENTS §4.10.0 回答要快).
                    await asyncio.sleep(0.2)
                else:
                    idle = 0
        finally:
            c.close()

    # The built Dashboard (apps/web/dist), if present, is served from the same origin
    # so the browser needs no CORS. Mounted last so /api routes take precedence.
    if dashboard_dir is not None and (dashboard_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dashboard_dir, html=True), name="dashboard")

        @app.middleware("http")
        async def fresh_page(request: Request, call_next: Any) -> Any:
            # index.html names the hashed bundles of the current build; if a window keeps
            # an old copy it keeps running the old interface after an update.
            response = await call_next(request)
            path = request.url.path
            if path == "/" or path.endswith(".html"):
                response.headers["Cache-Control"] = "no-cache"
            elif path.startswith("/assets/"):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return response

    return app
