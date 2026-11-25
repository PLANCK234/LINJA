"""The scripts behind a release (ARCHITECTURE §14.1)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, REPO / "tools" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


assets, version = load("release_assets"), load("version")


def make(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_every_system_is_in_the_update_file(tmp_path: Path) -> None:
    out = tmp_path / "out"
    made = {
        "nsis/LINJA_1.2.0_x64-setup.exe": True,
        "dmg/LINJA_1.2.0_universal.dmg": False,
        "macos/LINJA.app.tar.gz": True,
        "appimage/LINJA_1.2.0_amd64.AppImage": True,
        "deb/LINJA_1.2.0_amd64.deb": False,
    }
    for name, signed in made.items():
        make(tmp_path / name)
        if signed:
            make(tmp_path / f"{name}.sig", f"sig of {name}\n")
    assert sorted(assets.collect(tmp_path, out)) == sorted(assets.NAMES.values())
    data = assets.latest(out, "owner/linja", "1.2.0", "Fixed things")
    assert set(data["platforms"]) == {"windows-x86_64", "darwin-aarch64", "darwin-x86_64", "linux-x86_64"}
    win = data["platforms"]["windows-x86_64"]
    assert win["url"] == "https://github.com/owner/linja/releases/download/v1.2.0/LINJA-windows-x64-setup.exe"
    assert win["signature"] == "sig of nsis/LINJA_1.2.0_x64-setup.exe"
    (out / "LINJA-linux-x64.AppImage").unlink()
    with pytest.raises(SystemExit, match="missing"):
        assets.latest(out, "owner/linja", "1.2.0", "")


def test_an_unsigned_update_is_refused(tmp_path: Path) -> None:
    make(tmp_path / "nsis" / "LINJA_1.2.0_x64-setup.exe")
    with pytest.raises(SystemExit, match="not signed"):
        assets.collect(tmp_path, tmp_path / "out")
    with pytest.raises(SystemExit, match="nothing"):
        assets.collect(tmp_path / "empty", tmp_path / "out")


def test_the_changelog_has_a_section_for_this_version() -> None:
    text = "# Changelog\n\n## 0.2.0\n\n- New\n\n## 0.1.0\n\n- First\n"
    assert assets.notes_for("0.2.0", text) == "- New"
    assert assets.notes_for("0.1.0", text) == "- First"
    with pytest.raises(SystemExit):
        assets.notes_for("0.3.0", text)
    found = set(version.current().values())
    assert len(found) == 1
    assert assets.notes_for(found.pop(), (REPO / "CHANGELOG.md").read_text("utf-8"))


def test_the_download_page_offers_what_is_released() -> None:
    page = (REPO / "site" / "index.html").read_text("utf-8")
    for name in assets.NAMES.values():
        assert name in page or name.endswith(".app.tar.gz")
    assert "http" not in page.replace("https://github.com/", "")  # no trackers, no outside files


def test_setting_the_version_changes_every_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in version.PLACES:
        make(tmp_path / name, (REPO / name).read_text("utf-8"))
    monkeypatch.setattr(version, "REPO", tmp_path)
    version.set_version("9.8.7")
    assert set(version.current().values()) == {"9.8.7"}
    lock = json.loads((tmp_path / "apps/web/package-lock.json").read_text("utf-8"))
    assert lock["version"] == lock["packages"][""]["version"] == "9.8.7"
