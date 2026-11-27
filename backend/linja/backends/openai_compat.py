"""OpenAI-compatible chat API backend: DeepSeek, Doubao (Volcengine Ark) and any other
OpenAI-compatible endpoint (ARCHITECTURE §8; interfaces checked in
docs/spikes/openai-compat.local.md).

Chat: one request; structured output via ``response_format: json_object`` with the
JSON Schema spelled out in the prompt, then validated by LINJA (both providers
document json_object; their schema modes differ). Blank or invalid JSON is retried
once.

Solver: LINJA's own tool loop. The model may list, read and write files inside the
run directory (never ``source/`` or ``materials/``) and run allowlisted programs
there with a timeout. Network access cannot be cut at this layer (an allowlisted
interpreter can do anything); ARCHITECTURE §15 records this as a residual risk.

Standard library only (AGENTS.md: no new dependencies).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from linja.backends import Activity, BackendError, ChatResult, SolverResult, Usage
from linja.backends.schema_check import validate

# (url, headers, body, timeout) -> (status, body)
Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]

MAX_STEPS = 80
MAX_TOOL_OUTPUT = 8_000
MAX_READ = 100_000
MAX_COMMAND_S = 300
ALLOWED_PROGRAMS = {
    "python", "python3", "py", "pytest", "latexmk", "pdflatex", "xelatex", "lualatex", "bibtex", "biber",
    "node", "java", "javac", "gcc", "g++", "clang", "clang++", "make", "rscript", "julia", "jupyter", "pandoc",
}  # fmt: skip
READ_ONLY_DIRS = ("source", "materials")


@dataclass
class Provider:
    kind: str
    base_url: str
    model: str
    max_tokens: int = 16_384
    json_mode: str = "prompt"  # "json_object" only where the provider documents it
    token_param: str = "max_tokens"
    # How this provider searches the web, for the Searcher only (docs/spikes/openai-compat.local.md,
    # 2026-11-26): "web_search_options" (Doubao), "deepseek_tools" (DeepSeek), "gemini_native"
    # (Gemini's own generateContent with google_search), "" (cannot).
    search: str = ""
    key_optional: bool = False  # a model on this computer or the student's own server


class SearchUnavailable(BackendError):
    """The provider refused the web search (not enabled, wrong model): ask again without it."""


_FENCE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def json_in(text: str) -> Any:
    """The JSON object in a reply. Real models often wrap it in a code block or add a line
    before it; the object itself is still validated against the schema afterwards."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = _FENCE.search(text)
    if m:
        return json.loads(m.group(1))
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        return json.loads(text[start : end + 1])
    return json.loads(text)  # raises with the original message


def urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise BackendError(f"cannot reach the AI service: {getattr(err, 'reason', err)}") from err


def _usage(raw: dict[str, Any] | None) -> Usage:
    u = raw or {}
    return Usage(
        int(u.get("prompt_tokens", 0) or 0),
        int(((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or u.get("prompt_cache_hit_tokens", 0) or 0),
        int(u.get("completion_tokens", 0) or 0),
        int(((u.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0),
    )


class OpenAICompatBackend:
    """One provider and model. ``key`` is read lazily from the keychain so a missing
    key fails the call with a clear message instead of breaking start-up."""

    def __init__(
        self,
        provider: Provider,
        key: Callable[[], str | None],
        model: str | None = None,
        timeout_s: int = 600,
        transport: Transport = urllib_transport,
        search: bool = False,
        effort: str = "",
    ) -> None:
        self.provider = provider
        # OpenAI's reasoning_effort, sent only when chosen; dropped if a model refuses it.
        self.effort = effort
        # The Searcher's backend searches the web where the provider can (REQUIREMENTS §4.1).
        self.search = search and bool(provider.search)
        self.name = provider.kind
        self.model = model or provider.model or None
        self._key = key
        self.timeout_s = timeout_s
        self._transport = transport

    # -------------------------------------------------------------- requests

    def _key_and_model(self) -> str:
        key = self._key() or ""
        if not key and not self.provider.key_optional:
            raise BackendError(f"no API key for {self.name}: add it in Settings > AI")
        if not self.model:
            raise BackendError(f"no model set for {self.name}: choose one in Settings > AI")
        return key

    def _post(self, payload: dict[str, Any], searching: bool = False) -> dict[str, Any]:
        key = self._key_and_model()
        url = self.provider.base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        limit = {self.provider.token_param: self.provider.max_tokens}
        extra = {"reasoning_effort": self.effort} if self.effort and self.provider.kind == "openai" else {}
        body = json.dumps({"model": self.model, **limit, **extra, **payload}).encode()
        status, raw = self._transport(url, headers, body, float(self.timeout_s))
        if extra and status == 400 and b"reasoning_effort" in raw:
            self.effort = ""  # this model does not think in steps: ask again without it
            body = json.dumps({"model": self.model, **limit, **payload}).encode()
            status, raw = self._transport(url, headers, body, float(self.timeout_s))
        if searching and 400 <= status < 500:
            raise SearchUnavailable(
                f"{self.name} refused the web search (HTTP {status}): {raw[:300].decode('utf-8', 'replace')}"
            )
        try:
            data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
        except json.JSONDecodeError:
            data = {}
        if status >= 400:
            err = data.get("error") if isinstance(data, dict) else None
            msg = err.get("message") if isinstance(err, dict) else raw[:300].decode("utf-8", errors="replace")
            raise BackendError(f"{self.name} returned HTTP {status}: {msg}")
        if not isinstance(data, dict) or not data.get("choices"):
            raise BackendError(f"{self.name} returned no answer")
        return data

    # ------------------------------------------------------------------ chat

    def _search_extra(self) -> dict[str, Any]:
        """What makes a chat request search the web, by provider (official docs, 2026-11-26)."""
        if self.provider.search == "web_search_options":
            return {"web_search_options": {}}
        if self.provider.search == "deepseek_tools":
            return {"tools": [{"type": "deepseek_web_search"}, {"type": "deepseek_read_url"}]}
        return {}

    def _gemini_search(self, prompt: str) -> tuple[str, Usage]:
        """Gemini's own API with Google Search: its OpenAI layer searches only for images."""
        key = self._key_and_model()
        base = self.provider.base_url.rstrip("/").removesuffix("/openai")
        url = f"{base}/models/{self.model}:generateContent"
        headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
        body = json.dumps(
            {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]}
        ).encode()
        status, raw = self._transport(url, headers, body, float(self.timeout_s))
        if 400 <= status < 500:
            raise SearchUnavailable(
                f"gemini refused the web search (HTTP {status}): {raw[:300].decode('utf-8', 'replace')}"
            )
        if status >= 400:
            raise BackendError(f"gemini returned HTTP {status}: {raw[:300].decode('utf-8', 'replace')}")
        data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        u = data.get("usageMetadata") or {}
        usage = Usage(
            int(u.get("promptTokenCount", 0) or 0),
            int(u.get("cachedContentTokenCount", 0) or 0),
            int(u.get("candidatesTokenCount", 0) or 0) + int(u.get("thoughtsTokenCount", 0) or 0),
            int(u.get("thoughtsTokenCount", 0) or 0),
        )
        if not text.strip():
            raise BackendError("gemini returned no answer")
        return text.strip(), usage

    def _ask(self, messages: list[dict[str, Any]], structured: bool) -> tuple[str, Usage]:
        """One answer to the conversation so far, searching the web when this is the Searcher."""
        if self.search and self.provider.search == "gemini_native":
            joined = (
                "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
                if len(messages) > 1
                else messages[0]["content"]
            )
            return self._gemini_search(joined)
        if self.search:
            data = self._post({"messages": messages, **self._search_extra()}, searching=True)
        else:
            mode = (
                {"response_format": {"type": "json_object"}}
                if structured and self.provider.json_mode == "json_object"
                else {}
            )
            data = self._post({"messages": messages, **mode})
        return str(data["choices"][0]["message"].get("content") or "").strip(), _usage(data.get("usage"))

    def complete(
        self, prompt: str, schema: dict[str, Any] | None = None, images: list[Path] | None = None
    ) -> ChatResult:
        if images:
            # The OpenAI chat format for pictures (data URLs); a model that cannot see says so.
            import base64

            parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            for img in images:
                kind = "jpeg" if img.suffix.lower() in (".jpg", ".jpeg") else img.suffix.lower().lstrip(".")
                url = f"data:image/{kind};base64,{base64.b64encode(img.read_bytes()).decode()}"
                parts.append({"type": "image_url", "image_url": {"url": url}})
            data = self._post({"messages": [{"role": "user", "content": parts}]})
            text = str(data["choices"][0]["message"].get("content") or "").strip()
            return ChatResult(text, None, _usage(data.get("usage")))
        if schema is None:
            text, usage = self._ask([{"role": "user", "content": prompt}], structured=False)
            return ChatResult(text, None, usage)
        ask = (
            f"{prompt}\n\nReply with one JSON object only (json), no prose, matching this JSON Schema:\n"
            f"```json\n{json.dumps(schema, ensure_ascii=False)}\n```"
        )
        messages: list[dict[str, Any]] = [{"role": "user", "content": ask}]
        total = Usage()
        problem = ""
        for _ in range(2):  # one retry with the reason, as ARCHITECTURE §7 allows
            text, usage = self._ask(messages, structured=True)
            total.add(usage)
            try:
                obj = json_in(text)
                errors = validate(obj, schema)
                if not errors:
                    return ChatResult(text, obj, total)
                problem = "; ".join(errors[:5])
            except json.JSONDecodeError as err:
                problem = f"not JSON: {err}" if text else "empty reply"
            messages = [
                *messages,
                {"role": "assistant", "content": text or " "},
                {"role": "user", "content": f"That was not valid ({problem}). Reply again with the JSON object only."},
            ]
        raise BackendError(f"structured output failed validation: {problem}")

    # ---------------------------------------------------------------- solver

    def run(
        self, workdir: Path, prompt: str, timeout_s: int, log_dir: Path, on_activity: Activity | None = None
    ) -> SolverResult:
        log_dir.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        tools = ToolBox(workdir, on_activity)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SOLVER_SYSTEM},
            {"role": "user", "content": prompt},
        ]
        usage = Usage()
        log = (log_dir / "events.jsonl").open("w", encoding="utf-8")
        final = ""
        try:
            for step in range(MAX_STEPS):
                if time.monotonic() - started > timeout_s:
                    return SolverResult(None, True, time.monotonic() - started, usage)
                try:
                    data = self._post({"messages": messages, "tools": TOOL_SPECS, "tool_choice": "auto"})
                except BackendError as err:
                    return SolverResult(1, False, time.monotonic() - started, usage, str(err))
                usage.add(_usage(data.get("usage")))
                msg = data["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                echo: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
                if msg.get("reasoning_content"):
                    echo["reasoning_content"] = msg["reasoning_content"]  # DeepSeek wants it back in the turn
                if calls:
                    echo["tool_calls"] = calls
                if calls and msg.get("content"):
                    tools.tell("note", str(msg["content"]))  # what it says it is about to do
                messages.append(echo)
                log.write(json.dumps({"step": step, "content": (msg.get("content") or "")[:2000],
                                      "tool_calls": [c.get("function", {}).get("name") for c in calls]},
                                     ensure_ascii=False) + "\n")  # fmt: skip
                if not calls:
                    final = str(msg.get("content") or "")
                    break
                for call in calls:
                    fn = call.get("function") or {}
                    result = tools.call(str(fn.get("name")), str(fn.get("arguments") or "{}"))
                    messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": result})
            else:
                final = "step limit reached"
        finally:
            log.close()
        (log_dir / "last_message.txt").write_text(final, encoding="utf-8")
        return SolverResult(0, False, time.monotonic() - started, usage)


SOLVER_SYSTEM = (
    "You are the Solver of LINJA working in a sandboxed folder through tools. Use list_files, read_file, "
    "write_file and run_command. Write deliverables under out/ and finish by writing status.json exactly as "
    "the task's output contract says, then reply with a one-line summary and no tool call."
)

TOOL_SPECS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "list_files", "description": "List files under a folder of the working directory.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a file (text; PDF and DOCX return their text). Use offset for long files.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "Create or replace a text file (not under source/ or materials/).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                       "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "run_command",
        "description": "Run one allowed program (python, pytest, latexmk, pdflatex, xelatex, node, java, gcc, "
                       "make, Rscript, julia, pandoc, ...) in the working directory. No shell features.",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"},
                                                        "timeout_s": {"type": "integer"}},
                       "required": ["command"]}}},
]  # fmt: skip


class ToolBox:
    """The Solver's hands, confined to one folder (ARCHITECTURE §8, §15)."""

    def __init__(self, root: Path, on_activity: Activity | None = None) -> None:
        self.root = root.resolve()
        self.on_activity = on_activity

    def tell(self, kind: str, text: str) -> None:
        """A work-log line (ARCHITECTURE §8 Solver 的进度); never fails the tool."""
        if self.on_activity is None:
            return
        try:
            self.on_activity(kind, text)
        except Exception:  # noqa: BLE001 - the work log must never stop the Solver
            return

    def _inside(self, rel: str) -> Path:
        path = (self.root / (rel or ".")).resolve()
        if not path.is_relative_to(self.root):
            raise PermissionError(f"{rel} is outside the working directory")
        return path

    def call(self, name: str, arguments: str) -> str:
        try:
            args = json.loads(arguments or "{}")
            if not isinstance(args, dict):
                raise TypeError("arguments must be an object")
            if name == "list_files":
                return self.list_files(str(args.get("path") or "."))
            if name == "read_file":
                return self.read_file(str(args["path"]), int(args.get("offset") or 0))
            if name == "write_file":
                return self.write_file(str(args["path"]), str(args["content"]))
            if name == "run_command":
                return self.run_command(str(args["command"]), int(args.get("timeout_s") or 120))
            return f"error: unknown tool {name}"
        except Exception as err:  # noqa: BLE001 - tool errors go back to the model, not up the stack
            return f"error: {type(err).__name__}: {err}"[:MAX_TOOL_OUTPUT]

    def list_files(self, rel: str) -> str:
        base = self._inside(rel)
        lines = []
        for p in sorted(base.rglob("*")):
            if any(part in ("__pycache__", ".git", "node_modules") for part in p.parts):
                continue
            lines.append(f"{p.relative_to(self.root).as_posix()}{'/' if p.is_dir() else ''}")
            if len(lines) >= 500:
                lines.append("[... more]")
                break
        return "\n".join(lines) or "(empty)"

    def read_file(self, rel: str, offset: int = 0) -> str:
        path = self._inside(rel)
        if path.suffix.lower() in (".pdf", ".docx"):
            from linja.workspace.extract import extract_text

            text = extract_text(path).text
        else:
            raw = path.read_bytes()
            if b"\0" in raw[:4096]:
                return f"(binary file, {len(raw)} bytes)"
            text = raw.decode("utf-8", errors="replace")
        piece = text[offset : offset + MAX_READ]
        more = (
            f"\n[... {len(text) - offset - len(piece)} more characters; read with offset]"
            if offset + len(piece) < len(text)
            else ""
        )
        return piece + more

    def write_file(self, rel: str, content: str) -> str:
        path = self._inside(rel)
        first = path.relative_to(self.root).parts[:1]
        if first and first[0] in READ_ONLY_DIRS:
            raise PermissionError(f"{first[0]}/ is read-only")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self.tell("file", path.relative_to(self.root).as_posix())
        return f"wrote {path.relative_to(self.root).as_posix()} ({len(content)} characters)"

    def run_command(self, command: str, timeout_s: int) -> str:
        argv = shlex.split(command, posix=os.name != "nt")
        argv = [a.strip('"') for a in argv]
        if not argv:
            raise ValueError("empty command")
        program = Path(argv[0]).stem.lower()
        if program not in ALLOWED_PROGRAMS:
            raise PermissionError(f"{argv[0]} is not an allowed program")
        exe = shutil.which(argv[0])
        if exe is None:
            raise FileNotFoundError(f"{argv[0]} is not installed")
        self.tell("command", command)
        try:
            proc = subprocess.run(
                [exe, *argv[1:]],
                cwd=self.root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(1, min(timeout_s, MAX_COMMAND_S)),
                check=False,
                stdin=subprocess.DEVNULL,
                # No console window flashing up when LINJA runs under the desktop shell.
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            return f"timed out after {min(timeout_s, MAX_COMMAND_S)} s"
        out = (proc.stdout or "")[-MAX_TOOL_OUTPUT:]
        err = (proc.stderr or "")[-MAX_TOOL_OUTPUT // 2 :]
        return f"exit code {proc.returncode}\n--- stdout ---\n{out}\n--- stderr ---\n{err}"
