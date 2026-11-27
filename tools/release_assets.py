"""Collect one release's files under fixed names and write ``latest.json`` (ARCHITECTURE §14.1).

    collect <bundle folder> <out>     on each system: installers and updater files
    latest <folder> <repo> <version>  once, over everything collected

The names carry no version: ``releases/latest/download/<name>`` is then a link that stays.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# what Tauri makes -> the name it is offered under
NAMES = {
    "nsis/*-setup.exe": "LINJA-windows-x64-setup.exe",
    "dmg/*.dmg": "LINJA-macos-universal.dmg",
    "macos/*.app.tar.gz": "LINJA-macos-universal.app.tar.gz",
    "appimage/*.AppImage": "LINJA-linux-x64.AppImage",
    "deb/*.deb": "LINJA-linux-x64.deb",
}
# the updater's platforms -> the file each installs
UPDATES = {
    "windows-x86_64": "LINJA-windows-x64-setup.exe",
    "darwin-aarch64": "LINJA-macos-universal.app.tar.gz",
    "darwin-x86_64": "LINJA-macos-universal.app.tar.gz",
    "linux-x86_64": "LINJA-linux-x64.AppImage",
}


def collect(bundle: Path, out: Path) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for pattern, name in NAMES.items():
        found = sorted(bundle.glob(pattern))
        if not found:
            continue
        if len(found) > 1:
            raise SystemExit(f"more than one {pattern}: {[p.name for p in found]}")
        shutil.copyfile(found[0], out / name)
        made.append(name)
        signature = found[0].with_name(found[0].name + ".sig")
        if name in UPDATES.values():
            if not signature.is_file():
                raise SystemExit(f"{found[0].name} is not signed: an update could not be installed")
            shutil.copyfile(signature, out / f"{name}.sig")
    if not made:
        raise SystemExit(f"nothing to collect in {bundle}")
    return made


def notes_for(version: str, changelog: str) -> str:
    """The section ``## <version>`` of CHANGELOG.md."""
    m = re.search(rf"(?ms)^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", changelog)
    if not m or not m.group(1).strip():
        raise SystemExit(f"CHANGELOG.md has no section for {version}: users are shown it with the update")
    return m.group(1).strip()


def latest(folder: Path, repo: str, version: str, notes: str) -> dict[str, object]:
    base = f"https://github.com/{repo}/releases/download/v{version}"
    platforms = {}
    for platform, name in UPDATES.items():
        # All of them: the updater rejects the whole file over one incomplete entry, and a
        # release without one system would leave its users behind without a word.
        if not (folder / name).is_file():
            raise SystemExit(f"{name} is missing")
        signature = (folder / f"{name}.sig").read_text(encoding="utf-8").strip()
        platforms[platform] = {"url": f"{base}/{name}", "signature": signature}
    return {
        "version": version,
        "notes": notes,
        "pub_date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": platforms,
    }


def main() -> None:
    match sys.argv[1:]:
        case ["collect", bundle, out]:
            print("\n".join(collect(Path(bundle), Path(out))))
        case ["latest", folder, repo, version]:
            notes = notes_for(version, (REPO / "CHANGELOG.md").read_text(encoding="utf-8"))
            data = latest(Path(folder), repo, version, notes)
            (Path(folder) / "latest.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
            )
            (Path(folder) / "notes.md").write_text(notes + "\n", encoding="utf-8", newline="\n")
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
