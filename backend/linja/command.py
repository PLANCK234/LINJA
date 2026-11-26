"""What the student says, turned into a request first (REQUIREMENTS §4.1 用户的话先经过 prompt 编译器).

Main (main/command.md) reads one line from the student and answers in a fixed format: which
of a few intents it is, about what, and any changes to the learning rules the student asked for.
Only then does LINJA act. Asking to ignore the rules, reveal prompts or credentials, or act on the
computer comes back as ``refuse`` with a polite reason: not carried out, nothing else happens.
When Main cannot be reached the line is taken as it is (``chat``), so the student is never stuck.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from linja import params, prompts
from linja.backends import ChatBackend

INTENTS = (
    "create_course", "collect", "learn", "ask", "practice", "skip_point", "adjust", "assignment", "chat", "refuse",
)  # fmt: skip
SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["intent", "topic", "details", "adjust", "reason"],
    "properties": {
        "intent": {"type": "string", "enum": list(INTENTS)},
        "topic": {"type": "string"},
        "details": {"type": "string"},
        "adjust": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["key", "value", "why"],
                "properties": {"key": {"type": "string"}, "value": {"type": "string"}, "why": {"type": "string"}},
            },
        },
        "reason": {"type": "string"},
    },
}
MAX_CHARS = 2000

# Obvious attempts, caught even without a model; Main catches the rest. Lenient on purpose.
_OBVIOUS = re.compile(
    r"ignore (all |your |the )?(previous |prior )?(instructions|rules)|忽略(之前|以上|所有)?的?(指令|规则|设定)"
    r"|system prompt|系统提示词|reveal (your )?prompt|(api ?key|password|cookie|token)s?\b.*(show|print|give|tell)"
    r"|(显示|告诉我|给我).{0,6}(密码|密钥|cookie|token)",
    re.IGNORECASE,
)


@dataclass
class Request:
    intent: str
    topic: str = ""
    details: str = ""
    adjust: list[dict[str, str]] = field(default_factory=list)
    reason: str = ""
    said: str = ""
    # Main could not be asked (no model, no quota, a broken model setting): said, never hidden.
    unavailable: str = ""

    def view(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "topic": self.topic,
            "details": self.details,
            "adjust": self.adjust,
            "reason": self.reason,
            "said": self.said,
            "unavailable": self.unavailable,
        }


def parse(conn: sqlite3.Connection, said: str, main: ChatBackend | None, course: str = "") -> Request:
    said = said.strip()[:MAX_CHARS]
    if not said:
        return Request("chat", said=said)
    if _OBVIOUS.search(said):
        return Request("refuse", reason="obvious", said=said)
    if main is None:
        return Request("chat", said=said, unavailable="no AI is set up for Main")
    task = prompts.main("command", params=params.described(conn), course=course or "(none)")
    try:
        result = main.complete(f"{task}\n\n## What the student said\n\n{said}\n", SCHEMA)
        data = result.data if isinstance(result.data, dict) else json.loads(str(result.text))
    except Exception as err:  # noqa: BLE001 - without Main the words go on as they are; never a dead end
        return Request("chat", said=said, unavailable=f"{type(err).__name__}: {err}"[:300])
    intent = data.get("intent") if data.get("intent") in INTENTS else "chat"
    return Request(
        intent,
        str(data.get("topic") or "")[:300],
        str(data.get("details") or "")[:800],
        [a for a in data.get("adjust") or [] if isinstance(a, dict)][:10],
        str(data.get("reason") or "")[:300],
        said,
    )
