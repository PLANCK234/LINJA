"""The semester folder and its desktop shortcut (REQUIREMENTS §4.7.1, ARCHITECTURE §10).

``<workspace>/<term root>/<term>/<course>/`` shows what a student looks for: each course's
material, the finished answers, the weekly packs. It is a view: material is linked, not
copied, and LINJA's own working files stay in the course folders behind it. Only finished
answers are copied, so they can be handed in or edited without touching the archive.

Whatever the student puts here is theirs: only links LINJA made are removed, and a copy is
replaced only while it is exactly what LINJA wrote (AGENTS.md rule 10).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from linja.core import activity
from linja.core.db import record_event
from linja.i18n import disk
from linja.library.catalog import CATEGORIES, folder_name
from linja.library.sync import library_root
from linja.workspace import filemanager, paths

log = logging.getLogger(__name__)

MAX_ANSWER_FILES = 300  # per assignment; a deliverable that is a whole folder is unpacked
_LOCK = threading.Lock()


# ------------------------------------------------------------------ which semester


def current_term(conn: sqlite3.Connection, now: datetime) -> str | None:
    """The semester of the courses the student takes now: the one that started last. A new
    semester's courses are often visible weeks before it starts; the change waits for its
    first day. A semester with a single course counts only when there is no other (schools
    keep orientation sites in terms of their own)."""
    starts: dict[str, list[str | None]] = defaultdict(list)
    for r in conn.execute("SELECT term, start_at FROM course WHERE current = 1 AND source = 'canvas' AND term != ''"):
        starts[r["term"]].append(r["start_at"])
    if not starts:
        return None
    several = {k: v for k, v in starts.items() if len(v) > 1} or dict(starts)
    begin: dict[str, str] = {}
    for term, values in several.items():
        dated = sorted(v for v in values if v)
        if dated:
            begin[term] = dated[len(dated) // 2]  # one course may open early or late
    today = activity.now_iso(now)
    begun = {k: v for k, v in begin.items() if v <= today}
    if begun:
        return max(begun, key=lambda k: (begun[k], k))
    if begin:
        return min(begin, key=lambda k: (begin[k], k))
    return max(several, key=lambda k: (len(several[k]), k))


# ---------------------------------------------------------------------- remembered


@dataclass
class State:
    """What LINJA made, so that it never removes or replaces anything else."""

    term: str = ""
    folder: str = ""
    shortcut: str = ""
    names: dict[str, str] = field(default_factory=dict)  # "course:3" -> folder name, kept stable
    dirs: list[str] = field(default_factory=list)  # folders LINJA made, relative to ``folder``
    copies: dict[str, list[str]] = field(default_factory=dict)  # relative path -> [source, copy] stamps
    error: str = ""

    @classmethod
    def load(cls, path: Path) -> State:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.__dict__, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)


def state_path(data_dir: Path) -> Path:
    return data_dir / "term.json"


def folder(data_dir: Path) -> Path | None:
    """The current semester folder, if there is one."""
    found = State.load(state_path(data_dir)).folder
    return Path(found) if found and Path(found).is_dir() else None


def view(data_dir: Path) -> dict[str, Any]:
    """For the settings page."""
    state = State.load(state_path(data_dir))
    return {"term": state.term, "folder": state.folder, "shortcut": state.shortcut, "error": state.error}


# ---------------------------------------------------------------------- refreshing


def refresh(
    conn: sqlite3.Connection,
    data_dir: Path,
    workspace: Path,
    shortcut: bool,
    max_file_mb: int,
    now: datetime | None = None,
) -> bool:
    """Bring the folder and the desktop shortcut up to date. True when something changed."""
    now = now or datetime.now(UTC)
    with _LOCK:
        path = state_path(data_dir)
        state = State.load(path)
        before = json.dumps(state.__dict__, sort_keys=True)
        error = ""
        try:
            term = current_term(conn, now)
            if term is not None:
                root = workspace / disk("term.root") / paths.safe_filename(term)
                if (state.term, state.folder) != (term, str(root)):
                    _drop_shortcut(state)
                    if state.term not in ("", term):
                        record_event(conn, "term_changed", term=term)
                    state = State(term=term, folder=str(root))
                _View(conn, state, root, workspace, max_file_mb * 1024 * 1024, now).build()
                _shortcut(state, root, shortcut)
        except (OSError, filemanager.FileManagerError) as err:
            error = f"{type(err).__name__}: {err}"[:300]
            log.warning("semester folder: %s", error)
            if error != state.error:  # tried again every minute; told once
                record_event(conn, "term_folder_failed", error=error)
        state.error = error
        changed = json.dumps(state.__dict__, sort_keys=True) != before
        if changed:
            state.save(path)
        return changed


def _drop_shortcut(state: State) -> None:
    """Remove the shortcut LINJA made, if it is still that shortcut."""
    link = Path(state.shortcut) if state.shortcut else None
    if link is not None and filemanager.shortcut_target(link) == Path(state.folder):
        link.unlink()
    state.shortcut = ""


def _shortcut(state: State, root: Path, wanted: bool) -> None:
    if not wanted:
        _drop_shortcut(state)
        return
    if state.shortcut:  # made before; if the student deleted it, it stays deleted
        return
    desktop = filemanager.desktop_dir()
    if desktop is None:
        return
    for name in (root.name, f"{root.name} (LINJA)"):
        link = desktop / filemanager.shortcut_name(name)
        if filemanager.shortcut_target(link) == root:
            state.shortcut = str(link)  # left by an earlier LINJA
            return
        if not os.path.lexists(link):
            filemanager.make_shortcut(link, root)
            state.shortcut = str(link)
            return


# ------------------------------------------------------------------------ the view


def _has_files(place: Path) -> bool:
    return place.is_dir() and any(p.is_file() for p in place.rglob("*"))


def _stamp(path: Path) -> str:
    st = path.stat()
    return f"{st.st_size}-{st.st_mtime_ns}"


def course_label(code: str, name: str) -> str:
    """AIAA1010 (L01) with AIAA1010 (L01) - Intro to AI becomes AIAA1010 Intro to AI."""
    base = re.sub(r"\s*\(.*?\)", "", code).strip() or code
    title = name.partition(" - ")[2] or name
    return base if title.startswith(base) else f"{base} {title}".strip()


def answer_files(adir: Path, version: Path, run_id: int | None) -> list[Path]:
    """What the Solver hands over, out of everything it left in its folder (scripts, caches,
    downloaded packages): the deliverables it reported, as far as they exist. Without a
    report, the files at the top."""
    root = version.resolve()
    listed: list[str] = []
    if run_id is not None:
        try:
            raw = json.loads((adir / ".linja" / "runs" / str(run_id) / "status.json").read_text("utf-8-sig"))
            listed = [str(d["path"]) for d in raw["deliverables"] if isinstance(d, dict) and d.get("path")]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # no readable report: the top files below
    found: list[Path] = []
    for rel in listed:
        parts = [p for p in PurePosixPath(rel.replace("\\", "/")).parts if p != "."]
        target = root.joinpath(*(parts[1:] if parts and parts[0] == "out" else parts)).resolve()
        if target == root or not target.is_relative_to(root):
            continue
        if target.is_dir():
            inside = (p for p in sorted(target.rglob("*")) if p.is_file())
            found += [p for p in inside if not any(q[0] in "._" for q in p.relative_to(target).parts)]
        elif target.is_file():
            found.append(target)
    if not found and root.is_dir():
        found = [p for p in sorted(root.iterdir()) if p.is_file() and p.name[0] not in "._"]
    return list(dict.fromkeys(found))[:MAX_ANSWER_FILES]


class _View:
    def __init__(
        self, conn: sqlite3.Connection, state: State, root: Path, workspace: Path, max_bytes: int, now: datetime
    ) -> None:
        self.conn, self.state, self.root = conn, state, root
        self.workspace = Path(os.path.abspath(workspace))
        self.max_bytes, self.now = max_bytes, now
        self.links: dict[Path, Path] = {}
        self.dirs: set[Path] = set()
        self.copies: dict[Path, Path] = {}

    def build(self) -> None:
        for c in self.conn.execute(
            "SELECT * FROM course c WHERE (c.current = 1 OR c.pinned = 1) AND c.hidden = 0 "
            "AND (c.term = ? OR c.term = '' OR c.pinned = 1) ORDER BY c.id",
            (self.state.term,),
        ).fetchall():
            self._course(c)
        self._apply()

    def _name(self, key: str, group: str, wanted: str) -> str:
        """A folder name that stays the same although titles change, unique in its group."""
        if key not in self.state.names:
            taken = {v.casefold() for k, v in self.state.names.items() if k.rpartition(":")[0] == group}
            # No dots: a folder called "Lab 2.1" would lose its end as a file extension.
            name = base = paths.safe_filename(wanted.replace(".", " ").strip(), 70)
            n = 2
            while name.casefold() in taken:
                name, n = f"{base} ({n})", n + 1
            self.state.names[key] = name
        return self.state.names[key]

    def _course(self, c: sqlite3.Row) -> None:
        cdir = Path(c["dir"])
        here = self.root / self._name(f"course:{c['id']}", "course", course_label(c["code"], c["name"]))
        self.dirs.add(here)
        for cat in CATEGORIES:
            self._link(here / folder_name(cat), library_root(cdir) / folder_name(cat))
        self._link(here / disk("term.weekly"), cdir / disk("learning.root") / disk("learning.weekly_dir"))
        rows = self.conn.execute("SELECT * FROM assignment WHERE course_id = ? ORDER BY id", (c["id"],))
        for a in rows.fetchall():
            self._assignment(a, here, int(c["id"]))

    def _assignment(self, a: sqlite3.Row, course: Path, cid: int) -> None:
        adir = Path(a["dir"])
        art = self.conn.execute(
            "SELECT * FROM artifact WHERE assignment_id = ? AND origin = 'ai' ORDER BY version DESC, id DESC LIMIT 1",
            (a["id"],),
        ).fetchone()
        version = Path(art["path"]) if art else None
        answers = answer_files(adir, version, art["run_id"]) if version is not None and version.is_dir() else []
        draft = adir / "mine" / "draft"
        attachments = adir / "source" / "attachments"
        active = activity.is_active(a["due_at"], a["lock_at"], a["submission_types"], self.now)
        if not (answers or _has_files(draft) or (active and _has_files(attachments))):
            return  # in-class tests and closed work would bury the few that matter
        parent = course / disk("term.assignments")
        here = parent / self._name(f"a:{cid}:{a['id']}", f"a:{cid}", a["title"])
        self.dirs |= {parent, here}
        self._link(here / disk("term.attachments"), attachments)
        self._link(here / disk("term.mine"), draft)
        self._link(here / disk("term.learn"), adir / "learn")
        for src in answers:
            assert version is not None
            if src.stat().st_size > self.max_bytes:
                continue
            dest = here / disk("term.answers") / src.relative_to(version.resolve())
            self.copies[dest] = src
            d = dest.parent
            while d != here:
                self.dirs.add(d)
                d = d.parent

    def _link(self, link: Path, target: Path) -> None:
        if _has_files(target):
            self.links[link] = Path(os.path.abspath(target))

    # ------------------------------------------------------------------ on disk

    def _rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def _apply(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._remove_old_links()
        for rel in [r for r in self.state.copies if self.root / r not in self.copies]:
            dest = self.root / rel
            if dest.is_file() and _stamp(dest) == self.state.copies[rel][1]:
                dest.unlink()  # still LINJA's copy, of something no longer handed over
            del self.state.copies[rel]
        for d in sorted(self.dirs, key=lambda p: len(p.parts)):
            d.mkdir(parents=True, exist_ok=True)
        for link, target in self.links.items():
            if not os.path.lexists(link):  # the student's own folder of that name stays
                filemanager.link_folder(link, target)
        for dest, src in self.copies.items():
            self._copy(dest, src)
        wanted = {self._rel(d) for d in self.dirs}
        for rel in sorted(set(self.state.dirs) - wanted, key=len, reverse=True):
            try:
                (self.root / rel).rmdir()  # only if empty
            except OSError:
                pass
        self.state.dirs = sorted(wanted)

    def _remove_old_links(self) -> None:
        for base, names, files in os.walk(self.root):
            for name in [*names, *files]:  # a link to a folder that is gone counts as a file
                p = Path(base) / name
                if not filemanager.is_link(p):
                    continue
                if name in names:
                    names.remove(name)  # never walk into what a link points to
                target = filemanager.link_target(p)
                if target is None or not target.is_relative_to(self.workspace):
                    continue  # the student's own link
                if self.links.get(p) != target:
                    filemanager.remove_link(p)

    def _copy(self, dest: Path, src: Path) -> None:
        rel = self._rel(dest)
        stamp = _stamp(src)
        known = self.state.copies.get(rel)
        if known is not None and known[0] == stamp:
            return  # up to date; or the student changed or deleted it, which is theirs to do
        if dest.exists():
            if known is None:
                return  # the student's own file
            if _stamp(dest) != known[1]:
                shutil.copyfile(src, paths.unique_path(dest))  # edited here: the new one goes beside it
                known[0] = stamp
                return
        tmp = dest.with_name(f".{dest.name}.linja")
        shutil.copyfile(src, tmp)
        tmp.replace(dest)
        self.state.copies[rel] = [stamp, _stamp(dest)]
