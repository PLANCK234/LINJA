"""SQLite storage (ARCHITECTURE §4). One file, schema versioned with PRAGMA user_version.

Only the entities M1 uses exist yet; Review and Submission arrive with M2/M4.
"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_V1 = """
CREATE TABLE course (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    name TEXT NOT NULL,
    code TEXT NOT NULL,
    term TEXT NOT NULL DEFAULT '',
    dir TEXT NOT NULL,
    context_hash TEXT,
    synced_at TEXT,
    UNIQUE (source, external_id)
);
CREATE TABLE assignment (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    description_html TEXT NOT NULL DEFAULT '',
    rubric_json TEXT,
    due_at TEXT,
    lock_at TEXT,
    unlock_at TEXT,
    submission_types TEXT NOT NULL DEFAULT '[]',
    allowed_attempts INTEGER,
    html_url TEXT,
    content_hash TEXT NOT NULL,
    state TEXT NOT NULL,
    dir TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (source, external_id)
);
CREATE TABLE run (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL REFERENCES assignment(id),
    status TEXT NOT NULL,
    step TEXT,
    category TEXT,
    pack_id TEXT,
    pack_version TEXT,
    backend TEXT,
    model TEXT,
    rounds INTEGER NOT NULL DEFAULT 0,
    usage_json TEXT,
    error TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE artifact (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL REFERENCES assignment(id),
    run_id INTEGER REFERENCES run(id),
    origin TEXT NOT NULL CHECK (origin IN ('ai', 'user', 'mixed')),
    version INTEGER NOT NULL,
    path TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    is_candidate INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (assignment_id, origin, version)
);
CREATE TABLE todo (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER REFERENCES assignment(id),
    run_id INTEGER REFERENCES run(id),
    kind TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('blocking', 'info')),
    body TEXT NOT NULL,
    excerpt TEXT,
    source_ref TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'superseded')),
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE TABLE event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    type TEXT NOT NULL,
    entity TEXT,
    entity_id INTEGER,
    payload TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_assignment_course ON assignment(course_id);
CREATE INDEX idx_todo_open ON todo(status, assignment_id);
"""

SCHEMA_V2 = """
CREATE TABLE review (
    id INTEGER PRIMARY KEY,
    artifact_id INTEGER REFERENCES artifact(id),
    run_id INTEGER NOT NULL REFERENCES run(id),
    round INTEGER NOT NULL,
    estimated_score TEXT NOT NULL DEFAULT '',
    needs_revision INTEGER NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    issues_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX idx_review_artifact ON review(artifact_id)
"""

SCHEMA_V3 = """
CREATE TABLE submission (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL REFERENCES assignment(id),
    artifact_id INTEGER NOT NULL REFERENCES artifact(id),
    trigger TEXT NOT NULL CHECK (trigger IN ('manual', 'on_done', 'before_deadline')),
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('PENDING', 'SUBMITTING', 'CONFIRMED', 'UNCONFIRMED', 'FAILED', 'UNSUPPORTED')
    ),
    receipt_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_submission_key ON submission(idempotency_key);
CREATE TABLE job_mark (
    key TEXT PRIMARY KEY,
    fired_at TEXT NOT NULL
);
CREATE TABLE fallback_policy (
    scope TEXT NOT NULL CHECK (scope IN ('course', 'assignment')),
    scope_id INTEGER NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('off', 'on_done', 'before_deadline')),
    minutes INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (scope, scope_id)
)
"""

# v4: reviews may belong to a user version with no Run (ARCHITECTURE §10), so run_id
# becomes nullable; review requests are queued for the background executor.
SCHEMA_V4 = """
CREATE TABLE review_new (
    id INTEGER PRIMARY KEY,
    artifact_id INTEGER REFERENCES artifact(id),
    run_id INTEGER REFERENCES run(id),
    round INTEGER NOT NULL,
    estimated_score TEXT NOT NULL DEFAULT '',
    needs_revision INTEGER NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    issues_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
INSERT INTO review_new (id, artifact_id, run_id, round, estimated_score, needs_revision, summary, issues_json,
    created_at)
    SELECT id, artifact_id, run_id, round, estimated_score, needs_revision, summary, issues_json, created_at
    FROM review;
DROP TABLE review;
ALTER TABLE review_new RENAME TO review;
CREATE INDEX idx_review_artifact ON review(artifact_id);
CREATE TABLE review_request (
    id INTEGER PRIMARY KEY,
    artifact_id INTEGER NOT NULL REFERENCES artifact(id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'done', 'failed')),
    error TEXT,
    requested_at TEXT NOT NULL,
    finished_at TEXT
)
"""

MIGRATIONS: list[str] = [SCHEMA_V1, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4]


def utcnow() -> str:
    """All stored times are UTC ISO-8601 with a Z suffix (AGENTS.md code rules)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    # autocommit; explicit transactions where needed. The busy timeout lets the server's
    # threads (API, executor, scheduler) wait for each other's writes instead of failing.
    # check_same_thread=False: FastAPI may open a per-request connection in one worker
    # thread and close it in another (found in the live shell, M5). Connections are
    # never shared between concurrent users; each request and worker opens its own.
    conn = sqlite3.connect(path, isolation_level=None, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _ensure_wal(conn)
    migrate(conn)
    return conn


def _ensure_wal(conn: sqlite3.Connection, attempts: int = 50) -> None:
    """WAL is persistent once set. Switching needs exclusive access and fails at once
    (it ignores the busy timeout) while another connection is busy, so it is retried
    briefly; this only happens when a fresh database is opened concurrently."""
    for _ in range(attempts):
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as err:
            if "locked" not in str(err):
                raise
            time.sleep(0.05)
    raise sqlite3.OperationalError("could not switch the database to WAL mode: still locked")


def migrate(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > len(MIGRATIONS):
        raise RuntimeError(
            f"database schema v{current} is newer than this LINJA (v{len(MIGRATIONS)}); upgrade LINJA first"
        )
    for version in range(current, len(MIGRATIONS)):
        # executescript() would COMMIT implicitly; running statements one by one keeps
        # the whole migration inside a single transaction. BEGIN IMMEDIATE takes the
        # write lock up front, and the version is re-read under it: several threads or
        # processes opening a fresh database at once must not all migrate (found live, M3).
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("PRAGMA user_version").fetchone()[0] > version:
            conn.execute("COMMIT")
            continue
        try:
            for statement in MIGRATIONS[version].split(";"):
                if statement.strip():
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version + 1}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def record_event(
    conn: sqlite3.Connection, type_: str, entity: str | None = None, entity_id: int | None = None, **payload: Any
) -> int:
    """Append-only log (ARCHITECTURE §4). Callers must never put secrets in payload."""
    cur = conn.execute(
        "INSERT INTO event (at, type, entity, entity_id, payload) VALUES (?, ?, ?, ?, ?)",
        (utcnow(), type_, entity, entity_id, json.dumps(payload, ensure_ascii=False, default=str)),
    )
    return int(cur.lastrowid or 0)
