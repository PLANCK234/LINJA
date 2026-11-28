"""Workspace layout (ARCHITECTURE §10).

Rules enforced here:
* names are safe on Windows, macOS and Linux (length, reserved names, illegal
  characters; case collisions are avoided by suffixing the external id);
* versions are whole-directory snapshots that are only ever added, never
  overwritten (AGENTS.md rule 10);
* nothing here ever writes inside ``mine/``.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


_EXTENSION = re.compile(r"[A-Za-z0-9_-]{1,16}")


def safe_filename(name: str, max_len: int = 120) -> str:
    name = _ILLEGAL.sub("_", name).strip().rstrip(". ")
    if not name:
        name = "file"
    stem, dot, ext = name.rpartition(".")
    # Only something like an extension is one: "3.4.4 MPI_Allreduce 与数据分发" is a title with dots,
    # and cutting its "extension" left a trailing space Windows drops (2026-11-28).
    if not dot or not stem or not _EXTENSION.fullmatch(ext):
        stem, ext = name, ""
    if stem.upper() in _WIN_RESERVED:
        stem = f"_{stem}"
    stem = (stem[: max_len - len(ext) - 1] if ext else stem[:max_len]).rstrip(". ") or "file"
    return f"{stem}.{ext}" if ext else stem


def slug(text: str, max_len: int = 60) -> str:
    """Folder name from a human title: keeps letters of any script, collapses the rest."""
    s = _ILLEGAL.sub(" ", text)
    s = re.sub(r"[^\w\-.]+", "-", s, flags=re.UNICODE).strip("-.")
    s = re.sub(r"-{2,}", "-", s)[:max_len].strip("-.")
    if not s or s.upper() in _WIN_RESERVED:
        s = f"_{s}" if s else "untitled"
    return s


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 100_000):
        candidate = path.with_name(f"{path.stem}-{i}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"too many files named like {path.name}")


def course_dir(root: Path, term: str, code: str, external_id: str) -> Path:
    return root / slug(term or "no-term") / f"{slug(code)}-{external_id}"


def assignment_dir(course: Path, title: str, external_id: str) -> Path:
    return course / f"{slug(title)}-{external_id}"


def ensure_assignment_layout(adir: Path) -> None:
    for sub in ("source", "ai", "mine", "learn", "submit", ".linja"):
        (adir / sub).mkdir(parents=True, exist_ok=True)


def archive_source(adir: Path) -> Path | None:
    """Before replacing ``source/`` with changed content, move the old snapshot to
    ``.linja/source-history/<utc>/``: the original is kept, never overwritten."""
    src = adir / "source"
    if not src.exists() or not any(src.iterdir()):
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dest = unique_path(adir / ".linja" / "source-history" / stamp)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    src.mkdir()
    return dest


def next_version_dir(adir: Path, origin: str) -> tuple[int, Path]:
    """Next ``ai/vN`` (or ``mine/vN``). Existing versions are never reused."""
    base = adir / origin
    base.mkdir(parents=True, exist_ok=True)
    taken = [int(m.group(1)) for p in base.iterdir() if (m := re.fullmatch(r"v(\d+)", p.name))]
    n = max(taken, default=0) + 1
    return n, base / f"v{n}"


def _set_mode(tree: Path, writable: bool) -> None:
    targets = [tree] if tree.is_file() else [p for p in tree.rglob("*") if p.is_file()]
    for p in targets:
        mode = p.stat().st_mode
        p.chmod(mode | stat.S_IWRITE if writable else mode & ~(stat.S_IWRITE | stat.S_IWGRP | stat.S_IWOTH))


def make_read_only(tree: Path) -> None:
    """Originals and AI versions are never edited in place (REQUIREMENTS §4.9.1)."""
    if tree.exists():
        _set_mode(tree, writable=False)


def make_writable(tree: Path) -> None:
    """Copies that someone is meant to work on (Solver scratch, mine/draft)."""
    if tree.exists():
        _set_mode(tree, writable=True)


def _clear_readonly_and_retry(func: Any, path: str, _exc_info: Any) -> None:
    # Windows refuses to delete read-only files; scratch copies may carry the flag.
    os.chmod(path, stat.S_IWRITE)
    func(path)


def safe_rmtree_within(path: Path, root: Path) -> None:
    """Delete ``path`` only if it lies strictly inside ``root`` (LINJA scratch space)."""
    path, root = path.resolve(), root.resolve()
    if path == root or not path.is_relative_to(root):
        raise ValueError(f"refusing to delete {path}: outside {root}")
    if path.exists():
        # onerror, not onexc: the project supports Python 3.11.
        shutil.rmtree(path, onerror=_clear_readonly_and_retry)


def replace_contents(target: Path, source: Path, backup: Path, ignore: Any = None) -> None:
    """Make ``target`` hold exactly what ``source`` holds, after copying the current
    contents to ``backup`` (REQUIREMENTS §4.7: the single AI version is revised in
    place, and nothing is lost)."""
    backup.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.copytree(target, unique_path(backup))
        make_writable(target)
        for child in list(target.iterdir()):
            if child.is_dir():
                shutil.rmtree(child, onerror=_clear_readonly_and_retry)
            else:
                child.unlink()
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore)
