"""A model's check-up (REQUIREMENTS §7 模型体检, ARCHITECTURE §7): LINJA's own tasks, each once.

People use all kinds of models. Before trusting one with a course, LINJA tries it on what it
will really be asked: a plain answer, a fixed-format answer, turning the student's words into a
request, cutting a book into lessons, writing questions, searching the web (as the Searcher), and
writing a file (as the Solver). Each item is timed and counted, and a failure says why; one
failure does not stop the next item. The calls are real and cost a little of the student's
quota; they are counted like any other.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from linja.backends import ChatBackend, Usage

CHECKS = ("reply", "json", "command", "lessons", "questions", "search", "solver")
LANGUAGE = "English"
SOLVER_TIMEOUT_S = 300


@dataclass
class Item:
    id: str
    ok: bool = False
    seconds: float = 0.0
    tokens: int = 0
    detail: str = ""


@dataclass
class Report:
    kind: str
    model: str | None
    items: list[Item] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(i.ok for i in self.items)

    def view(self) -> dict[str, Any]:
        return {"kind": self.kind, "model": self.model, "ok": self.ok, "items": [asdict(i) for i in self.items]}


class _Counting:
    """Adds up the tokens of the calls one item makes."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.name = getattr(inner, "name", "")
        self.model = getattr(inner, "model", None)
        self.usage = Usage()

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> Any:
        result = self.inner.complete(prompt, schema)
        self.usage.add(result.usage)
        return result


def _tokens(u: Usage) -> int:
    return int(u.input_tokens + u.output_tokens)


# ------------------------------------------------------------------ the items


def _reply(chat: ChatBackend, _: sqlite3.Connection, __: Path) -> str:
    text = chat.complete("Reply with the single word OK.").text
    if "ok" not in text.lower():
        raise AssertionError(f"expected OK, got: {text[:80]!r}")
    return text.strip()[:40]


def _json(chat: ChatBackend, _: sqlite3.Connection, __: Path) -> str:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer", "word"],
        "properties": {"answer": {"type": "integer"}, "word": {"type": "string"}},
    }
    data = chat.complete("What is 17 + 25? Put the number in answer and the word linja in word.", schema).data
    if not isinstance(data, dict) or data.get("answer") != 42 or str(data.get("word", "")).lower() != "linja":
        raise AssertionError(f"wrong answer: {json.dumps(data, ensure_ascii=False)[:120]}")
    return "42"


def _command(chat: ChatBackend, conn: sqlite3.Connection, _: Path) -> str:
    from linja import command

    req = command.parse(conn, "以后每节课 30 分钟吧", chat)
    keys = {(a.get("key"), str(a.get("value")).strip()) for a in req.adjust}
    if req.intent != "adjust" or ("lesson.minutes", "30") not in keys:
        raise AssertionError(f"read as {req.intent} {sorted(keys)}")
    return "adjust lesson.minutes = 30"


def _book() -> list[Any]:
    from linja.selfcourse.lessons import Material

    outline = [
        (1, "1 Threads", 3),
        (2, "1.1 Races", 3),
        (2, "1.2 Locks", 21),
        (1, "2 Memory", 41),
        (2, "2.1 Caches", 41),
    ]
    outline += [(2, "2.2 False sharing", 61)]
    return [Material("f1", 1, "Parallel Programming (a made-up book)", 80, [1.5] * 2 + [1.0] * 78, outline)]


def _lessons(chat: ChatBackend, _: sqlite3.Connection, __: Path) -> str:
    from linja.selfcourse import lessons

    got, problems, stages = lessons.ask_coach(chat, "Parallel programming", "OpenMP", [], _book(), 40, LANGUAGE)
    if problems or not got:
        raise AssertionError("; ".join(problems[:3]) or "no lessons")
    return f"{len(got)} lessons, {len(stages)} stages, minutes {[x.minutes for x in got]}"


def _questions(chat: ChatBackend, _: sqlite3.Connection, scratch: Path) -> str:
    from linja.learning.batches import valid_question
    from linja.roles import coach

    point = {
        "title": "Data race",
        "body": "A data race happens when two threads access the same memory location at the same time, at least "
        "one of them writes, and nothing orders the accesses. The result is undefined.",
        "count": 2,
    }
    questions, _ = coach.make_questions(chat, [point], [], LANGUAGE, None, "", "python, cpp")
    good = [q for q in questions if valid_question(q, scratch)[0]]
    if not good:
        raise AssertionError(f"{len(questions)} questions, none passed LINJA's check")
    return f"{len(good)} of {len(questions)} questions passed ({', '.join(sorted({q['kind'] for q in good}))})"


def _search(chat: ChatBackend, _: sqlite3.Connection, __: Path, can_search: bool = False) -> str:
    from linja.learning.external import FetchError, check_url
    from linja.selfcourse import collect

    found = collect.find(chat, {"name": "Computer vision"}, "Stanford CS231n course notes", "", LANGUAGE, can_search, 3)
    usable = []
    for link in found["links"]:
        try:
            usable.append(check_url(str(link.get("url", ""))))
        except FetchError:
            continue
    if not usable:
        raise AssertionError(f"no usable address ({found['note'][:100]})")
    return ("searched: " if can_search else "from memory: ") + ", ".join(usable[:3])


def _solver(backend: Any, _: sqlite3.Connection, scratch: Path) -> tuple[str, int]:
    work = Path(tempfile.mkdtemp(prefix="check-", dir=scratch))
    try:
        result = backend.run(
            work,
            "Create a file named hello.txt in the current directory whose whole content is: LINJA works\n"
            "Do nothing else. Then reply DONE.",
            SOLVER_TIMEOUT_S,
            work / ".log",
        )
        target = work / "hello.txt"
        if not target.is_file() or target.read_text(encoding="utf-8", errors="replace").strip() != "LINJA works":
            raise AssertionError(result.error or "hello.txt was not written as asked")
        return f"wrote the file in {result.elapsed_s:.0f} s", _tokens(result.usage)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ running


def run(
    conn: sqlite3.Connection,
    kind: str,
    chat: Callable[[bool], Any],
    solver: Callable[[], Any] | None,
    scratch: Path,
    can_search: bool,
    only: list[str] | None = None,
    model: str | None = None,
) -> Report:
    """``chat(search)``: the backend for chat items (with web search for the Searcher's item);
    ``solver()``: the backend that writes files, or None when this kind cannot."""
    report = Report(kind, model)
    scratch.mkdir(parents=True, exist_ok=True)
    for name in only or list(CHECKS):
        item = Item(name)
        started = time.monotonic()
        try:
            if name == "solver":
                if solver is None:
                    raise AssertionError("this AI cannot write files for the Solver")
                b = solver()
                item.detail, item.tokens = _solver(b, conn, scratch)
            else:
                b = _Counting(chat(name == "search"))
                fn = {"reply": _reply, "json": _json, "command": _command, "lessons": _lessons, "questions": _questions}
                if name == "search":
                    item.detail = _search(b, conn, scratch, can_search)
                else:
                    item.detail = fn[name](b, conn, scratch)
                item.tokens = _tokens(b.usage)
            item.ok = True
        except Exception as err:  # noqa: BLE001 - every item reports for itself; the next one still runs
            item.detail = f"{type(err).__name__}: {err}"[:400]
        item.seconds = round(time.monotonic() - started, 1)
        report.items.append(item)
    return report
