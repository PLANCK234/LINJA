"""Canvas REST source for L1 (access token) and L2 (browser session cookie).

ARCHITECTURE §6: both levels share this code; only the auth header differs.
This module only ever sends GET. Submitting belongs to the submission service
(AGENTS.md rule 2) and is not implemented here.

Facts used (docs/spikes/m0-canvas.local.md): Link-header pagination; cookie-authenticated
JSON may carry a ``while(1);`` prefix (not observed at the test school, still
stripped); unauthenticated API calls return 401 JSON rather than a login redirect;
file downloads redirect to signed URLs on other hosts, which must not receive our
credentials.
"""

from __future__ import annotations

import http.client
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlencode, urljoin, urlsplit

from linja import __version__
from linja.workspace.paths import safe_filename, unique_path

API = "/api/v1"
MAX_REDIRECTS = 5
TIMEOUT_S = 60
JSON_HIJACK_PREFIX = b"while(1);"
USER_AGENT = f"LINJA/{__version__}"

AuthKind = Literal["token", "cookie"]


class ErrorKind(StrEnum):
    AUTH = "auth"  # credentials rejected or expired -> connection TODO
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    NETWORK = "network"
    PROTOCOL = "protocol"


class CanvasError(Exception):
    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class Response:
    status: int
    headers: dict[str, str]  # lower-cased names
    body: bytes
    url: str
    set_cookies: tuple[str, ...] = ()  # kept apart: these headers cannot be joined with commas


Transport = Callable[[str, dict[str, str]], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def urllib_transport(url: str, headers: dict[str, str]) -> Response:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _opener.open(req, timeout=TIMEOUT_S) as resp:
            cookies = tuple(v for k, v in resp.headers.items() if k.lower() == "set-cookie")
            return Response(resp.status, _lower(resp.headers.items()), resp.read(), url, cookies)
    except urllib.error.HTTPError as err:
        return Response(err.code, _lower(err.headers.items()), err.read(), url)
    except (urllib.error.URLError, TimeoutError) as err:
        reason = getattr(err, "reason", err)
        raise CanvasError(ErrorKind.NETWORK, f"cannot reach {safe_url(url)}: {reason}") from err
    except (http.client.HTTPException, OSError) as err:
        # e.g. IncompleteRead when a large download is cut off (seen on a real sync)
        raise CanvasError(ErrorKind.NETWORK, f"transfer from {safe_url(url)} broke off: {type(err).__name__}") from err


def _lower(items: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in items:
        key = k.lower()
        out[key] = f"{out[key]}, {v}" if key in out else v
    return out


def safe_url(url: str) -> str:
    """Strip the query: signed download URLs carry credentials-like parameters."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}{p.path}"


def parse_link_header(value: str | None) -> dict[str, str]:
    rels: dict[str, str] = {}
    for part in (value or "").split(","):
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
    return raw[len("cookie:") :].strip() if raw.lower().startswith("cookie:") else raw


def renewed_cookie(current: str, set_cookies: tuple[str, ...]) -> str:
    """The Cookie header with what a response has renewed. Cookies it deletes are kept as they
    are: Canvas only deletes ones that do not matter here, and a login must not get lost."""
    jar: dict[str, str] = {}
    for part in current.split(";"):
        name, eq, value = part.strip().partition("=")
        if eq and name:
            jar[name] = value
    for header in set_cookies:
        first, *attributes = header.split(";")
        name, eq, value = first.strip().partition("=")
        gone = any(a.strip().lower().replace(" ", "") == "max-age=0" for a in attributes)
        if eq and name and value and not gone:
            jar[name] = value
    return "; ".join(f"{k}={v}" for k, v in jar.items())


def _without_csrf(cookie: str) -> str:
    """The CSRF token is another one in every response and worth nothing by itself."""
    return "; ".join(p for p in cookie.split("; ") if not p.startswith("_csrf_token="))


def origin_of(base_url: str) -> str:
    """The school's Canvas address from whatever was typed: a bare host, or a page copied out of
    the browser's address bar, both name the same school."""
    raw = base_url.strip()
    if raw and "://" not in raw:
        raw = f"https://{raw}"
    p = urlsplit(raw)
    if p.scheme != "https" or not p.netloc:
        raise ValueError("Canvas URL must look like https://school.instructure.com")
    return f"https://{p.netloc}".lower()


# Canvas's own "find your school": the official Android app's AccountDomainAPI.campusSearch asks
# accounts/search with search_term on Instructure's main site; no login (docs/spikes/canvas-school-search).
SCHOOL_SEARCH = "https://canvas.instructure.com/api/v1/accounts/search"
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def find_schools(term: str, transport: Transport = urllib_transport, limit: int = 8) -> list[dict[str, str]]:
    """Schools whose name matches what the student typed, with their Canvas address. Only the
    typed words leave this computer."""
    term = " ".join(term.split())[:80]
    if len(term) < 2:
        return []
    url = f"{SCHOOL_SEARCH}?{urlencode({'search_term': term, 'per_page': 50})}"
    resp = transport(url, {"Accept": "application/json", "User-Agent": USER_AGENT})
    if resp.status != 200:
        raise CanvasError(ErrorKind.PROTOCOL, f"school search answered HTTP {resp.status}")
    try:
        rows = json.loads(resp.body)
    except ValueError as err:
        raise CanvasError(ErrorKind.PROTOCOL, "school search did not answer JSON") from err
    found: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        name = " ".join(str(row.get("name") or "").split())
        domain = str(row.get("domain") or "").strip().lower()
        if not name or not _HOST.match(domain) or (name, domain) in seen:
            continue  # an address that is not a plain host name is not offered
        seen.add((name, domain))
        found.append({"name": name, "url": f"https://{domain}"})
        if len(found) == limit:
            break
    return found


class CanvasClient:
    def __init__(
        self,
        base_url: str,
        auth: AuthKind,
        secret: str,
        transport: Transport = urllib_transport,
        on_renewed: Callable[[str, str], None] | None = None,
    ) -> None:
        """``on_renewed(old, new)``: Canvas has issued the session anew; the old one ends a day
        after it was issued (ARCHITECTURE §6 会话续期)."""
        self.origin = origin_of(base_url)
        self.auth = auth
        self._secret = secret.strip() if auth == "token" else normalize_cookie(secret)
        self._transport = transport
        self._on_renewed = on_renewed
        self._kept = self._secret  # what is stored, as far as we know
        self.request_count = 0

    def __repr__(self) -> str:  # keeps the secret out of tracebacks
        return f"CanvasClient(origin={self.origin!r}, auth={self.auth!r})"

    @property
    def host(self) -> str:
        return urlsplit(self.origin).netloc

    def is_own_origin(self, url: str) -> bool:
        p = urlsplit(url)
        return f"{p.scheme}://{p.netloc}".lower() == self.origin

    def _auth_headers(self) -> dict[str, str]:
        if self.auth == "token":
            return {"Authorization": f"Bearer {self._secret}"}
        return {"Cookie": self._secret}

    def get(self, url: str, accept: str = "application/json") -> Response:
        """GET with manual redirects; credentials are attached only to our origin."""
        for _ in range(MAX_REDIRECTS + 1):
            headers = {"Accept": accept, "User-Agent": USER_AGENT}
            if self.is_own_origin(url):
                headers.update(self._auth_headers())
            self.request_count += 1
            resp = self._transport(url, headers)
            if resp.status in (301, 302, 303, 307, 308) and "location" in resp.headers:
                nxt = urljoin(url, resp.headers["location"])
                if self.is_own_origin(nxt) and urlsplit(nxt).path.startswith("/login"):
                    raise CanvasError(ErrorKind.AUTH, "redirected to the Canvas login page")
                url = nxt
                continue
            self._raise_for_status(resp)
            self._renew(resp)
            return resp
        raise CanvasError(ErrorKind.PROTOCOL, f"too many redirects from {safe_url(url)}")

    def _renew(self, resp: Response) -> None:
        if self.auth != "cookie" or not resp.set_cookies or resp.status != 200 or not self.is_own_origin(resp.url):
            return
        if "json" not in resp.headers.get("content-type", ""):
            return  # a page for people may belong to nobody: an anonymous session
        self._secret = renewed_cookie(self._secret, resp.set_cookies)
        if self._on_renewed is not None and _without_csrf(self._kept) != _without_csrf(self._secret):
            self._on_renewed(self._kept, self._secret)
            self._kept = self._secret

    @staticmethod
    def _raise_for_status(resp: Response) -> None:
        if resp.status < 400:
            return
        kind = {
            401: ErrorKind.AUTH,
            403: ErrorKind.FORBIDDEN,
            404: ErrorKind.NOT_FOUND,
            429: ErrorKind.RATE_LIMITED,
        }.get(resp.status, ErrorKind.PROTOCOL)
        raise CanvasError(kind, f"HTTP {resp.status} from {safe_url(resp.url)}")

    def _decode(self, resp: Response) -> Any:
        if "json" not in resp.headers.get("content-type", ""):
            # A page somewhere else is the school's login. One on Canvas itself is a fault or
            # maintenance: without a login the API answers 401 (spikes/m0-canvas.md).
            kind = ErrorKind.PROTOCOL if self.is_own_origin(resp.url) else ErrorKind.AUTH
            raise CanvasError(kind, f"expected JSON from {safe_url(resp.url)}, got HTML")
        try:
            return json.loads(resp.body.removeprefix(JSON_HIJACK_PREFIX))
        except json.JSONDecodeError as err:
            raise CanvasError(ErrorKind.PROTOCOL, f"invalid JSON from {safe_url(resp.url)}") from err

    def get_json(self, path_or_url: str, params: dict[str, Any] | None = None) -> Any:
        url = path_or_url if path_or_url.startswith("https://") else self.origin + path_or_url
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params, doseq=True)
        return self._decode(self.get(url))

    def get_paginated(self, path: str, params: dict[str, Any] | None = None) -> list[Any]:
        url: str | None = f"{self.origin}{path}?{urlencode({**(params or {}), 'per_page': 100}, doseq=True)}"
        items: list[Any] = []
        while url:
            resp = self.get(url)
            page = self._decode(resp)
            if not isinstance(page, list):
                raise CanvasError(ErrorKind.PROTOCOL, f"expected a list from {safe_url(url)}")
            items.extend(page)
            nxt = parse_link_header(resp.headers.get("link")).get("next")
            if nxt and not self.is_own_origin(nxt):
                raise CanvasError(ErrorKind.PROTOCOL, "pagination link points to another host")
            url = nxt
        return items

    # ---- read-only Canvas operations

    def signed_in(self) -> bool:
        """Whether Canvas knows us, asked where nothing else can be wrong. Other trouble raises."""
        try:
            return isinstance(self.get_json(f"{API}/users/self"), dict)
        except CanvasError as err:
            if err.kind is ErrorKind.AUTH:
                return False
            raise

    def list_courses(self) -> list[dict[str, Any]]:
        return self.get_paginated(f"{API}/courses", {"enrollment_state": "active", "include[]": ["term"]})

    def list_past_courses(self) -> list[dict[str, Any]]:
        """Courses whose enrollment has ended (history courses, ARCHITECTURE §13). Canvas docs:
        enrollment_state "only return courses where the user has an enrollment with the given
        state"; allowed values active, invited_or_pending, completed."""
        return self.get_paginated(f"{API}/courses", {"enrollment_state": "completed", "include[]": ["term"]})

    def list_assignments(self, course_id: str) -> list[dict[str, Any]]:
        """With the student's own current submission (``include[]=submission``: "The current
        user's current Submission", Canvas Assignments API), so work already handed in is known."""
        return self.get_paginated(f"{API}/courses/{int(course_id)}/assignments", {"include[]": ["submission"]})

    def course_with_syllabus(self, course_id: str) -> dict[str, Any]:
        data: dict[str, Any] = self.get_json(f"{API}/courses/{int(course_id)}", {"include[]": ["syllabus_body"]})
        return data

    def front_page(self, course_id: str) -> dict[str, Any] | None:
        """None when the course has no wiki front page (404 is normal, spike 5a)."""
        try:
            data: dict[str, Any] = self.get_json(f"{API}/courses/{int(course_id)}/front_page")
            return data
        except CanvasError as err:
            if err.kind is ErrorKind.NOT_FOUND:
                return None
            raise

    def modules(self, course_id: str) -> list[dict[str, Any]]:
        return self.get_paginated(f"{API}/courses/{int(course_id)}/modules", {"include[]": ["items"]})

    def files(self, course_id: str) -> list[dict[str, Any]]:
        return self.get_paginated(f"{API}/courses/{int(course_id)}/files")

    def folders(self, course_id: str) -> list[dict[str, Any]]:
        """Flat list of every folder; ``full_name`` is the whole path (Canvas docs, Files API)."""
        return self.get_paginated(f"{API}/courses/{int(course_id)}/folders")

    def pages(self, course_id: str) -> list[dict[str, Any]]:
        """Wiki pages with their HTML ``body`` (``include[]=body``, Canvas docs, Pages API)."""
        return self.get_paginated(f"{API}/courses/{int(course_id)}/pages", {"include[]": ["body"]})

    def page(self, course_id: str, url_or_id: str) -> dict[str, Any]:
        data: dict[str, Any] = self.get_json(f"{API}/courses/{int(course_id)}/pages/{quote(url_or_id, safe='')}")
        return data

    def announcements(self, course_id: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """All announcements in a window. Without explicit dates Canvas returns only the
        last 14 days (Canvas docs, Announcements API), so both dates are required here."""
        params = {"context_codes[]": [f"course_{int(course_id)}"], "start_date": start_date, "end_date": end_date}
        return self.get_paginated(f"{API}/announcements", params)

    def get_file(self, ref: str) -> dict[str, Any]:
        """``ref`` is a numeric id or a data-api-endpoint URL on our origin."""
        if ref.isdigit():
            data: dict[str, Any] = self.get_json(f"{API}/files/{ref}")
            return data
        if not self.is_own_origin(ref):
            raise CanvasError(ErrorKind.PROTOCOL, "file endpoint is not on the Canvas host")
        data = self.get_json(ref)
        return data

    def download(self, file_obj: dict[str, Any], dest_dir: Path) -> Path:
        url = file_obj.get("url")
        if not url:
            raise CanvasError(ErrorKind.FORBIDDEN, f"file {file_obj.get('id')} has no download URL (locked?)")
        resp = self.get(str(url), accept="*/*")
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = safe_filename(str(file_obj.get("display_name") or file_obj.get("filename") or file_obj.get("id")))
        path = unique_path(dest_dir / name)
        path.write_bytes(resp.body)
        return path
