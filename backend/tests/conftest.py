"""Shared fakes. No test touches real Canvas, a real AI service or the real keychain."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import keyring
import pytest
from fastapi.testclient import TestClient
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError, PasswordSetError

from linja import i18n, services
from linja.api.app import create_app
from linja.backends import ChatResult, SolverResult, Usage
from linja.core import db
from linja.settings import config as cfgmod

FIXTURES = Path(__file__).parent / "fixtures"


class LimitedMemoryKeyring(KeyringBackend):
    """In-memory keychain with the Windows Credential Manager size limit measured in M1."""

    priority = 1  # type: ignore[assignment]
    LIMIT = 1280

    def __init__(self) -> None:
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        if len(password) > self.LIMIT:
            raise PasswordSetError("value too long")
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.store:
            raise PasswordDeleteError("not found")
        del self.store[(service, username)]


@pytest.fixture
def fake_keyring() -> Iterator[LimitedMemoryKeyring]:
    previous = keyring.get_keyring()
    kr = LimitedMemoryKeyring()
    keyring.set_keyring(kr)
    yield kr
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def _isolate_user_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may touch the real user's home or data directory: the default
    workspace is ``~/LINJA`` and the default data dir lives under the profile."""
    fake = tmp_path / "user"
    fake.mkdir()
    for var in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(var, str(fake))
    monkeypatch.setenv("LINJA_HOME", str(fake / "linja-home"))
    monkeypatch.setenv("LINJA_DESKTOP_DIR", "-")  # nor put a shortcut on the real desktop


@pytest.fixture(autouse=True)
def _chinese(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Most tests were written against the Chinese copy; test_language.py covers the
    English default."""
    monkeypatch.setattr(cfgmod, "DEFAULT_LANGUAGE", "zh")
    i18n.set_language("zh")
    i18n.set_default_language("zh")
    yield
    i18n.set_language("zh")
    i18n.set_default_language("zh")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LINJA_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    c = db.connect(tmp_path / "test.db")
    yield c
    c.close()


@pytest.fixture
def packs_dir() -> Path:
    return FIXTURES / "packs"


def make_course(conn: sqlite3.Connection, root: Path, ext: str = "11") -> sqlite3.Row:
    cdir = root / "term" / f"CS101-{ext}"
    conn.execute(
        "INSERT INTO course (source, external_id, name, code, term, dir) VALUES ('canvas', ?, 'Intro', 'CS101', 'T', ?)",
        (ext, str(cdir)),
    )
    return conn.execute("SELECT * FROM course WHERE external_id = ?", (ext,)).fetchone()


def make_assignment(
    conn: sqlite3.Connection, course: sqlite3.Row, state: str = "AWAITING_GO", ext: str = "501", text: str = ""
) -> int:
    adir = Path(course["dir"]) / f"hw-{ext}"
    for sub in ("source", "ai", "mine", "learn", "submit", ".linja"):
        (adir / sub).mkdir(parents=True, exist_ok=True)
    (adir / "source" / "assignment.md").write_text(text or "# HW\n\nWrite a short essay on sorting.", "utf-8")
    cur = conn.execute(
        "INSERT INTO assignment (course_id, source, external_id, title, content_hash, state, dir, discovered_at, "
        "updated_at, submission_types) VALUES (?, 'canvas', ?, 'HW', 'h', ?, ?, 'now', 'now', '[\"online_upload\"]')",
        (course["id"], ext, state, str(adir)),
    )
    return int(cur.lastrowid or 0)


class FakeChat:
    """Main's backend. ``analysis`` overrides fields of a default analysis."""

    name = "fake"
    model = None

    def __init__(
        self,
        analysis: dict[str, Any] | None = None,
        fail: int = 0,
        distill_text: str = "# Notes",
    ) -> None:
        self.analysis = {
            "category": "general",
            "summary": "An essay.",
            "deliverables": ["essay.md"],
            "can_start": True,
            "cannot_start_reason": "",
            "human_only": [],
            "ai_policy_excerpts": [],
            "rubric_excerpts": [],
            "extra_instructions": "Keep it under 500 words.",
            "referenced_files": [],
            "relevant_materials": [],
            "report": "",
            "ai_statement": {"required": False, "sample": ""},
            **(analysis or {}),
        }
        self.fail = fail
        self.distill_text = distill_text
        self.prompts: list[str] = []
        self.file_prompts: list[str] = []
        self.files_reply: dict[str, Any] = {"files": [], "missing": []}
        # Main's decisions at each step (REQUIREMENTS §4.12.0); empty: take LINJA's default.
        self.decisions: list[dict[str, Any]] = []
        # Solver chat replies (REQUIREMENTS §4.12): what the fake Solver answers next.
        self.chat_reply: dict[str, Any] = {
            "reply": "Noted.",
            "continue_now": False,
            "resolved_todos": [],
            "solver_instructions": "",
        }

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> ChatResult:
        from linja.backends import BackendError

        if schema is not None and {"files", "missing"} <= set(schema.get("properties", {})):
            # Finding the assignment's files (assignment_files.py): kept apart from the other calls.
            self.file_prompts.append(prompt)
            return ChatResult(json.dumps(self.files_reply), self.files_reply, Usage(1, 0, 1, 0))
        self.prompts.append(prompt)
        if self.fail > 0:
            self.fail -= 1
            raise BackendError("fake failure")
        if schema is not None and "items" in schema.get("properties", {}) and "Sort a course" in prompt:
            import re

            items = re.findall(r"### Item (\S+)\n\nname: ([^\n]*)\nlocation: ([^\n]*)", prompt)
            from tests.test_library import fake_main_classify

            got = fake_main_classify([{"key": k, "name": n, "location": loc} for k, n, loc in items])
            reply = {"items": [{"key": k, "category": c} for k, c in got.items()]}
            return ChatResult(json.dumps(reply), reply, Usage(1, 0, 1, 0))
        if schema is not None and "action" in schema.get("properties", {}):
            import re

            node = re.search(r"Step: (\w+)", prompt)
            default = re.search(r"LINJA's default: (\w+)", prompt)
            reply = (self.decisions.pop(0) if self.decisions else None) or {
                "action": default.group(1) if default else "",
                "report": f"Main on {node.group(1) if node else '?'}: {default.group(1) if default else ''}",
                "solver_instructions": "",
                "resolved_todos": [],
            }
            return ChatResult(json.dumps(reply), reply, Usage(2, 0, 1, 0))
        if schema is not None and "continue_now" in schema.get("properties", {}):
            return ChatResult(json.dumps(self.chat_reply), self.chat_reply, Usage(2, 0, 1, 0))
        if schema is not None:
            return ChatResult(json.dumps(self.analysis), self.analysis, Usage(10, 0, 5, 0))
        return ChatResult(self.distill_text, None, Usage(3, 0, 2, 0))


class FakeSolver:
    """Writes ``files`` into out/ and ``status`` as status.json, like a CLI agent."""

    name = "fake"
    model = None

    def __init__(
        self,
        status: dict[str, Any] | None,
        files: dict[str, str] | None = None,
        exit_code: int = 0,
        timed_out: bool = False,
    ) -> None:
        self.status = status
        self.files = files or {}
        self.exit_code = exit_code
        self.timed_out = timed_out
        self.prompts: list[str] = []
        self.seen_source: list[str] = []

    def run(self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Any = None) -> SolverResult:
        self.prompts.append(prompt)
        self.seen_source = sorted(p.name for p in (workdir / "source").iterdir())
        if on_activity is not None:  # what a CLI agent's event stream would show (ARCHITECTURE §8)
            on_activity("note", "Reading the assignment first.")
            on_activity("command", "python check.py")
        for rel, content in self.files.items():
            p = workdir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        if self.status is not None:
            (workdir / "status.json").write_text(json.dumps(self.status), encoding="utf-8")
        return SolverResult(None if self.timed_out else self.exit_code, self.timed_out, 1.0, Usage(100, 50, 20, 5))


# ------------------------------------------------- API / service fixtures

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}
DONE_STATUS = {
    "status": "DONE",
    "summary": "ok",
    "deliverables": [{"path": "out/a.md"}],
    "verification": [],
    "unfinished": [],
    "needs_user": [],
}


class FakeBackend:
    """One object serving as ChatBackend and SolverBackend, like CodexBackend."""

    name = "fake"
    model = None

    def __init__(self) -> None:
        self.chat = FakeChat()
        self.solver = FakeSolver(DONE_STATUS, {"out/a.md": "answer"})

    def complete(self, prompt: str, schema: dict[str, Any] | None = None) -> Any:
        return self.chat.complete(prompt, schema)

    def run(self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Any = None) -> Any:
        return self.solver.run(workdir, prompt, timeout_s, log_dir, on_activity)


@pytest.fixture
def ctx(home: Path, tmp_path: Path) -> services.Context:
    cfg = cfgmod.Config(workspace=str(tmp_path / "ws"), packs_dir=str(FIXTURES / "packs"))
    cfg.learning.auto = False  # learning tests switch it on; elsewhere it would add executor work
    cfg.translate_ahead = False  # likewise for translating briefs ahead of time
    cfgmod.save(cfg)
    backend = FakeBackend()
    from tests.test_sync import FakeClient  # imported lazily: a test module, not a library

    canvas = FakeClient()
    c = services.Context(
        data_dir=home,
        backend_factory=lambda cfg, scratch: backend,
        canvas_factory=lambda cfg: canvas if cfg.canvas.base_url else None,
        run_inline=True,
    )
    c.extra["backend"] = backend
    return c


@pytest.fixture
def client(ctx: services.Context) -> TestClient:
    return TestClient(create_app(ctx, TOKEN, run_workers=False))
