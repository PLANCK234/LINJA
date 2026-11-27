"""Try LINJA as a brand-new user in Windows Sandbox: a clean Windows every time, gone when closed.

    uv run --no-project --python 3.12 tools/sandbox/sandbox.py                  # newest installer, fresh start
    uv run --no-project --python 3.12 tools/sandbox/sandbox.py --scenario port-taken
    uv run --no-project --python 3.12 tools/sandbox/sandbox.py --installer path/to/setup.exe --no-open

Inside the sandbox, run.ps1 installs LINJA silently, starts it, waits for the backend, takes
screenshots and copies the backend's log; everything lands in <out>/<run>/out on this computer
(result.json first). Needs the Windows feature "Windows Sandbox" (Containers-DisposableClientVM),
which takes one restart to switch on. Format of the .wsb file: Microsoft Learn, "Use and configure
Windows Sandbox" (checked 2026-11-26)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BUNDLE = REPO / "apps" / "desktop" / "src-tauri" / "target" / "release" / "bundle" / "nsis"
SANDBOX_EXE = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsSandbox.exe"
SCENARIOS = ("fresh", "port-taken")
IN, OUT = r"C:\linja\in", r"C:\linja\out"


def newest_installer() -> Path | None:
    found = sorted(BUNDLE.glob("*-setup.exe"), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def wsb(host_in: Path, host_out: Path, scenario: str) -> str:
    """The sandbox's configuration: the installer read-only, results writable, run.ps1 at logon."""
    command = f"powershell.exe -NoProfile -ExecutionPolicy Bypass -File {IN}\\run.ps1 -Scenario {scenario}"
    return f"""<Configuration>
  <Networking>Default</Networking>
  <ClipboardRedirection>Disable</ClipboardRedirection>
  <MemoryInMB>4096</MemoryInMB>
  <MappedFolders>
    <MappedFolder>
      <HostFolder>{escape(str(host_in))}</HostFolder>
      <SandboxFolder>{IN}</SandboxFolder>
      <ReadOnly>true</ReadOnly>
    </MappedFolder>
    <MappedFolder>
      <HostFolder>{escape(str(host_out))}</HostFolder>
      <SandboxFolder>{OUT}</SandboxFolder>
      <ReadOnly>false</ReadOnly>
    </MappedFolder>
  </MappedFolders>
  <LogonCommand>
    <Command>{escape(command)}</Command>
  </LogonCommand>
</Configuration>
"""


def prepare(installer: Path, scenario: str, root: Path) -> Path:
    run = root / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{scenario}"
    (run / "in").mkdir(parents=True)
    (run / "out").mkdir()
    shutil.copy2(installer, run / "in" / installer.name)
    shutil.copy2(HERE / "run.ps1", run / "in" / "run.ps1")
    (run / f"linja-{scenario}.wsb").write_text(wsb(run / "in", run / "out", scenario), "utf-8")
    return run


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--installer", type=Path, help="the Windows setup.exe (default: the newest one built)")
    ap.add_argument("--scenario", choices=SCENARIOS, default="fresh")
    ap.add_argument("--out", type=Path, default=Path(REPO.anchor) / "LINJA_sandbox", help="where runs are kept")
    ap.add_argument("--no-open", action="store_true", help="only prepare the files")
    ap.add_argument("--wait", type=int, default=900, help="seconds to wait for the result")
    args = ap.parse_args(argv)

    installer = args.installer or newest_installer()
    if installer is None or not installer.is_file():
        print(f"No installer found in {BUNDLE}. Build one first (docs: RELEASING), or pass --installer.")
        return 2
    run = prepare(installer.resolve(), args.scenario, args.out.resolve())
    config = run / f"linja-{args.scenario}.wsb"
    print(f"Prepared {run}\n  installer: {installer.name}\n  scenario:  {args.scenario}")
    if args.no_open:
        print(f"Open {config} to start it.")
        return 0
    if sys.platform != "win32" or not SANDBOX_EXE.exists():
        print(
            "Windows Sandbox is not switched on. As administrator, run\n"
            '  Enable-WindowsOptionalFeature -FeatureName "Containers-DisposableClientVM" -All -Online\n'
            f"restart, then open {config}."
        )
        return 3
    os.startfile(config)  # type: ignore[attr-defined]  # Windows only, checked above
    result = run / "out" / "result.json"
    print("Sandbox started; waiting for the result (close the sandbox window afterwards).")
    deadline = time.monotonic() + args.wait
    while time.monotonic() < deadline:
        if result.exists():
            try:
                data = json.loads(result.read_text("utf-8-sig"))
            except ValueError:
                time.sleep(2)  # still being written
                continue
            print(json.dumps(data, ensure_ascii=False, indent=2))
            print(f"Screenshots and logs: {run / 'out'}")
            return 0 if data.get("backend_ready") else 1
        time.sleep(3)
    print(f"No result after {args.wait} s; look in {run / 'out'} (run.log).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
