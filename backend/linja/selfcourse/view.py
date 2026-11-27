"""The organised view of a course of one's own (REQUIREMENTS §4.15 整理好的视图).

``<course>/课程/<NN> <stage>/<NN> <lesson>/`` holds, for each lesson, links to its material and a
page with what to read and the lesson's brief. Links are hard links (same disk) or symbolic links;
neither changes the student's file. Everything LINJA writes here is listed in ``.linja-view.json``
and only that is removed when the view is rebuilt; a page the student edited stays.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
from pathlib import Path

from linja.i18n import disk
from linja.selfcourse import folders
from linja.workspace import paths

log = logging.getLogger(__name__)
MANIFEST = ".linja-view.json"


def _digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def _link(src: Path, dest: Path) -> bool:
    try:
        os.link(src, dest)
        return True
    except OSError:
        pass
    try:
        os.symlink(src, dest)
        return True
    except OSError:
        return False


def rebuild(conn: sqlite3.Connection, course_id: int) -> int:
    """Lay the lessons out again. Returns how many lesson folders there are."""
    course = conn.execute("SELECT * FROM course WHERE id = ?", (course_id,)).fetchone()
    root = folders(course)["view"]
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / MANIFEST
    try:
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        old = {"files": {}, "dirs": []}
    for rel, digest in old.get("files", {}).items():
        p = root / rel
        try:
            if p.is_symlink():
                p.unlink()
            elif p.is_file() and digest == "" and p.stat().st_nlink > 1:
                p.unlink()  # a hard link: the student's file keeps its other name (never the last copy)
            elif p.is_file() and digest and _digest(p) == digest:
                p.unlink()  # LINJA's own page, unchanged
        except OSError:
            log.info("could not remove %s from the view", rel)
    for rel in sorted(old.get("dirs", []), key=len, reverse=True):
        try:
            (root / rel).rmdir()  # only when empty: the student's own files keep a folder
        except OSError:
            pass
    files: dict[str, str] = {}
    dirs: list[str] = []
    units = conn.execute(
        "SELECT * FROM learning_unit WHERE course_id = ? ORDER BY position, id", (course_id,)
    ).fetchall()
    stage_dirs: dict[int, Path] = {}
    for n, u in enumerate(units, start=1):
        stage = int(u["stage"] or 0)
        base = root
        if stage:
            if stage not in stage_dirs:
                label = u["stage_title"] or disk("self.stage", n=stage)
                stage_dirs[stage] = root / paths.safe_filename(f"{stage:02d} {label}", 80)
            base = stage_dirs[stage]
        here = base / paths.safe_filename(f"{n:02d} {u['title']}", 90)
        here.mkdir(parents=True, exist_ok=True)
        for d in (base, here):
            rel = d.relative_to(root).as_posix()
            if rel != "." and rel not in dirs:
                dirs.append(rel)
        lines = [f"# {u['title']}", ""]
        goals = json.loads(u["goals"] or "[]")
        if goals:
            lines += [*(f"- {g}" for g in goals), ""]
        lines += [f"## {disk('self.read')}", ""]
        for p in conn.execute(
            "SELECT p.*, f.title, f.path FROM unit_part p JOIN course_file f ON f.id = p.course_file_id "
            "WHERE p.unit_id = ? ORDER BY p.position",
            (u["id"],),
        ):
            pages = f" (p. {p['page_from']}-{p['page_to']})" if p["page_from"] else ""
            lines.append(f"- {p['title']}{pages}")
            src = Path(p["path"]) if p["path"] else None
            dest = here / paths.safe_filename(p["title"])
            if src is not None and src.is_file() and not dest.exists() and _link(src, dest):
                files[dest.relative_to(root).as_posix()] = ""
        if u["brief"]:
            lines += ["", u["brief"]]
        page = here / disk("self.brief_file")
        if not page.exists():
            page.write_text("\n".join(lines) + "\n", encoding="utf-8")
            files[page.relative_to(root).as_posix()] = _digest(page)
    manifest_path.write_text(json.dumps({"files": files, "dirs": dirs}, ensure_ascii=False), encoding="utf-8")
    return len(units)
