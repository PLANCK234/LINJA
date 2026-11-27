"""Build the backend runtime that goes into the installers (ARCHITECTURE §14.1).

    uv run --no-project --python 3.12 tools/build_runtime.py <platform> [...]

One archive per platform: a standalone Python with LINJA's locked dependencies, the
backend, the prompt packs and the built web app. Nothing from the target platform is
executed, so a Mac builds both of its architectures; another system's archive needs that
system (symbolic links). Needs ``uv`` and a built ``apps/web/dist``.
"""

from __future__ import annotations

import argparse
import gzip
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "apps" / "desktop" / "src-tauri" / "runtime"
PYTHON = "3.12"

# our name -> (uv's Python key, the platform uv resolves wheels for)
PLATFORMS = {
    "windows-x86_64": ("windows-x86_64-none", "x86_64-pc-windows-msvc"),
    "macos-aarch64": ("macos-aarch64-none", "aarch64-apple-darwin"),
    "macos-x86_64": ("macos-x86_64-none", "x86_64-apple-darwin"),
    "linux-x86_64": ("linux-x86_64-gnu", "x86_64-manylinux_2_28"),
}
# Parts of Python the backend never uses, relative to the standard library.
UNUSED = ("test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "site-packages/pip")
KEEP_ROOT = {  # everything else at the top of the Python folder goes (headers, import libraries, Tcl/Tk)
    "windows": {"DLLs", "Lib", "LICENSE.txt", "python.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
                "vcruntime140_1.dll"},
    "unix": {"bin", "lib"},
}  # fmt: skip


def run(*args: str, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run(args, check=True, cwd=REPO / "backend", env={**os.environ, **(env or {})})


def install_python(key: str, into: Path) -> Path:
    run("uv", "python", "install", "--install-dir", str(into), "--no-bin", "--no-registry", f"cpython-{PYTHON}-{key}")
    # uv adds a link named after the minor version next to the real folder.
    found = [p for p in into.iterdir() if p.is_dir() and not p.is_symlink() and p.name.count(".") >= 2]
    if len(found) != 1:
        raise SystemExit(f"expected one Python in {into}, found {[p.name for p in found]}")
    return found[0]


def drop(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def slim(python: Path, windows: bool) -> Path:
    """Remove what is not needed; returns the standard library folder."""
    for entry in python.iterdir():
        if entry.name not in KEEP_ROOT["windows" if windows else "unix"]:
            drop(entry)
    lib = python / "Lib" if windows else python / "lib" / f"python{PYTHON}"
    for name in UNUSED:
        drop(lib / name)
    if not windows:
        for entry in (python / "lib").iterdir():  # Tcl/Tk, pkg-config
            if entry.name.startswith(("tcl", "tk", "itcl", "thread", "Tix", "libtcl", "libtk", "pkgconfig")):
                drop(entry)
        for entry in (python / "bin").iterdir():
            if entry.name not in {"python3", f"python{PYTHON}"}:
                drop(entry)
        for entry in lib.glob("config-*"):
            drop(entry)
    for pattern in ("_tkinter*", "_test*", "_ctypes_test*", "tcl86*", "tk86*", "zlib1.dll"):
        for base in (python / "DLLs", lib / "lib-dynload"):
            for entry in base.glob(pattern) if base.is_dir() else ():
                drop(entry)
    (lib / "EXTERNALLY-MANAGED").unlink(missing_ok=True)
    for entry in python.rglob("__pycache__"):
        drop(entry)
    return lib


def install_packages(lib: Path, target: str, work: Path) -> None:
    req = work / "requirements.txt"
    run("uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--quiet", "-o", str(req))
    run(
        "uv", "pip", "install", "--quiet", "--no-python-downloads", "--python", sys.executable,
        "--target", str(lib / "site-packages"), "--python-platform", target, "--python-version", PYTHON,
        "--only-binary", ":all:", "--require-hashes", "-r", str(req),
    )  # fmt: skip
    drop(lib / "site-packages" / "bin")  # launchers made for the building machine
    drop(lib / "site-packages" / ".lock")
    for entry in (lib / "site-packages").rglob("__pycache__"):
        drop(entry)


def copy_app(root: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(REPO / "backend" / "linja", root / "backend" / "linja", ignore=ignore)
    shutil.copytree(REPO / "packs", root / "packs", ignore=ignore)
    dist = REPO / "apps" / "web" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("apps/web/dist is missing: run `npm ci && npm run build` in apps/web first")
    shutil.copytree(dist, root / "apps" / "web" / "dist")
    shutil.copy(REPO / "LICENSE", root / "LICENSE")


def pack(root: Path, dest: Path) -> None:
    def entry(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = 0
        executable = "/bin/" in f"/{info.name}" or info.name.endswith((".so", ".dylib"))
        if info.isfile():  # a Windows builder does not know about modes
            info.mode = 0o755 if executable else 0o644
        return info

    dest.parent.mkdir(parents=True, exist_ok=True)
    with (
        dest.open("wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar,
    ):
        for path in sorted(root.iterdir()):
            tar.add(path, arcname=path.name, filter=entry)
    print(f"{dest.name}: {dest.stat().st_size / 1e6:.0f} MB")


def build(platform: str) -> None:
    here = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    if not platform.startswith(here):
        raise SystemExit(f"{platform} has to be built on that system")
    key, target = PLATFORMS[platform]
    windows = platform.startswith("windows")
    with tempfile.TemporaryDirectory(prefix="linja-runtime-") as tmp:
        work = Path(tmp)
        root = work / "root"
        root.mkdir()
        python = install_python(key, work / "py")
        shutil.move(str(python), root / "python")
        lib = slim(root / "python", windows)
        install_packages(lib, target, work)
        copy_app(root)
        pack(root, OUT / f"linja-runtime-{platform}.tar.gz")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("platform", nargs="+", choices=sorted(PLATFORMS))
    platforms = parser.parse_args().platform
    for old in OUT.glob("*.tar.gz"):
        old.unlink()  # an installer takes every archive it finds here
    for platform in platforms:
        build(platform)


if __name__ == "__main__":
    main()
