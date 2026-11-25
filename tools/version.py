"""Show or set LINJA's version in every file that carries it (ARCHITECTURE §14.1).

uv run --no-project --python 3.12 tools/version.py            # show, and check they agree
uv run --no-project --python 3.12 tools/version.py 0.2.0      # set
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SHELL = "apps/desktop/src-tauri"
# file -> what comes before and after the number; the first match counts
PLACES = {
    "backend/linja/__init__.py": (r'__version__ = "', '"'),
    "backend/pyproject.toml": (r'^version = "', '"'),
    "backend/uv.lock": (r'name = "linja"\nversion = "', '"'),
    f"{SHELL}/tauri.conf.json": (r'"version": "', '"'),
    f"{SHELL}/Cargo.toml": (r'^version = "', '"'),
    f"{SHELL}/Cargo.lock": (r'name = "linja-desktop"\nversion = "', '"'),
    "apps/web/package.json": (r'"version": "', '"'),
    "apps/web/package-lock.json": (r'"version": "', '"'),
}


def pattern(before: str, after: str) -> re.Pattern[str]:
    return re.compile(f'({before})([^"]+)({after})', re.MULTILINE)


def current() -> dict[str, str]:
    found = {}
    for name, (before, after) in PLACES.items():
        m = pattern(before, after).search((REPO / name).read_text(encoding="utf-8"))
        found[name] = m.group(2) if m else "?"
    return found


def set_version(version: str) -> None:
    for name, (before, after) in PLACES.items():
        path = REPO / name
        text = path.read_text(encoding="utf-8")
        # package-lock.json has it twice: for the lock file and for the package itself.
        times = 2 if name.endswith("package-lock.json") else 1
        new, n = pattern(before, after).subn(rf"\g<1>{version}\g<3>", text, count=times)
        if n != times:
            raise SystemExit(f"{name}: no version found")
        path.write_text(new, encoding="utf-8", newline="\n")


def main() -> None:
    if len(sys.argv) > 1:
        if not re.fullmatch(r"\d+\.\d+\.\d+", sys.argv[1]):
            raise SystemExit("a version is three numbers, like 0.2.0")
        set_version(sys.argv[1])
    found = current()
    if len(set(found.values())) != 1:
        raise SystemExit("versions differ:\n" + "\n".join(f"  {v:10} {k}" for k, v in found.items()))
    print(next(iter(found.values())))


if __name__ == "__main__":
    main()
