"""M0 spike: read-only Canvas sync with either an access token (L1) or a browser
session cookie (L2).

Answers ROADMAP M0 items 1 and 2: can we list courses, assignments, rubrics and
download an attachment, and does the same code work when authenticated by cookie?

Safety properties (AGENTS.md rules 2 and 9):

* Only GET is ever sent. There is no code path that writes to Canvas.
* The secret is read from an environment variable or an interactive prompt, never
  from argv or a file, and is never printed or written. ``evidence.json`` records
  cookie *names* only.
* Credentials are attached only to requests whose origin equals ``--base-url``.
  Redirects are followed manually so file downloads that bounce to a storage host
  do not carry the token or cookie there.
* Downloaded course content goes to ``--out`` (default ``~/LINJA-spike``), outside
  the repository. Never commit it.

Standard library only. Throwaway code: see docs/spikes/m0-canvas.md.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode, urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_reader

API = "/api/v1"
MAX_REDIRECTS = 5
TIMEOUT_S = 30
USER_AGENT = "LINJA-spike/0 (+read-only)"
# Canvas has been observed (not documented, see spike notes) to prefix JSON with
# this when the request is cookie-authenticated, as an anti-JSON-hijacking guard.
JSON_HIJACK_PREFIX = b"while(1);"

AuthKind = Literal["token", "cookie"]
ENV_VARS: dict[AuthKind, str] = {"token": "LINJA_CANVAS_TOKEN", "cookie": "LINJA_CANVAS_COOKIE"}


class CanvasError(Exception):
    """Raised with a message that says what happened and what to do next."""


# ---------------------------------------------------------------------- transport


@dataclass
class Response:
    status: int
    headers: dict[str, str]  # lower-cased names
    body: bytes
    url: str


Transport = Callable[[str, dict[str, str]], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def urllib_transport(url: str, headers: dict[str, str]) -> Response:
    """Single GET, no redirect following, no retries."""
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _opener.open(req, timeout=TIMEOUT_S) as resp:
            return Response(resp.status, _lower(resp.headers.items()), resp.read(), url)
    except urllib.error.HTTPError as err:
        return Response(err.code, _lower(err.headers.items()), err.read(), url)
    except urllib.error.URLError as err:
        raise CanvasError(
            f"network error for {_safe_url(url)}: {err.reason}. Check the base URL and connection."
        ) from err


def _lower(items: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in items:
        key = k.lower()
        out[key] = f"{out[key]}, {v}" if key in out else v
    return out


def _safe_url(url: str) -> str:
    """Drop the query string: download URLs may carry signed parameters."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}{p.path}"


# ------------------------------------------------------------------------- helpers


def parse_link_header(value: str | None) -> dict[str, str]:
    """Parse RFC 8288 Link header as documented in Canvas file.pagination.html."""
    rels: dict[str, str] = {}
    if not value:
        return rels
    for part in value.split(","):
        m = re.match(r"\s*<([^>]+)>\s*;(.*)", part)
        if not m:
            continue
        rel = re.search(r'rel\s*=\s*"?([^";]+)"?', m.group(2))
        if rel:
            for name in rel.group(1).split():
                rels[name] = m.group(1)
    return rels


def normalize_cookie(raw: str) -> str:
    raw = raw.strip()
    if raw.lower().startswith("cookie:"):
        raw = raw[len("cookie:") :].strip()
    return raw


def cookie_names(cookie: str) -> list[str]:
    return sorted({p.split("=", 1)[0].strip() for p in cookie.split(";") if "=" in p})


_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def safe_filename(name: str, max_len: int = 120) -> str:
    """Cross-platform safe file name (Windows is the strictest)."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().rstrip(". ")
    if not name:
        name = "file"
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.upper() in _WIN_RESERVED:
        stem = f"_{stem}"
    ext = ext[:16]
    stem = stem[: max_len - len(ext) - 1] if ext else stem[:max_len]
    return f"{stem}.{ext}" if ext else stem


def unique_path(path: Path) -> Path:
    """Never overwrite: append -2, -3, ... (AGENTS.md rule 10 spirit)."""
    if not path.exists():
        return path
    for i in range(2, 10_000):
        candidate = path.with_name(f"{path.stem}-{i}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise CanvasError(f"too many files named like {path.name}")


# -------------------------------------------------------------------------- client


@dataclass
class Evidence:
    """Structural facts only. Safe to paste into docs/spikes: no names, no content,
    no secrets."""

    auth_kind: str
    host: str
    cookie_names: list[str] = field(default_factory=list)
    requests: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def record(self, label: str, resp: Response, **extra: Any) -> None:
        self.requests.append(
            {
                "endpoint": label,
                "status": resp.status,
                "content_type": resp.headers.get("content-type", "").split(";")[0],
                "while1_prefix": resp.body.startswith(JSON_HIJACK_PREFIX),
                "x_request_cost": resp.headers.get("x-request-cost"),
                "x_rate_limit_remaining": resp.headers.get("x-rate-limit-remaining"),
                **extra,
            }
        )


class CanvasClient:
    def __init__(
        self,
        base_url: str,
        auth_kind: AuthKind,
        secret: str,
        transport: Transport = urllib_transport,
    ) -> None:
        p = urlsplit(base_url)
        if p.scheme != "https" or not p.netloc:
            raise CanvasError("--base-url must look like https://school.instructure.com")
        self.origin = f"{p.scheme}://{p.netloc}".lower()
        self.auth_kind = auth_kind
        self._secret = secret.strip() if auth_kind == "token" else normalize_cookie(secret)
        if not self._secret:
            raise CanvasError(f"empty {auth_kind}. Provide it via {ENV_VARS[auth_kind]} or the prompt.")
        self._transport = transport
        self.evidence = Evidence(auth_kind=auth_kind, host=p.netloc)
        if auth_kind == "cookie":
            self.evidence.cookie_names = cookie_names(self._secret)

    def __repr__(self) -> str:  # keep the secret out of tracebacks and debuggers
        return f"CanvasClient(origin={self.origin!r}, auth_kind={self.auth_kind!r})"

    def _auth_headers(self) -> dict[str, str]:
        if self.auth_kind == "token":
            return {"Authorization": f"Bearer {self._secret}"}
        return {"Cookie": self._secret}

    def is_own_origin(self, url: str) -> bool:
        p = urlsplit(url)
        return f"{p.scheme}://{p.netloc}".lower() == self.origin

    def get(self, url: str, label: str, accept: str = "application/json") -> Response:
        """GET with manual redirects. Credentials only go to our own origin."""
        hops: list[str] = []
        for _ in range(MAX_REDIRECTS + 1):
            headers = {"Accept": accept, "User-Agent": USER_AGENT}
            if self.is_own_origin(url):
                headers.update(self._auth_headers())
            resp = self._transport(url, headers)
            if resp.status in (301, 302, 303, 307, 308) and "location" in resp.headers:
                nxt = urljoin(url, resp.headers["location"])
                hops.append(urlsplit(nxt).netloc + ("" if self.is_own_origin(nxt) else " (no credentials)"))
                if self.is_own_origin(nxt) and urlsplit(nxt).path.startswith("/login"):
                    self.evidence.record(label, resp, redirects=hops)
                    raise CanvasError(
                        f"{label}: redirected to the login page. The {self.auth_kind} was not accepted; "
                        "log in again in the browser and copy a fresh value."
                    )
                url = nxt
                continue
            self.evidence.record(label, resp, redirects=hops)
            self._raise_for_status(resp, label)
            return resp
        raise CanvasError(f"{label}: more than {MAX_REDIRECTS} redirects; stopping.")

    def _raise_for_status(self, resp: Response, label: str) -> None:
        if resp.status < 400:
            return
        if resp.status == 401:
            hint = (
                "Token invalid, expired or revoked; generate a new one in Canvas > Account > Settings."
                if self.auth_kind == "token"
                else "Session cookie not accepted for /api/v1. Copy a fresh Cookie header; if it still "
                "fails, record 'cookie auth not usable' in the spike notes."
            )
            raise CanvasError(f"{label}: HTTP 401. {hint}")
        if resp.status == 403:
            raise CanvasError(f"{label}: HTTP 403 forbidden. This account may lack access to this object.")
        if resp.status == 429:
            raise CanvasError(f"{label}: HTTP 429 rate limited. Wait a minute and run again.")
        raise CanvasError(f"{label}: HTTP {resp.status} from {_safe_url(resp.url)}.")

    def get_json(self, path_or_url: str, label: str, params: dict[str, Any] | None = None) -> Any:
        url = path_or_url if path_or_url.startswith("http") else self.origin + path_or_url
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params, doseq=True)
        resp = self.get(url, label)
        ctype = resp.headers.get("content-type", "")
        if "json" not in ctype:
            raise CanvasError(
                f"{label}: expected JSON but got '{ctype or 'no content-type'}'. "
                f"The {self.auth_kind} is probably not authenticated for the API."
            )
        body = resp.body
        body = body.removeprefix(JSON_HIJACK_PREFIX)
        try:
            return json.loads(body)
        except json.JSONDecodeError as err:
            raise CanvasError(f"{label}: response is not valid JSON ({err}).") from err

    def get_paginated(self, path: str, label: str, params: dict[str, Any] | None = None) -> list[Any]:
        items: list[Any] = []
        url: str | None = self.origin + path + "?" + urlencode({**(params or {}), "per_page": 100}, doseq=True)
        pages = 0
        while url:
            pages += 1
            resp = self.get(url, f"{label} p{pages}")
            body = resp.body.removeprefix(JSON_HIJACK_PREFIX)
            if "json" not in resp.headers.get("content-type", ""):
                raise CanvasError(f"{label}: expected JSON; the {self.auth_kind} is probably not authenticated.")
            page = json.loads(body)
            if not isinstance(page, list):
                raise CanvasError(f"{label}: expected a JSON list, got {type(page).__name__}.")
            items.extend(page)
            nxt = parse_link_header(resp.headers.get("link")).get("next")
            if nxt and not self.is_own_origin(nxt):
                raise CanvasError(f"{label}: pagination link points to another host; refusing to follow.")
            url = nxt
        return items

    # ---- Canvas operations (all read-only)

    def list_courses(self) -> list[dict[str, Any]]:
        return self.get_paginated(
            f"{API}/courses", "GET /courses", {"enrollment_state": "active", "include[]": ["term"]}
        )

    def list_assignments(self, course_id: int | str) -> list[dict[str, Any]]:
        return self.get_paginated(f"{API}/courses/{int(course_id)}/assignments", "GET /courses/:id/assignments")

    def get_file(self, file_ref: str) -> dict[str, Any]:
        """``file_ref`` is a numeric id or a data-api-endpoint URL on our origin."""
        if file_ref.isdigit():
            return self.get_json(f"{API}/files/{file_ref}", "GET /files/:id")
        if not self.is_own_origin(file_ref):
            raise CanvasError("file endpoint is not on the Canvas host; refusing to send credentials there.")
        return self.get_json(file_ref, "GET <data-api-endpoint> (File)")

    def download(self, file_obj: dict[str, Any], dest_dir: Path) -> Path:
        url = file_obj.get("url")
        if not url:
            raise CanvasError(
                "file object has no download url (locked_for_user="
                f"{file_obj.get('locked_for_user')}). It may not be available to this account yet."
            )
        resp = self.get(url, "GET file download", accept="*/*")
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = safe_filename(
            str(file_obj.get("display_name") or file_obj.get("filename") or f"file-{file_obj.get('id')}")
        )
        path = unique_path(dest_dir / name)
        path.write_bytes(resp.body)
        expected = file_obj.get("size")
        if isinstance(expected, int) and expected != len(resp.body):
            self.evidence.notes.append(f"download size mismatch: expected {expected}, got {len(resp.body)}")
        return path


# --------------------------------------------------------------------- summaries


def summarize_assignment(a: dict[str, Any], origin: str) -> dict[str, Any]:
    reader = page_reader.extract_from_description(
        a.get("description") or "", origin, a.get("submission_types"), a.get("name")
    )
    rubric = a.get("rubric") or []
    return {
        "id": a.get("id"),
        "name": a.get("name"),
        "html_url": a.get("html_url"),
        "due_at": a.get("due_at"),  # Canvas returns ISO 8601 UTC; kept as-is
        "lock_at": a.get("lock_at"),
        "unlock_at": a.get("unlock_at"),
        "submission_types": a.get("submission_types"),
        "allowed_attempts": a.get("allowed_attempts"),
        "locked_for_user": a.get("locked_for_user"),
        "has_rubric": bool(rubric),
        "rubric": [
            {
                "description": c.get("description"),
                "long_description": c.get("long_description"),
                "points": c.get("points"),
                "ratings": [
                    {"description": r.get("description"), "points": r.get("points")} for r in c.get("ratings") or []
                ],
            }
            for c in rubric
        ],
        "reader": reader.to_dict(),
    }


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------- CLI


def read_secret(kind: AuthKind) -> str:
    env = os.environ.get(ENV_VARS[kind])
    if env:
        return env
    if kind == "token":
        prompt = "Canvas access token (input hidden): "
    else:
        prompt = "Full Cookie request header from DevTools > Network > an /api/v1 request (input hidden): "
    return getpass.getpass(prompt)


def cmd_courses(client: CanvasClient, out: Path) -> None:
    courses = client.list_courses()
    client.evidence.counts["courses"] = len(courses)
    write_json(out / "courses.json", courses)
    for c in courses:
        print(f"{c.get('id')}\t{c.get('course_code')}\t{c.get('name')}")


def cmd_assignments(client: CanvasClient, out: Path, course_id: str) -> list[dict[str, Any]]:
    raw = client.list_assignments(course_id)
    summary = [summarize_assignment(a, client.origin) for a in raw]
    ev = client.evidence.counts
    ev["assignments"] = ev.get("assignments", 0) + len(raw)
    ev["with_rubric"] = ev.get("with_rubric", 0) + sum(s["has_rubric"] for s in summary)
    ev["with_canvas_file_links"] = ev.get("with_canvas_file_links", 0) + sum(
        1 for s in summary if s["reader"]["attachment_count"]
    )
    ev["external_platform_hits"] = ev.get("external_platform_hits", 0) + sum(
        1 for s in summary if s["reader"]["external"]["hit"]
    )
    ev["offline_hits"] = ev.get("offline_hits", 0) + sum(1 for s in summary if s["reader"]["external"]["offline"])
    write_json(out / f"course-{int(course_id)}" / "assignments.raw.json", raw)
    write_json(out / f"course-{int(course_id)}" / "assignments.summary.json", summary)
    for s in summary:
        flags = []
        if s["has_rubric"]:
            flags.append("rubric")
        if s["reader"]["attachment_count"]:
            flags.append(f"files={s['reader']['attachment_count']}")
        if s["reader"]["external"]["hit"]:
            flags.append("external")
        if s["reader"]["external"]["offline"]:
            flags.append("offline")
        print(
            f"{s['id']}\t{s['due_at'] or '-'}\t{','.join(s['submission_types'] or [])}\t{' '.join(flags)}\t{s['name']}"
        )
    return summary


def cmd_download(client: CanvasClient, out: Path, file_ref: str) -> Path:
    file_obj = client.get_file(file_ref)
    path = client.download(file_obj, out / "downloads")
    client.evidence.counts["downloads"] = client.evidence.counts.get("downloads", 0) + 1
    print(f"saved {path}")
    return path


def cmd_survey(client: CanvasClient, out: Path, max_courses: int) -> None:
    """The one-shot M0 check: courses -> assignments -> first linked file."""
    courses = client.list_courses()
    client.evidence.counts["courses"] = len(courses)
    write_json(out / "courses.json", courses)
    candidate: str | None = None
    for c in courses[:max_courses]:
        print(f"\n== course {c.get('id')} {c.get('course_code')}")
        try:
            summary = cmd_assignments(client, out, str(c["id"]))
        except CanvasError as err:
            client.evidence.notes.append(f"course skipped: {err}")
            print(f"  skipped: {err}")
            continue
        for s in summary:
            for lk in s["reader"]["links"]:
                if candidate is None and lk["kind"] == "canvas_file":
                    candidate = (
                        lk["api_endpoint"]
                        if lk["api_endpoint"] and client.is_own_origin(lk["api_endpoint"])
                        else lk["file_id"]+
                    )
    if candidate:
        print()
        try:
            cmd_download(client, out, candidate)
        except CanvasError as err:
            client.evidence.notes.append(f"download failed: {err}")
            print(f"download failed: {err}")
    else:
        client.evidence.notes.append("no Canvas file link found in surveyed assignment descriptions")


# Course material that may hold the rubric or course rules (REQUIREMENTS §3.1).
# Plain "AI" is deliberately absent: it matches course codes such as "AIXX1234".
MATERIAL_NAME_RE = re.compile(
    r"rubric|grading|marking|assessment|syllabus|outline|policy|policies|course[ _-]?info|handbook|"
    r"评分|大纲|课程(介绍|说明|信息)|考核",
    re.IGNORECASE,
)
AI_POLICY_RE = re.compile(
    r"generative\s+AI|\bAI\s+(tool|use|usage|policy|policies|assist)|\bGenAI\b|ChatGPT|large\s+language\s+model|"
    r"\bLLMs?\b|AIGC|人工智能|生成式|academic\s+(integrity|honesty)|plagiari[sz]",
    re.IGNORECASE,
)


def policy_excerpts(text: str, width: int = 160) -> list[str]:
    """Verbatim snippets around AI-policy keywords. Quoted, never paraphrased
    (REQUIREMENTS §4.5)."""
    out: list[str] = []
    last_end = -1
    for m in AI_POLICY_RE.finditer(text):
        if m.start() < last_end:
            continue
        start, end = max(0, m.start() - width // 2), min(len(text), m.end() + width // 2)
        out.append(text[start:end].replace("\n", " ").strip())
        last_end = end
    return out


def _probe(client: CanvasClient, label: str, fn: Callable[[], Any]) -> Any:
    """Course material endpoints are optional: a failure is recorded, not fatal."""
    try:
        return fn()
    except CanvasError as err:
        client.evidence.notes.append(f"{label}: {err}")
        print(f"  {label}: unavailable ({str(err).split('.')[0]})")
        return None


def cmd_context(client: CanvasClient, out: Path, course_id: str, download_candidates: int) -> dict[str, Any]:
    """Fetch course-level material: syllabus, front page, tabs, modules, files,
    rubrics. Answers "where do rubrics and AI rules live if not in assignments"."""
    cid = int(course_id)
    base = f"{API}/courses/{cid}"
    cdir = out / f"course-{cid}" / "context"
    ev = client.evidence.counts
    result: dict[str, Any] = {"course_id": cid}
    print(f"\n== context for course {cid}")

    tabs = _probe(client, "tabs", lambda: client.get_paginated(f"{base}/tabs", "GET /courses/:id/tabs"))
    if tabs is not None:
        result["tabs"] = [{"id": t.get("id"), "label": t.get("label"), "type": t.get("type")} for t in tabs]
        print("  tabs: " + ", ".join(str(t.get("id")) for t in tabs))

    course = _probe(
        client,
        "syllabus",
        lambda: client.get_json(base, "GET /courses/:id?include[]=syllabus_body", {"include[]": ["syllabus_body"]}),
    )
    texts: dict[str, str] = {}
    if course is not None:
        result["default_view"] = course.get("default_view")
        body = course.get("syllabus_body") or ""
        write_json(cdir / "syllabus.json", {"syllabus_body": body})
        r = page_reader.extract_from_description(body, client.origin)
        texts["syllabus"] = r.text
        result["syllabus"] = {"chars": len(r.text), "links": [vars(lk) for lk in r.links]}
        print(f"  syllabus: {len(r.text)} chars, {len(r.attachments)} file links, home={result['default_view']}")

    front = _probe(client, "front_page", lambda: client.get_json(f"{base}/front_page", "GET /courses/:id/front_page"))
    if front is not None:
        write_json(cdir / "front_page.json", front)
        r = page_reader.extract_from_description(front.get("body") or "", client.origin)
        texts["front_page"] = r.text
        result["front_page"] = {"chars": len(r.text), "links": [vars(lk) for lk in r.links]}
        print(f"  front_page: {len(r.text)} chars, {len(r.attachments)} file links")

    modules = _probe(
        client,
        "modules",
        lambda: client.get_paginated(f"{base}/modules", "GET /courses/:id/modules", {"include[]": ["items"]}),
    )
    module_items: list[dict[str, Any]] = []
    if modules is not None:
        write_json(cdir / "modules.json", modules)
        for m in modules:
            for it in m.get("items") or []:
                module_items.append({"module": m.get("name"), **it})
        print(f"  modules: {len(modules)} modules, {len(module_items)} items")

    files = _probe(client, "files", lambda: client.get_paginated(f"{base}/files", "GET /courses/:id/files"))
    if files is not None:
        write_json(cdir / "files.json", files)
        print(f"  files: {len(files)} visible")

    rubrics = _probe(client, "rubrics", lambda: client.get_paginated(f"{base}/rubrics", "GET /courses/:id/rubrics"))
    if rubrics is not None:
        write_json(cdir / "rubrics.json", rubrics)
        ev["course_rubrics"] = ev.get("course_rubrics", 0) + len(rubrics)
        print(f"  rubrics: {len(rubrics)} listed")

    # Candidate material by name: course files, module File items, and file links in
    # syllabus / front page.
    candidates: dict[str, dict[str, Any]] = {}
    for f in files or []:
        name = str(f.get("display_name") or "")
        if MATERIAL_NAME_RE.search(name):
            candidates[str(f["id"])] = {"name": name, "via": "files", "ref": str(f["id"])}
    for it in module_items:
        hay = f"{it.get('title', '')} {it.get('module', '')}"
        if it.get("type") == "File" and MATERIAL_NAME_RE.search(hay) and it.get("content_id"):
            ref = it.get("url") if it.get("url") and client.is_own_origin(it["url"]) else str(it["content_id"])
            candidates.setdefault(
                str(it["content_id"]), {"name": it.get("title"), "via": f"module:{it.get('module')}", "ref": ref}
            )
        if it.get("type") == "Page" and MATERIAL_NAME_RE.search(hay):
            page = {"name": it.get("title"), "via": "module page", "ref": None}
            candidates.setdefault(f"page:{it.get('page_url')}", page)
    for src in ("syllabus", "front_page"):
        for lk in (result.get(src) or {}).get("links", []):
            if lk["kind"] == "canvas_file" and lk["file_id"] and MATERIAL_NAME_RE.search(lk["label"] or ""):
                endpoint = lk["api_endpoint"]
                ref = endpoint if endpoint and client.is_own_origin(endpoint) else lk["file_id"]
                candidates.setdefault(lk["file_id"], {"name": lk["label"], "via": src, "ref": ref})
    result["material_candidates"] = list(candidates.values())
    ev["material_candidates"] = ev.get("material_candidates", 0) + len(candidates)
    for c in candidates.values():
        print(f"  candidate: [{c['via']}] {c['name']}")

    downloaded = 0
    for c in candidates.values():
        if downloaded >= download_candidates or not c["ref"]:
            continue
        try:
            path = client.download(client.get_file(c["ref"]), cdir / "materials")
            downloaded += 1
            print(f"  saved {path}")
        except CanvasError as err:
            client.evidence.notes.append(f"candidate download failed: {err}")
    ev["material_downloads"] = ev.get("material_downloads", 0) + downloaded

    excerpts = {k: policy_excerpts(v) for k, v in texts.items()}
    result["ai_policy_excerpts"] = excerpts
    ev["ai_policy_excerpts"] = ev.get("ai_policy_excerpts", 0) + sum(len(v) for v in excerpts.values())
    for k, v in excerpts.items():
        if v:
            print(f"  ai/integrity keywords in {k}: {len(v)} excerpt(s)")
    write_json(cdir / "context.summary.json", result)
    return result


def cmd_rubric_probe(client: CanvasClient, out: Path, course_id: str, assignment_id: str) -> None:
    """Single-assignment GET: does it carry `rubric` when the list did not?"""
    a = client.get_json(
        f"{API}/courses/{int(course_id)}/assignments/{int(assignment_id)}", "GET /courses/:id/assignments/:id"
    )
    keys = sorted(k for k in a if "rubric" in k)
    client.evidence.notes.append(f"single assignment rubric keys: {keys or 'none'}")
    write_json(out / f"course-{int(course_id)}" / f"assignment-{int(assignment_id)}.json", a)
    print(f"rubric-related keys: {keys or 'none'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Canvas sync spike (token or cookie).")
    parser.add_argument("--base-url", required=True, help="e.g. https://school.instructure.com")
    parser.add_argument("--auth", choices=["token", "cookie"], required=True)
    parser.add_argument("--out", type=Path, default=Path.home() / "LINJA-spike", help="output dir, outside the repo")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("courses")
    p_as = sub.add_parser("assignments")
    p_as.add_argument("--course", required=True)
    p_dl = sub.add_parser("download")
    p_dl.add_argument("--file", required=True, help="file id or data-api-endpoint URL")
    p_sv = sub.add_parser("survey")
    p_sv.add_argument("--max-courses", type=int, default=3)
    p_cx = sub.add_parser("context", help="course material: syllabus, front page, modules, files, rubrics")
    p_cx.add_argument("--course", action="append", help="repeatable; default: all active courses")
    p_cx.add_argument("--download-candidates", type=int, default=3, help="per course")
    p_rp = sub.add_parser("rubric-probe")
    p_rp.add_argument("--course", required=True)
    p_rp.add_argument("--assignment", required=True)
    args = parser.parse_args(argv)

    out: Path = args.out.expanduser().resolve() / f"{args.auth}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    repo_root = Path(__file__).resolve().parents[2]
    if out.is_relative_to(repo_root):
        print("refusing to write course content inside the repository; choose --out elsewhere", file=sys.stderr)
        return 2

    try:
        client = CanvasClient(args.base_url, args.auth, read_secret(args.auth))
    except CanvasError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    code = 0
    try:
        if args.cmd == "courses":
            cmd_courses(client, out)
        elif args.cmd == "assignments":
            cmd_assignments(client, out, args.course)
        elif args.cmd == "download":
            cmd_download(client, out, args.file)
        elif args.cmd == "context":
            course_ids = args.course or [str(c["id"]) for c in client.list_courses()]
            for cid in course_ids:
                cmd_context(client, out, cid, args.download_candidates)
        elif args.cmd == "rubric-probe":
            cmd_rubric_probe(client, out, args.course, args.assignment)
        else:
            cmd_survey(client, out, args.max_courses)
    except CanvasError as err:
        print(f"error: {err}", file=sys.stderr)
        client.evidence.notes.append(f"stopped: {err}")
        code = 1
    finally:
        write_json(out / "evidence.json", client.evidence.__dict__)
        print(f"\noutput: {out}\nevidence (safe to share): {out / 'evidence.json'}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
