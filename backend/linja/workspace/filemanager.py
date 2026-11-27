"""The student's file manager and desktop (ARCHITECTURE §10): show a file or folder,
find the desktop, make and read shortcuts, link folders.

Windows goes through the shell's own functions instead of ``explorer /select,<path>``:
that command line has no working quoting for names with commas, and on a name it cannot
parse Explorer opens the Documents folder (measured 2026-11-25). Everything here uses the
standard library only.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

# Overrides the desktop folder (tests, unusual setups). "-" means there is no desktop.
DESKTOP_ENV = "LINJA_DESKTOP_DIR"


class FileManagerError(Exception):
    """The system could not do what was asked; the message says what failed."""


# ----------------------------------------------------------------- showing things


def reveal(path: Path) -> None:
    """Open a folder, or the folder of a file with that file selected."""
    if sys.platform == "win32":
        _reveal_windows(path)
    elif sys.platform == "darwin":
        # -a Finder: a folder whose name ends in ".app" must be shown, never started.
        subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", "-a", "Finder", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent if path.is_file() else path)])


# --------------------------------------------------------------------- the desktop


def desktop_dir() -> Path | None:
    """The folder the student sees as the desktop; None when there is none (a server)."""
    override = os.environ.get(DESKTOP_ENV)
    if override:
        return None if override == "-" else Path(override)
    if sys.platform == "win32":
        found = _known_desktop_windows()
    elif sys.platform == "darwin":
        found = Path.home() / "Desktop"
    else:
        found = _xdg_desktop()
    return found if found is not None and found.is_dir() else None


def _xdg_desktop() -> Path | None:
    """XDG user-dirs: ``$HOME/.config/user-dirs.dirs`` has XDG_DESKTOP_DIR="$HOME/Desktop".
    A directory equal to $HOME means the user switched the desktop folder off."""
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
    try:
        text = config.read_text(encoding="utf-8")
    except OSError:
        return home / "Desktop"
    m = re.search(r'^\s*XDG_DESKTOP_DIR="(.*)"\s*$', text, re.MULTILINE)
    if not m:
        return home / "Desktop"
    found = Path(m.group(1).replace("$HOME", str(home)))
    return None if found == home else found


# ----------------------------------------------------------------------- shortcuts


def shortcut_name(name: str) -> str:
    return f"{name}.lnk" if sys.platform == "win32" else name


def make_shortcut(link: Path, target: Path) -> None:
    """A shortcut at ``link`` to the folder ``target``. Never replaces anything."""
    if os.path.lexists(link):
        raise FileExistsError(str(link))
    if sys.platform == "win32":
        _com_shortcut(link, target)
    else:
        os.symlink(target, link, target_is_directory=True)


def shortcut_target(link: Path) -> Path | None:
    """Where a shortcut points; None when ``link`` is not a shortcut."""
    try:
        if sys.platform == "win32":
            if link.suffix.lower() != ".lnk" or not link.is_file():
                return None
            return _com_shortcut(link, None)
        return Path(os.readlink(link)) if link.is_symlink() else None
    except (OSError, FileManagerError):
        return None


# -------------------------------------------------------------------- folder links


def is_link(path: Path) -> bool:
    """A symbolic link or a Windows junction (Path.is_junction needs Python 3.12)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return getattr(st, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def link_target(path: Path) -> Path | None:
    """Where a folder link points, also when the target no longer exists."""
    if not is_link(path):
        return None
    try:
        raw = os.readlink(path)
    except OSError:
        return None
    return Path(raw.removeprefix("\\\\?\\") if sys.platform == "win32" else raw)


def link_folder(link: Path, target: Path) -> None:
    """``link`` becomes another name for the folder ``target``. A junction on Windows: it
    needs no administrator rights, unlike a symbolic link."""
    if os.path.lexists(link):
        raise FileExistsError(str(link))
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def remove_link(path: Path) -> None:
    """Remove the link itself; what it points to is not touched."""
    if not is_link(path):
        raise FileManagerError(f"not a link: {path}")
    if sys.platform == "win32":
        os.rmdir(path)  # on a junction this removes only the junction
    else:
        os.unlink(path)


# ------------------------------------------------------------------ Windows details

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _S_OK = 0
    _COINIT_APARTMENTTHREADED = 2
    _MAX_PATH = 260

    class _GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    def _guid(text: str) -> _GUID:
        import uuid

        return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)

    class _Com:
        """COM for the current thread, balanced."""

        def __enter__(self) -> Any:
            self.ole = ctypes.WinDLL("ole32")
            # S_FALSE (already initialised) counts too; only a failure is not balanced.
            self.ours = self.ole.CoInitializeEx(None, _COINIT_APARTMENTTHREADED) >= 0
            return self.ole

        def __exit__(self, *_exc: object) -> None:
            if self.ours:
                self.ole.CoUninitialize()

    def _reveal_windows(path: Path) -> None:
        shell = ctypes.WinDLL("shell32")
        shell.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
        shell.ILCreateFromPathW.restype = ctypes.c_void_p
        shell.SHOpenFolderAndSelectItems.argtypes = [
            ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.DWORD]  # fmt: skip
        shell.ILFree.argtypes = [ctypes.c_void_p]
        if path.is_dir():
            # The trailing separator: the folder itself, never a program of the same name.
            try:
                os.startfile(str(path).rstrip("\\") + "\\", "open")
            except OSError as err:
                raise FileManagerError(f"the file manager could not show {path}: {err}") from err
            return
        with _Com():
            # The shell cannot address very long paths: show the nearest folder it can.
            for p in (path, *path.parents):
                pidl = shell.ILCreateFromPathW(str(p))
                if not pidl:
                    continue
                try:
                    hr = shell.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
                finally:
                    shell.ILFree(pidl)
                if hr == _S_OK:
                    return
                break
        raise FileManagerError(f"the file manager could not show {path}")

    def _known_desktop_windows() -> Path | None:
        """FOLDERID_Desktop: the desktop may have been moved to another drive."""
        shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
        out = ctypes.c_wchar_p()
        folder = _guid("B4BFCC3A-DB2C-424C-B029-7FE99A87C641")
        hr = shell.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(out))
        try:
            return Path(out.value) if hr == _S_OK and out.value else None
        finally:
            ole.CoTaskMemFree(out)

    def _method(obj: ctypes.c_void_p, index: int, *argtypes: Any) -> Any:
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(table[index])
        return lambda *args: fn(obj, *args)

    def _com_shortcut(link: Path, target: Path | None) -> Path | None:
        """IShellLinkW + IPersistFile: save ``link`` to ``target``, or read where it points
        (``target`` None). Slots are the documented vtable order of the two interfaces."""
        persist, shell_link = ctypes.c_void_p(), ctypes.c_void_p()
        with _Com() as ole:
            try:
                hr = ole.CoCreateInstance(
                    ctypes.byref(_guid("00021401-0000-0000-C000-000000000046")), None, 1,
                    ctypes.byref(_guid("000214F9-0000-0000-C000-000000000046")), ctypes.byref(shell_link))  # fmt: skip
                if hr != _S_OK or not shell_link:
                    raise FileManagerError(f"shortcut object: {hr & 0xFFFFFFFF:#x}")
                iid = _guid("0000010B-0000-0000-C000-000000000046")
                _method(shell_link, 0, ctypes.c_void_p, ctypes.c_void_p)(ctypes.byref(iid), ctypes.byref(persist))
                if target is not None:
                    _method(shell_link, 20, wintypes.LPCWSTR)(str(target))  # SetPath
                    _method(shell_link, 9, wintypes.LPCWSTR)(str(target))  # SetWorkingDirectory
                    _method(persist, 6, wintypes.LPCWSTR, wintypes.BOOL)(str(link), True)  # Save
                    return target
                _method(persist, 5, wintypes.LPCWSTR, wintypes.DWORD)(str(link), 0)  # Load
                buf = ctypes.create_unicode_buffer(_MAX_PATH * 4)
                get_path = _method(shell_link, 3, wintypes.LPWSTR, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
                get_path(buf, len(buf), None, 0)
                return Path(buf.value) if buf.value else None
            except OSError as err:  # what ctypes.HRESULT raises
                raise FileManagerError(f"shortcut {link.name}: {err}") from err
            finally:
                for obj in (persist, shell_link):
                    if obj:
                        _method(obj, 2)()  # Release; its return value is a count, not an error
