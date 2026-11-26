"""Stands in for `codex exec` in the adapter tests: reads the prompt, prints a scripted
JSONL stream, writes the -o file, and can linger after the turn like the real CLI
does for 1-3 s (docs/spikes/codex-calls.local.md). The plan is a JSON file named by
FAKE_CODEX_PLAN; each call's arguments are appended to <plan>.argv.jsonl."""

import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
plan_path = Path(os.environ["FAKE_CODEX_PLAN"])
plan = json.loads(plan_path.read_text(encoding="utf-8"))
with plan_path.with_suffix(".argv.jsonl").open("a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
sys.stdin.read()
time.sleep(plan.get("before", 0))
for ev in plan.get("events", []):
    print(json.dumps(ev), flush=True)
if "-o" in args and plan.get("last_message") is not None:
    Path(args[args.index("-o") + 1]).write_text(plan["last_message"], encoding="utf-8")
time.sleep(plan.get("linger", 0))
sys.exit(plan.get("exit", 0))
