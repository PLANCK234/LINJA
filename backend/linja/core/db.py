"""SQLite storage (ARCHITECTURE §4). One file, schema versioned with PRAGMA user_version.

Only the entities M1 uses exist yet; Review and Submission arrive with M2/M4.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from linja.core import petctx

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

# v5: course library (REQUIREMENTS §4.9) and learning (§4.10, ARCHITECTURE §4, §7).
SCHEMA_V5 = """
CREATE TABLE course_file (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    kind TEXT NOT NULL CHECK (kind IN ('file', 'page', 'announcement', 'syllabus', 'front_page', 'assignment_file')),
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    classified_by TEXT NOT NULL CHECK (classified_by IN ('rule', 'main', 'pending')),
    location TEXT NOT NULL DEFAULT '',
    path TEXT,
    size INTEGER,
    content_type TEXT NOT NULL DEFAULT '',
    remote_updated_at TEXT,
    content_hash TEXT,
    skipped_reason TEXT,
    text_chars INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    learned_hash TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (course_id, kind, external_id)
);
CREATE TABLE learning_batch (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    reason TEXT NOT NULL CHECK (reason IN ('materials_changed', 'assignment_distilled', 'user')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'done', 'partial', 'failed')),
    files_json TEXT NOT NULL DEFAULT '[]',
    points_added INTEGER NOT NULL DEFAULT 0,
    questions_added INTEGER NOT NULL DEFAULT 0,
    usage_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE knowledge_point (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    chapter TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    importance INTEGER NOT NULL DEFAULT 2 CHECK (importance BETWEEN 1 AND 3),
    source_file_id INTEGER REFERENCES course_file(id),
    source_hint TEXT NOT NULL DEFAULT '',
    batch_id INTEGER REFERENCES learning_batch(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (course_id, title)
);
CREATE TABLE question (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    knowledge_point_id INTEGER REFERENCES knowledge_point(id),
    kind TEXT NOT NULL CHECK (kind IN ('choice', 'true_false', 'fill', 'calculation', 'short_answer')),
    stem TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    answer TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    difficulty INTEGER NOT NULL DEFAULT 2 CHECK (difficulty BETWEEN 1 AND 3),
    source_hint TEXT NOT NULL DEFAULT '',
    batch_id INTEGER REFERENCES learning_batch(id),
    retired INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_question_course ON question(course_id);
CREATE TABLE practice (
    id INTEGER PRIMARY KEY,
    course_id INTEGER REFERENCES course(id),
    kind TEXT NOT NULL CHECK (kind IN ('daily', 'chapter', 'mock')),
    title TEXT NOT NULL DEFAULT '',
    question_ids_json TEXT NOT NULL,
    time_limit_min INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    score REAL
);
CREATE TABLE attempt (
    id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES question(id),
    practice_id INTEGER REFERENCES practice(id),
    answer TEXT NOT NULL,
    graded_by TEXT NOT NULL CHECK (graded_by IN ('program', 'coach', 'pending')),
    score REAL,
    correct INTEGER,
    feedback TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (question_id, practice_id)
);
CREATE TABLE review_item (
    question_id INTEGER PRIMARY KEY REFERENCES question(id),
    stage INTEGER NOT NULL DEFAULT 0,
    due_at TEXT NOT NULL,
    streak INTEGER NOT NULL DEFAULT 0,
    graduated INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
)
"""

# v6: the student's conversation with the Solver (REQUIREMENTS §4.12).
SCHEMA_V6 = """
CREATE TABLE chat_message (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL REFERENCES assignment(id),
    speaker TEXT NOT NULL CHECK (speaker IN ('user', 'solver')),
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'done' CHECK (status IN ('pending', 'done', 'failed')),
    run_id INTEGER REFERENCES run(id),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_chat_assignment ON chat_message(assignment_id)
"""

# v7: Main reports runs, errors and its recoveries in the chat (REQUIREMENTS §4.12).
SCHEMA_V7 = """
CREATE TABLE chat_message_new (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL REFERENCES assignment(id),
    speaker TEXT NOT NULL CHECK (speaker IN ('user', 'solver', 'main')),
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'done' CHECK (status IN ('pending', 'done', 'failed')),
    run_id INTEGER REFERENCES run(id),
    created_at TEXT NOT NULL
);
INSERT INTO chat_message_new SELECT id, assignment_id, speaker, body, status, run_id, created_at FROM chat_message;
DROP TABLE chat_message;
ALTER TABLE chat_message_new RENAME TO chat_message;
CREATE INDEX idx_chat_assignment ON chat_message(assignment_id)
"""

# v8: Main's instructions to the Solver are chat messages of their own kind.
SCHEMA_V8 = """
ALTER TABLE chat_message ADD COLUMN kind TEXT NOT NULL DEFAULT 'message'
"""

# v9 (REQUIREMENTS §4.10, 2026-11-19): code questions, mistake causes, weekly packs,
# exams, public-course supplements and the course chat. question and practice are
# rebuilt because their CHECK lists grow; migrate() runs with foreign keys off for that.
SCHEMA_V9 = """
ALTER TABLE course ADD COLUMN start_at TEXT;
ALTER TABLE knowledge_point ADD COLUMN origin TEXT NOT NULL DEFAULT 'course';
CREATE TABLE question_new (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    knowledge_point_id INTEGER REFERENCES knowledge_point(id),
    kind TEXT NOT NULL CHECK (kind IN ('choice', 'true_false', 'fill', 'calculation', 'short_answer', 'code')),
    stem TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    answer TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    difficulty INTEGER NOT NULL DEFAULT 2 CHECK (difficulty BETWEEN 1 AND 3),
    source_hint TEXT NOT NULL DEFAULT '',
    batch_id INTEGER REFERENCES learning_batch(id),
    retired INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    extra_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL DEFAULT 'course'
);
INSERT INTO question_new (id, course_id, knowledge_point_id, kind, stem, options_json, answer, explanation,
    difficulty, source_hint, batch_id, retired, created_at)
    SELECT id, course_id, knowledge_point_id, kind, stem, options_json, answer, explanation, difficulty,
    source_hint, batch_id, retired, created_at FROM question;
DROP TABLE question;
ALTER TABLE question_new RENAME TO question;
CREATE INDEX idx_question_course ON question(course_id);
CREATE TABLE practice_new (
    id INTEGER PRIMARY KEY,
    course_id INTEGER REFERENCES course(id),
    kind TEXT NOT NULL CHECK (kind IN ('daily', 'chapter', 'mock', 'weekly', 'exam')),
    title TEXT NOT NULL DEFAULT '',
    question_ids_json TEXT NOT NULL,
    time_limit_min INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    score REAL
);
INSERT INTO practice_new SELECT id, course_id, kind, title, question_ids_json, time_limit_min, started_at,
    finished_at, score FROM practice;
DROP TABLE practice;
ALTER TABLE practice_new RENAME TO practice;
ALTER TABLE attempt ADD COLUMN seconds INTEGER;
ALTER TABLE attempt ADD COLUMN error_type TEXT;
ALTER TABLE attempt ADD COLUMN analysis TEXT NOT NULL DEFAULT '';
ALTER TABLE attempt ADD COLUMN coach_status TEXT NOT NULL DEFAULT 'none';
ALTER TABLE attempt ADD COLUMN run_json TEXT;
UPDATE attempt SET coach_status = 'failed' WHERE graded_by = 'pending';
ALTER TABLE review_item ADD COLUMN cause TEXT NOT NULL DEFAULT 'misconception';
ALTER TABLE review_item ADD COLUMN analysis TEXT NOT NULL DEFAULT '';
ALTER TABLE learning_batch ADD COLUMN focus TEXT NOT NULL DEFAULT '';
ALTER TABLE learning_batch ADD COLUMN plan_json TEXT;
CREATE TABLE weekly_pack (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    week_start TEXT NOT NULL,
    week_no INTEGER,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'done', 'failed', 'skipped')),
    path TEXT,
    practice_id INTEGER REFERENCES practice(id),
    new_points INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    UNIQUE (course_id, week_start)
);
CREATE TABLE course_exam (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    title TEXT NOT NULL,
    at TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('main', 'user')),
    dismissed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (course_id, title, at)
);
CREATE TABLE external_source (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    course_name TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('fetched', 'failed')),
    error TEXT,
    text_chars INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT,
    learned_hash TEXT,
    fetched_at TEXT NOT NULL,
    UNIQUE (course_id, url)
);
CREATE TABLE course_chat (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    speaker TEXT NOT NULL CHECK (speaker IN ('user', 'coach', 'main')),
    kind TEXT NOT NULL DEFAULT 'message',
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'done' CHECK (status IN ('pending', 'done', 'failed')),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_course_chat ON course_chat(course_id)
"""

# v10: the course list (DESIGN 课程列表的交互, 2026-11-21): current or past term, hidden, added back
# from history, and the student's own order.
SCHEMA_V10 = """
ALTER TABLE course ADD COLUMN current INTEGER NOT NULL DEFAULT 1;
ALTER TABLE course ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
ALTER TABLE course ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0;
ALTER TABLE course ADD COLUMN sort_order INTEGER
"""

# Learning units (REQUIREMENTS §4.10.0, 2026-11-23): Main proposes, the student edits; a
# file's category the student chose is never overwritten.
SCHEMA_V11 = """
ALTER TABLE course_file ADD COLUMN user_category INTEGER NOT NULL DEFAULT 0;
CREATE TABLE learning_unit (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    title TEXT NOT NULL,
    position INTEGER NOT NULL,
    user_edited INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX learning_unit_course ON learning_unit(course_id, position);
CREATE TABLE unit_part (
    id INTEGER PRIMARY KEY,
    unit_id INTEGER NOT NULL REFERENCES learning_unit(id) ON DELETE CASCADE,
    course_file_id INTEGER NOT NULL REFERENCES course_file(id),
    page_from INTEGER,
    page_to INTEGER,
    position INTEGER NOT NULL
);
CREATE INDEX unit_part_unit ON unit_part(unit_id, position)
"""

# The prompt compiler (ARCHITECTURE 9.1, 2026-11-23): a course's subject, Main's order of its
# material, and the Coach's lab descriptions.
SCHEMA_V12 = """
ALTER TABLE course ADD COLUMN subject TEXT;
ALTER TABLE course ADD COLUMN subject_secondary TEXT NOT NULL DEFAULT '[]';
ALTER TABLE course ADD COLUMN subject_by TEXT;
ALTER TABLE course_file ADD COLUMN material_role TEXT;
ALTER TABLE course_file ADD COLUMN lecture_no INTEGER;
ALTER TABLE course_file ADD COLUMN learn_order INTEGER;
CREATE TABLE lab_brief (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    folder TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (course_id, folder)
)
"""

# Translations of learning content, made ahead of time (ARCHITECTURE 9.2, 2026-11-23). The
# original stays what is answered and graded; a row belongs to one version of it.
SCHEMA_V13 = """
CREATE TABLE translation (
    entity TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    lang TEXT NOT NULL CHECK (lang IN ('en', 'zh')),
    source_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('done', 'failed')),
    data_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (entity, entity_id, lang)
)
"""

SCHEMA_V14 = """
CREATE TABLE mistake_detail (
    question_id INTEGER PRIMARY KEY REFERENCES question(id),
    manual INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('pending', 'done', 'failed')),
    summary TEXT NOT NULL DEFAULT '',
    lesson TEXT NOT NULL DEFAULT '',
    variants_json TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
)
"""

# What each AI call used, and the GPT plan's own limit readings (ARCHITECTURE 8.1, 2026-11-24).
# No prompts, no answers, nothing that names the account.
SCHEMA_V15 = """
CREATE TABLE llm_call (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    role TEXT NOT NULL,
    kind TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens INTEGER NOT NULL DEFAULT 0,
    seconds REAL NOT NULL DEFAULT 0,
    ok INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX llm_call_at ON llm_call(at);
CREATE TABLE quota_reading (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT '',
    primary_pct REAL,
    primary_mins INTEGER,
    primary_resets INTEGER,
    secondary_pct REAL,
    secondary_mins INTEGER,
    secondary_resets INTEGER
)
"""

SCHEMA_V16 = """
CREATE TABLE pet_growth (
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('study', 'review', 'interaction', 'skill')),
    at TEXT NOT NULL,
    item TEXT NOT NULL,
    affinity INTEGER NOT NULL DEFAULT 0,
    effort INTEGER NOT NULL DEFAULT 0,
    spent INTEGER NOT NULL DEFAULT 0,
    attempt_id INTEGER UNIQUE
);
CREATE INDEX pet_growth_kind_at ON pet_growth(kind, at)
"""


# v17: raising the pet (ARCHITECTURE §13.1): the ledger of v16 with experience and stars, her
# state, things, the spirits, challenges and the motions seen.
SCHEMA_V17 = """
CREATE TABLE pet_ledger (
    key TEXT PRIMARY KEY,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    item TEXT NOT NULL DEFAULT '',
    xp INTEGER NOT NULL DEFAULT 0,
    bond INTEGER NOT NULL DEFAULT 0,
    stars INTEGER NOT NULL DEFAULT 0,
    attr TEXT NOT NULL DEFAULT '',
    attempt_id INTEGER UNIQUE
);
CREATE INDEX pet_ledger_kind_at ON pet_ledger(kind, at);
INSERT INTO pet_ledger (key, at, kind, item, xp, bond, attempt_id)
    SELECT key, at, kind, item, CASE WHEN kind IN ('study', 'review') THEN affinity * 4 ELSE 0 END, affinity, attempt_id
    FROM pet_growth WHERE kind != 'skill';
DROP TABLE pet_growth;
CREATE TABLE pet_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE pet_item (item TEXT PRIMARY KEY, n INTEGER NOT NULL DEFAULT 0);
CREATE TABLE pet_motion (id TEXT PRIMARY KEY, first_at TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 1);
CREATE TABLE pet_spirit (
    point_id INTEGER PRIMARY KEY REFERENCES knowledge_point(id) ON DELETE CASCADE,
    met_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    wins INTEGER NOT NULL DEFAULT 0,
    befriended_at TEXT,
    mastered_at TEXT
);
CREATE TABLE pet_battle (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL,
    point_id INTEGER NOT NULL,
    practice_id INTEGER NOT NULL,
    questions_json TEXT NOT NULL,
    step INTEGER NOT NULL,
    hearts INTEGER NOT NULL,
    foe INTEGER NOT NULL,
    foe_full INTEGER NOT NULL,
    combo INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT
)
"""

# v18: spirits no longer belong to a knowledge point: 64 kinds, the same for every student,
# found anywhere (REQUIREMENTS 知灵). Friends made under v17 stay friends.
SCHEMA_V18 = """
CREATE TABLE pet_spirit_new (
    species INTEGER PRIMARY KEY,
    look INTEGER NOT NULL,
    met_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    wins INTEGER NOT NULL DEFAULT 0,
    befriended_at TEXT,
    mastered_at TEXT
);
INSERT OR IGNORE INTO pet_spirit_new (species, look, met_at, last_at, wins, befriended_at, mastered_at)
    SELECT point_id % 64 + 1, point_id, met_at, last_at, wins, befriended_at, mastered_at
    FROM pet_spirit ORDER BY mastered_at IS NULL, befriended_at IS NULL, met_at;
DROP TABLE pet_spirit;
ALTER TABLE pet_spirit_new RENAME TO pet_spirit;
UPDATE pet_ledger SET item = CAST(CAST(item AS INTEGER) % 64 + 1 AS TEXT) WHERE kind IN ('friend', 'master');
DELETE FROM pet_state WHERE key = 'follow';
DROP TABLE pet_battle;
CREATE TABLE pet_battle (
    id INTEGER PRIMARY KEY,
    species INTEGER NOT NULL,
    course_id INTEGER,
    practice_id INTEGER,
    questions_json TEXT NOT NULL DEFAULT '[]',
    step INTEGER NOT NULL,
    hearts INTEGER NOT NULL,
    foe INTEGER NOT NULL,
    foe_full INTEGER NOT NULL,
    combo INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT
)
"""

# v19: five pets, each growing by itself (ARCHITECTURE §13.1 五只桌宠); what there was is 莓莓's.
SCHEMA_V19 = """
CREATE TABLE pet_ledger_new (
    pet TEXT NOT NULL DEFAULT 'berry',
    key TEXT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    item TEXT NOT NULL DEFAULT '',
    xp INTEGER NOT NULL DEFAULT 0,
    bond INTEGER NOT NULL DEFAULT 0,
    stars INTEGER NOT NULL DEFAULT 0,
    attr TEXT NOT NULL DEFAULT '',
    attempt_id INTEGER UNIQUE,
    PRIMARY KEY (pet, key)
);
INSERT INTO pet_ledger_new (key, at, kind, item, xp, bond, stars, attr, attempt_id)
    SELECT key, at, kind, item, xp, bond, stars, attr, attempt_id FROM pet_ledger;
DROP TABLE pet_ledger;
ALTER TABLE pet_ledger_new RENAME TO pet_ledger;
CREATE INDEX pet_ledger_kind_at ON pet_ledger(pet, kind, at);
CREATE TABLE pet_item_new (pet TEXT NOT NULL DEFAULT 'berry', item TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pet, item));
INSERT INTO pet_item_new (item, n) SELECT item, n FROM pet_item;
DROP TABLE pet_item;
ALTER TABLE pet_item_new RENAME TO pet_item;
CREATE TABLE pet_motion_new (pet TEXT NOT NULL DEFAULT 'berry', id TEXT NOT NULL, first_at TEXT NOT NULL,
    n INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (pet, id));
INSERT INTO pet_motion_new (id, first_at, n) SELECT id, first_at, n FROM pet_motion;
DROP TABLE pet_motion;
ALTER TABLE pet_motion_new RENAME TO pet_motion;
ALTER TABLE pet_battle ADD COLUMN pet TEXT NOT NULL DEFAULT 'berry';
UPDATE pet_state SET key = 'berry:' || key WHERE key NOT IN ('seed', 'active');
CREATE TABLE pet_chat (
    id INTEGER PRIMARY KEY,
    pet TEXT NOT NULL,
    speaker TEXT NOT NULL CHECK (speaker IN ('user', 'pet')),
    kind TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'remark')),
    body TEXT NOT NULL DEFAULT '',
    motion TEXT NOT NULL DEFAULT '',
    page TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'done' CHECK (status IN ('pending', 'done', 'failed', 'ready', 'used')),
    created_at TEXT NOT NULL
);
CREATE INDEX pet_chat_pet ON pet_chat(pet, id)
"""

# v20: courses of one's own, lessons, skipped points, collected material, the rules Main tunes
# (REQUIREMENTS §4.15, §4.10.2, §4.1; ARCHITECTURE §4, §7). A skipped point's questions are
# retired = 2, so every query for active questions (retired = 0) leaves them out.
SCHEMA_V20 = """
ALTER TABLE learning_unit ADD COLUMN minutes INTEGER;
ALTER TABLE learning_unit ADD COLUMN goals TEXT NOT NULL DEFAULT '[]';
ALTER TABLE learning_unit ADD COLUMN stage INTEGER;
ALTER TABLE learning_unit ADD COLUMN stage_title TEXT NOT NULL DEFAULT '';
ALTER TABLE learning_unit ADD COLUMN brief TEXT NOT NULL DEFAULT '';
ALTER TABLE learning_unit ADD COLUMN planned_by TEXT NOT NULL DEFAULT 'rules';
ALTER TABLE learning_unit ADD COLUMN done_at TEXT;
ALTER TABLE learning_unit ADD COLUMN learned INTEGER NOT NULL DEFAULT 0;
ALTER TABLE course ADD COLUMN goal TEXT NOT NULL DEFAULT '';
ALTER TABLE course ADD COLUMN folder TEXT;
CREATE TABLE course_plan (
    course_id INTEGER PRIMARY KEY REFERENCES course(id),
    plan TEXT NOT NULL DEFAULT '{}',
    talk TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'asking' CHECK (status IN ('asking', 'planned', 'failed')),
    updated_at TEXT NOT NULL
);
CREATE TABLE point_skip (
    knowledge_point_id INTEGER PRIMARY KEY REFERENCES knowledge_point(id) ON DELETE CASCADE,
    reason TEXT NOT NULL CHECK (reason IN ('known', 'unimportant', 'outdated')),
    created_at TEXT NOT NULL
);
CREATE TABLE collected (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'page',
    lecture INTEGER,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'saved', 'failed')),
    reason TEXT NOT NULL DEFAULT '',
    path TEXT,
    content_hash TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (course_id, url)
);
CREATE TABLE param (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    set_by TEXT NOT NULL CHECK (set_by IN ('main', 'user')),
    why TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE param_change (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL,
    old TEXT,
    new TEXT NOT NULL,
    set_by TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '',
    undone INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
)
"""

# v21: before 2026-11-26 every pet was open; the ones with progress stay open. Decided once, here:
# later, the pet window greeting the default pet must not count as having chosen it.
# Some v20 builds already saved the user's choices; those take precedence over inferred progress.
SCHEMA_V21 = """
INSERT OR IGNORE INTO pet_state (key, value)
    SELECT 'unlocked', json_group_array(pet) FROM (SELECT DISTINCT pet FROM pet_ledger ORDER BY pet)
    HAVING COUNT(*) > 0
"""

# REQUIREMENTS §4.6.1 (owner, 2026-11-27): the student's own submission as Canvas reports it, and
# assignments the student chose not to see.
SCHEMA_V22 = """
ALTER TABLE assignment ADD COLUMN submission_state TEXT;
ALTER TABLE assignment ADD COLUMN submitted_at TEXT;
ALTER TABLE assignment ADD COLUMN missing INTEGER NOT NULL DEFAULT 0;
ALTER TABLE assignment ADD COLUMN excused INTEGER NOT NULL DEFAULT 0;
ALTER TABLE assignment ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
"""

# REQUIREMENTS §4.10 先问整理哪些课 (owner, 2026-11-27): NULL not asked yet, 1 organise, 0 not. Courses
# of one's own are organised; every Canvas course is asked about, also one organised before (its
# knowledge stays either way). §4.6.2: Main's sorting of
# each Canvas entry (assignment_sort.py) and the content it was made for.
SCHEMA_V23 = """
ALTER TABLE assignment ADD COLUMN sort_json TEXT;
ALTER TABLE assignment ADD COLUMN sort_hash TEXT;
ALTER TABLE course ADD COLUMN learn INTEGER;
UPDATE course SET learn = 1 WHERE source = 'self';
"""

# REQUIREMENTS §4.15 分轻重 (owner, 2026-11-28): a lesson's weight for the course's goal (core,
# normal, minor) and when the student opened a minor one, which brings it into the path.
SCHEMA_V24 = """
ALTER TABLE learning_unit ADD COLUMN weight TEXT NOT NULL DEFAULT 'normal';
ALTER TABLE learning_unit ADD COLUMN chosen_at TEXT;
"""

# REQUIREMENTS §4.15 先有索引、学什么拆什么 (owner, 2026-11-28): what of a course of one's own is to be
# learned (cut_at: when that part was cut into lessons; NULL, not yet) and the course's own requirements.
SCHEMA_V25 = """
CREATE TABLE course_scope (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    course_file_id INTEGER NOT NULL REFERENCES course_file(id),
    page_from INTEGER NOT NULL,
    page_to INTEGER NOT NULL,
    depth TEXT NOT NULL DEFAULT 'normal',
    chosen_by TEXT NOT NULL,
    cut_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX course_scope_course ON course_scope(course_id);
ALTER TABLE course ADD COLUMN study_json TEXT NOT NULL DEFAULT '{}';
"""

# REQUIREMENTS §4.10 直接看答案, 让 Coach 讲详细 (owner, 2026-11-28): answers looked at in a practice,
# the student's own verdict after looking (attempt.revealed), and the Coach's detailed explanations.
SCHEMA_V26 = """
CREATE TABLE practice_peek (
    practice_id INTEGER NOT NULL REFERENCES practice(id),
    question_id INTEGER NOT NULL REFERENCES question(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (practice_id, question_id)
);
ALTER TABLE attempt ADD COLUMN revealed INTEGER NOT NULL DEFAULT 0;
CREATE TABLE question_explain (
    question_id INTEGER PRIMARY KEY REFERENCES question(id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'done', 'failed')),
    text TEXT NOT NULL DEFAULT '',
    asked TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""

MIGRATIONS: list[str] = [
    SCHEMA_V1, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4, SCHEMA_V5, SCHEMA_V6, SCHEMA_V7, SCHEMA_V8, SCHEMA_V9,
    SCHEMA_V10, SCHEMA_V11, SCHEMA_V12, SCHEMA_V13, SCHEMA_V14, SCHEMA_V15, SCHEMA_V16, SCHEMA_V17,
    SCHEMA_V18, SCHEMA_V19, SCHEMA_V20, SCHEMA_V21, SCHEMA_V22, SCHEMA_V23, SCHEMA_V24, SCHEMA_V25, SCHEMA_V26,
]  # fmt: skip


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
    conn.create_function("cur_pet", 0, petctx.name)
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


def _backup(conn: sqlite3.Connection, version: int) -> None:
    """A copy from before a new version changes the tables (REQUIREMENTS §9.1). An update
    comes with a click, so the way back must not depend on the student having a backup."""
    file = conn.execute("PRAGMA database_list").fetchone()["file"]
    if not file:
        return  # in memory
    if conn.execute("SELECT 1 FROM event LIMIT 1").fetchone() is None:
        return  # nothing in it yet: another thread is creating this very database
    dest = Path(f"{file}.v{version}.bak")
    if dest.exists():
        return
    tmp = Path(f"{dest}.{threading.get_ident()}.tmp")  # several threads may open the file at once
    copy = sqlite3.connect(tmp)
    try:
        conn.backup(copy)
    finally:
        copy.close()
    try:
        tmp.replace(dest)
    except OSError:
        # Windows refuses to replace a file another thread has just made (found 2026-11-26: the
        # first pages after an update failed with "access denied"). That thread's copy will do.
        tmp.unlink(missing_ok=True)
        if not dest.exists():
            raise


def migrate(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > len(MIGRATIONS):
        raise RuntimeError(
            f"database schema v{current} is newer than this LINJA (v{len(MIGRATIONS)}); upgrade LINJA first"
        )
    if current == len(MIGRATIONS):
        return
    if current > 0:
        _backup(conn, current)
    # Rebuilding a table whose CHECK list grows (v9) means dropping it while other
    # tables point at it; SQLite's documented procedure is to do that with foreign
    # keys off and to check them before committing. The pragma is ignored inside a
    # transaction, so it is switched here, around all migrations.
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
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
                broken = conn.execute("PRAGMA foreign_key_check").fetchall()
                if broken:
                    raise RuntimeError(f"migration to v{version + 1} broke {len(broken)} references")
                conn.execute(f"PRAGMA user_version = {version + 1}")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def record_event(
    conn: sqlite3.Connection, type_: str, entity: str | None = None, entity_id: int | None = None, **payload: Any
) -> int:
    """Append-only log (ARCHITECTURE §4). Callers must never put secrets in payload."""
    cur = conn.execute(
        "INSERT INTO event (at, type, entity, entity_id, payload) VALUES (?, ?, ?, ?, ?)",
        (utcnow(), type_, entity, entity_id, json.dumps(payload, ensure_ascii=False, default=str)),
    )
    return int(cur.lastrowid or 0)
