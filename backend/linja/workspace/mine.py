"""The student's own versions (ARCHITECTURE §10, REQUIREMENTS §3.8, §4.7).

``mine/draft/`` belongs to the student: LINJA never modifies or deletes anything in
it (AGENTS.md rule 10). The only writes LINJA makes under ``mine/`` are:

* seeding ``draft/`` from an AI version, and only when ``draft/`` is missing or empty;
* creating a brand-new snapshot directory ``mine/vN/``.

Where a seeded draft came from is recorded outside ``mine/``, in
``.linja/mine-origin.json``, so snapshots of it are tagged ``mixed``.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from linja.core.db import record_event, utcnow
from linja.workspace import paths


class MineError(Exception):
    pass


@dataclass
class DraftStatus:
    exists: bool
    files: int
    content_hash: str | None
    last_snapshot_hash: str | None
    seeded_from: dict[str, object] | None

    @property
    def unsaved_changes(self) -> bool:
        return self.files > 0 and self.content_hash != self.last_snapshot_hash


def _draft(adir: Path) -> Path:
    return adir / "mine" / "draft"


def _origin_file(adir: Path) -> Path:
    return adir / ".linja" / "mine-origin.json"


def tree_hash(root: Path) -> str | None:
    """Hash of relative paths and contents; None for a missing or empty tree."""
    if not root.is_dir():
        return None
    h = hashlib.sha256()
    count = 0
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode())
            h.update(hashlib.sha256(p.read_bytes()).digest())
            count += 1
    return h.hexdigest() if count else None


def _manifest_hash(manifest: list[dict[str, object]]) -> str | None:
    """Same hash as tree_hash, computed from a stored manifest."""
    if not manifest:
        return None
    h = hashlib.sha256()
    for m in sorted(manifest, key=lambda m: str(m["path"])):
        h.update(str(m["path"]).encode())
        h.update(bytes.fromhex(str(m["sha256"])))
    return h.hexdigest()


def status(conn: sqlite3.Connection, aid: int, adir: Path) -> DraftStatus:
    draft = _draft(adir)
    files = sum(1 for p in draft.rglob("*") if p.is_file()) if draft.is_dir() else 0
    last = conn.execute(
        "SELECT manifest_json FROM artifact WHERE assignment_id = ? AND origin IN ('user', 'mixed') "
        "ORDER BY version DESC LIMIT 1",
        (aid,),
    ).fetchone()
    origin = _origin_file(adir)
    return DraftStatus(
        exists=draft.is_dir(),
        files=files,
        content_hash=tree_hash(draft),
        last_snapshot_hash=_manifest_hash(json.loads(last["manifest_json"])) if last else None,
        seeded_from=json.loads(origin.read_text("utf-8")) if origin.is_file() else None,
    )


def seed_from(conn: sqlite3.Connection, aid: int, adir: Path, artifact_id: int) -> Path:
    """Copy an AI version into an empty draft so the student can edit it."""
    art = conn.execute(
        "SELECT id, origin, version, path FROM artifact WHERE id = ? AND assignment_id = ?", (artifact_id, aid)
    ).fetchone()
    if art is None:
        raise MineError(f"version {artifact_id} does not belong to assignment {aid}")
    draft = _draft(adir)
    if draft.is_dir() and any(draft.iterdir()):
        # Never overwrite the student's files (rule 10).
        raise MineError("mine/draft is not empty; move your files out first or save them as a version")
    draft.parent.mkdir(parents=True, exist_ok=True)
    if draft.is_dir():
        draft.rmdir()  # empty directory only
    shutil.copytree(art["path"], draft)
    paths.make_writable(draft)  # the AI version is read-only; the student's copy is not
    origin = {"artifact_id": art["id"], "origin": art["origin"], "version": art["version"], "at": utcnow()}
    _origin_file(adir).parent.mkdir(parents=True, exist_ok=True)
    _origin_file(adir).write_text(json.dumps(origin), encoding="utf-8")
    record_event(conn, "mine_seeded", "assignment", aid, from_artifact=art["id"])
    return draft


def snapshot(conn: sqlite3.Connection, aid: int, adir: Path) -> tuple[int, int]:
    """Save the draft as a new version. Returns (artifact_id, version)."""
    st = status(conn, aid, adir)
    if st.files == 0:
        raise MineError("mine/draft is empty: put your files there first")
    if not st.unsaved_changes:
        raise MineError("nothing changed since the last saved version")
    version, vdir = paths.next_version_dir(adir, "mine")
    shutil.copytree(_draft(adir), vdir)
    manifest = [
        {
            "path": p.relative_to(vdir).as_posix(),
            "size": p.stat().st_size,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        }
        for p in sorted(vdir.rglob("*"))
        if p.is_file()
    ]
    origin = "mixed" if st.seeded_from else "user"
    cur = conn.execute(
        "INSERT INTO artifact (assignment_id, run_id, origin, version, path, manifest_json, created_at) "
        "VALUES (?, NULL, ?, ?, ?, ?, ?)",
        (aid, origin, version, str(vdir), json.dumps(manifest), utcnow()),
    )
    artifact_id = int(cur.lastrowid or 0)
    record_event(
        conn, "mine_snapshot", "assignment", aid, artifact_id=artifact_id, origin=origin, seeded_from=st.seeded_from
    )
    return artifact_id, version
