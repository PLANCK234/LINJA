"""Cross-process locks held by the operating system (ARCHITECTURE §11 后台执行器).

The lock lives on an open file handle, not in the file's existence: whatever way the
holder ends (including being killed), the OS releases it. A leftover lock file means
nothing. The old run lock was "the file exists"; a killed backend left it behind and
every later executor silently did nothing for two days (2026-11-19).
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import TracebackType
from typing import Self


class LockBusy(Exception):
    """Another thread or process holds the lock."""


class FileLock:
    """Non-blocking exclusive lock on ``path``. Also exclusive between threads of one
    process: Windows byte-range locks and ``flock`` on separate open handles both
    conflict within the same process."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def acquire(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            _lock(fd)
        except OSError as err:
            os.close(fd)
            raise LockBusy(str(self.path)) from err
        self._fd = fd
        return self

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _unlock(fd)
        finally:
            os.close(fd)

    @property
    def held(self) -> bool:
        return self._fd is not None

    def __enter__(self) -> Self:
        return self.acquire()

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.release()


if os.name == "nt":
    import msvcrt

    def _lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # one byte; may lie beyond the end of the file

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


def locks_dir(data_dir: Path) -> Path:
    return data_dir / "locks"


def assignment_lock(data_dir: Path, assignment_id: int) -> FileLock:
    """One run of one assignment at a time, shared by `linja run` and `linja serve`."""
    return FileLock(locks_dir(data_dir) / f"assignment-{assignment_id}.lock")


def learning_lock(data_dir: Path) -> FileLock:
    return FileLock(locks_dir(data_dir) / "learning.lock")


def slot_lock(data_dir: Path, name: str) -> FileLock:
    """A fixed scratch folder (e.g. ``solver-1``) that one run uses at a time."""
    return FileLock(locks_dir(data_dir) / f"{name}.lock")


SOLVER_SLOTS = 8  # more than parallel runs, so `linja run` beside the server still finds one


def take_solver_slot(data_dir: Path, wait_s: float = 0.5) -> tuple[str, FileLock]:
    """The first free Solver folder name (``solver``, ``solver-1``...) and its held lock."""
    while True:
        for i in range(SOLVER_SLOTS):
            name = "solver" if i == 0 else f"solver-{i}"
            try:
                return name, slot_lock(data_dir, name).acquire()
            except LockBusy:
                continue
        time.sleep(wait_s)
