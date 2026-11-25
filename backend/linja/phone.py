"""The question bank on a phone (REQUIREMENTS §4.14, ARCHITECTURE §13 手机练题).

Two ways out of this computer, both only after a click: a short-lived server on the local
network, whose address the student scans, and a file. Both carry the same thing: questions
with answers and explanations. No course files, no credentials, nothing personal.
"""

from __future__ import annotations

import gzip
import hmac
import html
import ipaddress
import json
import logging
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from linja import __version__
from linja.core.db import utcnow
from linja.i18n import disk, t
from linja.learning import translate, units
from linja.workspace import paths

log = logging.getLogger(__name__)

FORMAT = "linja-bank"
VERSION = 1
PORT = 8766  # fixed, so that one firewall rule is enough
LIFETIME_S = 15 * 60
FIREWALL_RULE = "LINJA phone link"
PRIVATE = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"


# ----------------------------------------------------------------------- the bank


def origin(data_dir: Path) -> str:
    """Which LINJA a bank comes from: a phone keeps its progress per origin, because the
    numbers of questions are only unique within one database."""
    path = data_dir / "phone" / "origin"
    try:
        found = path.read_text(encoding="utf-8").strip()
        if found:
            return found
    except OSError:
        pass
    found = uuid.uuid4().hex
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(found, encoding="utf-8")
    return found


def _json(text: str | None, fallback: Any) -> Any:
    try:
        return json.loads(text) if text else fallback
    except json.JSONDecodeError:
        return fallback


def bank(conn: sqlite3.Connection, data_dir: Path) -> dict[str, Any]:
    """Everything a phone needs to practise offline."""
    courses, points, questions = [], [], []
    for c in conn.execute(
        "SELECT * FROM course c WHERE (c.current = 1 OR c.pinned = 1) AND c.hidden = 0 "
        "ORDER BY c.sort_order IS NULL, c.sort_order, c.code"
    ).fetchall():
        cid = int(c["id"])
        rows = conn.execute("SELECT * FROM question WHERE course_id = ? AND retired = 0 ORDER BY id", (cid,)).fetchall()
        if not rows:
            continue
        kps = conn.execute("SELECT * FROM knowledge_point WHERE course_id = ? ORDER BY id", (cid,)).fetchall()
        used = {int(q["knowledge_point_id"]) for q in rows if q["knowledge_point_id"] is not None}
        unit_of = units.point_units(conn, cid)
        unit_rows = conn.execute(
            "SELECT id, title FROM learning_unit WHERE course_id = ? ORDER BY position, id", (cid,)
        ).fetchall()
        filled = {u for kp, u in unit_of.items() if kp in used}
        courses.append(
            {
                "id": cid,
                "code": c["code"],
                "name": c["name"],
                "units": [{"id": int(u["id"]), "title": u["title"]} for u in unit_rows if int(u["id"]) in filled],
            }
        )
        kp_tr = translate.point_translations(conn, kps)
        for k in kps:
            if int(k["id"]) in used:
                tr = kp_tr.get(int(k["id"]))
                points.append(
                    {
                        "id": int(k["id"]),
                        "course": cid,
                        "unit": unit_of.get(int(k["id"])),
                        "chapter": k["chapter"],
                        "title": k["title"],
                        "body": k["body"],
                        "importance": k["importance"],
                        **({"tr": {f: tr[f] for f in ("title", "body") if f in tr}} if tr else {}),
                    }
                )
        questions += _questions(conn, rows)
    return {
        "format": FORMAT,
        "version": VERSION,
        "origin": origin(data_dir),
        "made_at": utcnow(),
        "linja": __version__,
        "courses": courses,
        "points": points,
        "questions": questions,
    }


def _questions(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    out = []
    for q in rows:
        extra = _json(q["extra_json"], {})
        extra = extra if isinstance(extra, dict) else {}
        item: dict[str, Any] = {
            "id": int(q["id"]),
            "course": int(q["course_id"]),
            "point": q["knowledge_point_id"],
            "kind": q["kind"],
            "stem": q["stem"],
            "options": _json(q["options_json"], []),
            "answer": q["answer"],
            "explanation": q["explanation"],
            "difficulty": q["difficulty"],
        }
        if extra.get("accept"):
            item["accept"] = extra["accept"]
        if q["kind"] == "code":
            # The hidden tests stay here: a phone cannot run them.
            item["code"] = {k: extra.get(k, "") for k in ("language", "variant", "starter", "example", "solution")}
        out.append(item)
    by_id = {int(q["id"]): v for q, v in zip(rows, out, strict=True)}
    for start in range(0, len(rows), 400):
        ids = list(by_id)[start : start + 400]
        marks = ",".join("?" for _ in ids)
        for r in conn.execute(f"SELECT * FROM review_item WHERE graduated = 0 AND question_id IN ({marks})", ids):
            by_id[int(r["question_id"])]["mistake"] = {
                "due": r["due_at"],
                "stage": r["stage"],
                "streak": r["streak"],
                "analysis": r["analysis"] or "",
            }
    for view in translate.add_question_tr(conn, [dict(v) for v in out]):
        tr = view.get("tr")
        if tr:
            keep = ("lang", "stem", "options", "answer", "explanation")
            by_id[int(view["id"])]["tr"] = {k: tr[k] for k in keep if k in tr}
    return out


def packed(conn: sqlite3.Connection, data_dir: Path) -> tuple[bytes, dict[str, int]]:
    data = bank(conn, data_dir)
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    counts = {"questions": len(data["questions"]), "courses": len(data["courses"])}
    return gzip.compress(raw, mtime=0), counts


def export_file(conn: sqlite3.Connection, data_dir: Path, workspace: Path) -> Path:
    """The bank as a file, to send to the phone with any chat program."""
    data, _ = packed(conn, data_dir)
    folder = workspace / disk("phone.dir")
    folder.mkdir(parents=True, exist_ok=True)
    path = paths.unique_path(folder / f"{disk('phone.file')}-{datetime.now().astimezone():%Y-%m-%d}.linja")
    path.write_bytes(data)
    return path


# ------------------------------------------------------------------ the local network


def lan_addresses() -> list[str]:
    """Addresses a phone might reach this computer under, likeliest first. Asking the system
    which address it would use for a private network sends nothing."""
    found: list[str] = []
    for probe in ("192.168.255.254", "10.255.255.254", "172.31.255.254", "192.168.43.1", "192.168.137.1"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect((probe, 9))
                found.append(s.getsockname()[0])
            except OSError:
                continue
    try:
        found += [str(info[4][0]) for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if _is_private(a)][:6]


def _is_private(address: str) -> bool:
    """RFC 1918 only: not loopback, link-local, or the ranges proxies use (198.18/15)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped
        if mapped is None:
            return False
        ip = mapped
    return any(ip in ipaddress.ip_network(n) for n in PRIVATE.split(","))


def app_file(data_dir: Path) -> Path | None:
    """The Android app, if this LINJA has it to give."""
    path = data_dir / "phone" / "LINJA.apk"
    return path if path.is_file() else None


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    protocol_version = "HTTP/1.0"
    server_version = "LINJA"
    sys_version = ""
    timeout = 30

    def do_GET(self) -> None:
        if not (_is_private(self.client_address[0]) or self.client_address[0] in self.server.link.trusted):
            return self._plain(404, "")
        parts = urlsplit(self.path).path.strip("/").split("/")
        link = self.server.link
        if len(parts) < 2 or parts[0] != "p" or not hmac.compare_digest(parts[1].encode(), link.code.encode()):
            return self._plain(404, "")
        what = parts[2] if len(parts) == 3 else "" if len(parts) == 2 else None
        if what == "ping":
            self._send(200, "application/json", json.dumps({"linja": FORMAT, **link.counts}).encode())
        elif what == "bank.linja":
            self._send(200, "application/octet-stream", link.data)
            link.fetched(self.headers.get("X-Linja-Device") or "")
        elif what == "LINJA.apk" and link.apk is not None:
            self._file(link.apk)
        elif what == "":
            self._send(200, "text/html; charset=utf-8", self._page().encode())
        else:
            self._plain(404, "")

    def _page(self) -> str:
        """For a phone that scanned the code with its camera instead of with the app."""
        link = self.server.link
        here = f"http://{self.headers.get('Host', '')}/p/{link.code}"
        app_link = f"linja://import?u={quote(here, safe='')}"
        get = f"/p/{link.code}/LINJA.apk" if link.apk is not None else link.app_url
        button = f'<a class="b second" href="{html.escape(get)}">{html.escape(t("phone.page.get"))}</a>' if get else ""
        wechat = "MicroMessenger" in self.headers.get("User-Agent", "") or " QQ/" in self.headers.get("User-Agent", "")
        note = f"<p class=n>{html.escape(t('phone.page.wechat'))}</p>" if wechat else ""
        return (
            '<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
            "<title>LINJA</title><style>body{font:17px/1.6 system-ui,sans-serif;margin:0;padding:48px 24px;"
            "text-align:center;background:#f5f5f4;color:#0a0a0a}.b{display:block;margin:16px auto;max-width:340px;"
            "padding:16px;border-radius:12px;background:#0a0a0a;color:#fff;text-decoration:none;font-weight:600}"
            ".second{background:none;color:inherit;border:1px solid #bbb}.n{background:#fff;border-radius:12px;"
            "padding:12px}p{color:#555}@media(prefers-color-scheme:dark){body{background:#111;color:#f3f3f3}"
            ".b{background:#f3f3f3;color:#111}.second{background:none;color:inherit}.n{background:#222}p{color:#aaa}}"
            f"</style><h1>LINJA</h1>{note}"
            f"<p>{html.escape(t('phone.page.counts', n=link.counts['questions'], courses=link.counts['courses']))}</p>"
            f'<a class="b" href="{html.escape(app_link)}">{html.escape(t("phone.page.open"))}</a>{button}'
            f"<p>{html.escape(t('phone.page.order'))}</p>"
        )

    def _file(self, path: Path) -> None:
        with path.open("rb") as f:
            self.send_response(200)
            self._headers("application/vnd.android.package-archive", path.stat().st_size)
            self.send_header("Content-Disposition", 'attachment; filename="LINJA.apk"')
            self.end_headers()
            while chunk := f.read(1 << 16):
                self.wfile.write(chunk)

    def _headers(self, kind: str, size: int) -> None:
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")

    def _send(self, status: int, kind: str, body: bytes) -> None:
        self.send_response(status)
        self._headers(kind, len(body))
        self.end_headers()
        self.wfile.write(body)

    def _plain(self, status: int, text: str) -> None:
        self._send(status, "text/plain", text.encode())

    def log_message(self, format: str, *args: Any) -> None:
        pass  # request lines carry the code


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows: without this two LINJAs could share the port and take turns answering.
    allow_reuse_address = sys.platform != "win32"
    link: Link

    def handle_error(self, request: Any, client_address: Any) -> None:
        log.debug("phone link: a connection from %s broke off", client_address[0])


class Link:
    """One open door: a random address that works for a quarter of an hour."""

    def __init__(self, data: bytes, counts: dict[str, int], apk: Path | None, app_url: str, port: int = PORT) -> None:
        self.data, self.counts, self.apk, self.app_url = data, counts, apk, app_url
        self.code = secrets.token_urlsafe(16)
        self.trusted: frozenset[str] = frozenset()  # tests come from the loopback address
        self.ends = time.monotonic() + LIFETIME_S
        self.devices: list[dict[str, str]] = []
        try:
            self._server = _Server(("0.0.0.0", port), _Handler)
        except OSError:
            self._server = _Server(("0.0.0.0", 0), _Handler)  # taken: any other port will do
        self._server.link = self
        self.port = int(self._server.server_address[1])
        self._timer = threading.Timer(LIFETIME_S, self.close)
        self._timer.daemon = True
        self._open = True
        threading.Thread(target=self._server.serve_forever, name="linja-phone", daemon=True).start()
        self._timer.start()

    def fetched(self, device: str) -> None:
        name = "".join(ch for ch in device if ch.isprintable())[:60].strip()
        self.devices.append({"name": name, "at": utcnow()})

    @property
    def open(self) -> bool:
        return self._open and time.monotonic() < self.ends

    def close(self) -> None:
        if self._open:
            self._open = False
            self._timer.cancel()
            self._server.shutdown()
            self._server.server_close()

    def view(self) -> dict[str, Any]:
        addresses = lan_addresses()
        url = ""
        if addresses:
            url = f"http://{addresses[0]}:{self.port}/p/{self.code}"
            if len(addresses) > 1:
                url += "?a=" + ",".join(addresses[1:])
        return {
            "open": self.open,
            "url": url,
            "addresses": addresses,
            "seconds_left": max(0, int(self.ends - time.monotonic())),
            "devices": list(self.devices),
            "has_app": self.apk is not None or bool(self.app_url),
            **self.counts,
        }


_link: Link | None = None
_lock = threading.Lock()


def start(conn: sqlite3.Connection, data_dir: Path, app_url: str = "", port: int = PORT) -> Link:
    global _link
    data, counts = packed(conn, data_dir)
    with _lock:
        if _link is not None:
            _link.close()
        _link = Link(data, counts, app_file(data_dir), app_url, port)
        return _link


def stop() -> None:
    global _link
    with _lock:
        if _link is not None:
            _link.close()
            _link = None


def status() -> dict[str, Any]:
    with _lock:
        if _link is None or not _link.open:
            return {"open": False}
        return _link.view()


# -------------------------------------------------------------------- Windows firewall


def firewall_state() -> str:
    """ "none" (not Windows), "allowed" or "unknown": without a rule of its own LINJA depends
    on what the student answered when Windows asked."""
    if sys.platform != "win32":
        return "none"
    try:
        done = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
            capture_output=True, timeout=10, check=False, creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return "allowed" if done.returncode == 0 else "unknown"


def allow_in_firewall() -> None:
    """Ask Windows, with its own confirmation, to let phones on private addresses reach this
    one port. Nothing else is opened."""
    if sys.platform != "win32":
        return
    import ctypes

    rule = (
        f'advfirewall firewall add rule name="{FIREWALL_RULE}" dir=in action=allow protocol=TCP '
        f"localport={PORT} remoteip={PRIVATE} profile=any"
    )
    shown = ctypes.WinDLL("shell32").ShellExecuteW(None, "runas", "netsh.exe", rule, None, 0)
    if int(shown) <= 32:
        raise PermissionError("Windows did not allow it")
