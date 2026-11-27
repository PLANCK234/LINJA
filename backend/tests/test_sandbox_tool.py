"""tools/sandbox: trying LINJA as a new user in Windows Sandbox. Only the files it prepares are
tested here; the sandbox itself is opened by a person."""

from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sandbox", REPO / "tools" / "sandbox" / "sandbox.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sandbox = load()


def test_a_run_has_the_installer_the_script_and_a_config(tmp_path: Path) -> None:
    setup = tmp_path / "LINJA_9.9.9_x64-setup.exe"
    setup.write_bytes(b"MZ")
    run = sandbox.prepare(setup, "port-taken", tmp_path / "runs & tests")
    assert (run / "in" / setup.name).read_bytes() == b"MZ"
    assert (run / "in" / "run.ps1").is_file()
    assert (run / "out").is_dir()
    config = ET.parse(run / "linja-port-taken.wsb").getroot()
    folders = {m.findtext("SandboxFolder"): m for m in config.iter("MappedFolder")}
    assert folders[r"C:\linja\in"].findtext("ReadOnly") == "true"  # the installer cannot be changed
    assert folders[r"C:\linja\out"].findtext("ReadOnly") == "false"
    assert Path(folders[r"C:\linja\out"].findtext("HostFolder") or "") == run / "out"  # & survives
    assert config.findtext("LogonCommand/Command", "").endswith(r"C:\linja\in\run.ps1 -Scenario port-taken")
    assert config.findtext("ClipboardRedirection") == "Disable"


def test_without_an_installer_it_says_how_to_get_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sandbox, "BUNDLE", tmp_path / "nothing")
    assert sandbox.main(["--out", str(tmp_path / "runs"), "--no-open"]) == 2
    assert "No installer" in capsys.readouterr().out
