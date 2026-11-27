"""The question bank on a phone (REQUIREMENTS §4.14)."""

from __future__ import annotations

import gzip
import json
import socket
import sqlite3
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja import phone, services
from linja.api.app import create_app
from linja.core import db
from tests.conftest import TOKEN, H


def seed(conn: sqlite3.Connection) -> None:
    for cid, hidden in ((1, 0), (2, 1), (3, 0)):
        conn.execute(
            "INSERT INTO course (id, source, external_id, name, code, term, dir, current, hidden) "
            "VALUES (?, 'canvas', ?, 'Intro to Demo', 'DEMO1', 't', 'd', 1, ?)",
            (cid, str(cid), hidden),
        )
    for kp, cid in ((1, 1), (2, 1), (3, 2)):
        conn.execute(
            "INSERT INTO knowledge_point (id, course_id, chapter, title, body, importance, source_hint, batch_id, "
            "created_at, updated_at, origin) VALUES (?1, ?2, 'Ch 1', 'Sets ' || ?1, 'A set is $S$.', 2, '', NULL, '', '', 'course')",
            (kp, cid),
        )
    rows: list[tuple[Any, ...]] = [
        (1, 1, 1, "true_false", "1+1=2", "[]", "true", "{}", 0),
        (2, 1, 1, "choice", "Pick", '["a", "b"]', "b", "{}", 0),
        (3, 1, 1, "fill", "x=____", "[]", "1 | 2", '{"accept": ["one | two"]}', 0),
        (
            4,
            1,
            1,
            "code",
            "Write f",
            "[]",
            "see",
            '{"language": "python", "solution": "def f(): ...", "tests": "SECRET"}',
            0,
        ),
        (5, 1, 1, "fill", "old", "[]", "x", "{}", 1),
        (6, 2, 3, "fill", "hidden course", "[]", "x", "not json", 0),
    ]
    for qid, cid, kp, kind, stem, options, answer, extra, retired in rows:
        conn.execute(
            "INSERT INTO question (id, course_id, knowledge_point_id, kind, stem, options_json, answer, explanation, "
            "difficulty, source_hint, batch_id, retired, created_at, extra_json, origin) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'because', 2, '', NULL, ?, '', ?, 'course')",
            (qid, cid, kp, kind, stem, options, answer, retired, extra),
        )
    conn.execute(
        "INSERT INTO review_item (question_id, stage, due_at, streak, graduated, updated_at, cause, analysis) "
        "VALUES (2, 1, '2026-12-01T00:00:00Z', 1, 0, '', 'misconception', 'mixed up a and b')"
    )


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    c = db.connect(tmp_path / "linja.db")
    seed(c)
    return c


@pytest.fixture
def link(conn: sqlite3.Connection, tmp_path: Path) -> Iterator[phone.Link]:
    found = phone.start(conn, tmp_path, port=0)
    found.trusted = frozenset({"127.0.0.1"})
    yield found
    phone.stop()


def get(link: phone.Link, path: str, **headers: str) -> tuple[int, bytes, Any]:
    request = urllib.request.Request(f"http://127.0.0.1:{link.port}{path}", headers=headers)
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as err:
        return err.code, err.read(), err.headers


def test_the_bank_holds_questions_and_nothing_else(conn: sqlite3.Connection, tmp_path: Path) -> None:
    data = phone.bank(conn, tmp_path)
    assert (data["format"], data["version"]) == ("linja-bank", 1)
    assert [c["id"] for c in data["courses"]] == [1]  # hidden and empty courses stay
    assert [q["id"] for q in data["questions"]] == [1, 2, 3, 4]
    by_id = {q["id"]: q for q in data["questions"]}
    assert by_id[2]["options"] == ["a", "b"] and by_id[2]["mistake"]["analysis"] == "mixed up a and b"
    assert by_id[3]["accept"] == ["one | two"] and "mistake" not in by_id[3]
    assert by_id[4]["code"]["solution"] == "def f(): ..."
    assert [p["id"] for p in data["points"]] == [1]  # only what a question refers to
    assert "SECRET" not in json.dumps(data)
    assert phone.bank(conn, tmp_path)["origin"] == data["origin"] and len(data["origin"]) == 32


def test_translations_come_along(conn: sqlite3.Connection, tmp_path: Path) -> None:
    from linja.learning import translate

    q = conn.execute("SELECT * FROM question WHERE id = 2").fetchone()
    data = {"stem": "选一个", "options": ["甲", "乙"], "answer": "", "explanation": "因为"}
    conn.execute(
        "INSERT INTO translation (entity, entity_id, lang, source_hash, status, data_json, updated_at) "
        "VALUES ('question', 2, 'zh', ?, 'done', ?, '')",
        (translate.source_hash(translate._question(q)), json.dumps(data)),
    )
    tr = {q["id"]: q for q in phone.bank(conn, tmp_path)["questions"]}[2]["tr"]
    assert (tr["lang"], tr["stem"], tr["options"], tr["answer"]) == ("zh", "选一个", ["甲", "乙"], "乙")


def test_only_the_code_opens_the_door(link: phone.Link) -> None:
    for path in ("/", "/p", "/p/", "/p/wrong", "/p/wrong/bank.linja", f"/p/{link.code}/../x", f"/p/{link.code}/x",
                 f"/p/{link.code}/bank.linja/x", "/api/settings", f"/{link.code}"):  # fmt: skip
        status, body, _ = get(link, path)
        assert (status, body) == (404, b""), path
    assert json.loads(get(link, f"/p/{link.code}/ping")[1]) == {"linja": "linja-bank", "questions": 4, "courses": 1}
    assert phone.status()["devices"] == []
    status, body, headers = get(link, f"/p/{link.code}/bank.linja", **{"X-Linja-Device": "Test Phone " + "x" * 99})
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert len(json.loads(gzip.decompress(body))["questions"]) == 4
    name = phone.status()["devices"][0]["name"]
    assert name.startswith("Test Phone") and len(name) <= 60


def test_strangers_addresses_are_refused(link: phone.Link) -> None:
    link.trusted = frozenset()  # a loopback visitor is not a phone on the local network
    assert get(link, f"/p/{link.code}/ping")[0] == 404
    for address, ok in (("192.168.1.5", True), ("10.4.166.173", True), ("172.16.0.1", True), ("172.32.0.1", False),
                        ("8.8.8.8", False), ("198.18.0.1", False), ("169.254.1.1", False), ("127.0.0.1", False),
                        ("::ffff:192.168.1.5", True), ("fe80::1", False), ("nonsense", False)):  # fmt: skip
        assert phone._is_private(address) is ok, address


def test_a_phone_camera_gets_a_page(link: phone.Link, tmp_path: Path) -> None:
    status, body, _ = get(link, f"/p/{link.code}", Host='192.168.1.2:8766"><script>')
    page = body.decode()
    assert status == 200 and "linja://import?u=http%3A%2F%2F192.168.1.2" in page
    assert "<script" not in page and "LINJA.apk" not in page  # no app file here yet
    assert get(link, f"/p/{link.code}/LINJA.apk")[0] == 404
    assert "class=n" in get(link, f"/p/{link.code}", **{"User-Agent": "x MicroMessenger/8"})[1].decode()
    apk = tmp_path / "phone" / "LINJA.apk"
    apk.write_bytes(b"PK" + b"x" * 200_000)
    link.apk = phone.app_file(tmp_path)
    assert "LINJA.apk" in get(link, f"/p/{link.code}/")[1].decode()
    status, body, headers = get(link, f"/p/{link.code}/LINJA.apk")
    assert status == 200 and body == apk.read_bytes()
    assert headers["Content-Type"] == "application/vnd.android.package-archive"


def test_the_door_closes(conn: sqlite3.Connection, tmp_path: Path) -> None:
    first = phone.start(conn, tmp_path, port=0)
    second = phone.start(conn, tmp_path, port=0)
    assert not first.open and second.open and first.code != second.code
    second.ends = 0.0
    assert phone.status() == {"open": False}
    phone.stop()
    phone.stop()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", second.port), timeout=1)


def test_a_taken_port_is_no_problem(conn: sqlite3.Connection, tmp_path: Path) -> None:
    with socket.socket() as taken:
        taken.bind(("0.0.0.0", 0))
        taken.listen()
        found = phone.start(conn, tmp_path, port=taken.getsockname()[1])
        assert found.port != taken.getsockname()[1]
    phone.stop()


def test_every_address_is_in_the_code(link: phone.Link, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phone, "lan_addresses", lambda: ["192.168.1.2", "10.0.0.3", "172.16.0.4"])
    assert link.view()["url"] == f"http://192.168.1.2:{link.port}/p/{link.code}?a=10.0.0.3,172.16.0.4"
    monkeypatch.setattr(phone, "lan_addresses", list)
    assert link.view()["url"] == ""


def test_addresses_are_private_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [(None, None, None, "", (a, 0)) for a in ("198.18.0.1", "169.254.2.2", "192.168.7.7", "127.0.1.1")]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: found)
    addresses = phone.lan_addresses()
    assert "192.168.7.7" in addresses and all(phone._is_private(a) for a in addresses)


def test_the_api_is_for_this_computer(ctx: services.Context, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phone.Link.__init__, "__defaults__", (0,))  # any free port
    monkeypatch.setattr(phone.start, "__defaults__", ("", 0))
    monkeypatch.setattr(phone, "firewall_state", lambda: "unknown")
    asked: list[int] = []
    monkeypatch.setattr(phone, "allow_in_firewall", lambda: asked.append(1))
    shown: list[Path] = []
    ctx.reveal = shown.append
    remote = TestClient(create_app(ctx, TOKEN, run_workers=False))
    for what in ("start", "firewall", "export"):
        assert remote.post(f"/api/phone/{what}", headers=H).status_code == 403
    ctx.local_clients = frozenset({"testclient"})
    client = TestClient(create_app(ctx, TOKEN, run_workers=False))
    assert client.get("/api/phone").status_code == 401
    assert client.get("/api/phone", headers=H).json() == {"open": False, "firewall": "unknown"}
    assert client.post("/api/phone/start", headers=H).status_code == 409  # nothing to take along yet
    conn = ctx.connect()
    seed(conn)
    conn.close()
    r = client.post("/api/phone/start", headers=H).json()
    assert r["open"] and r["questions"] == 4 and r["seconds_left"] > 800
    assert client.post("/api/phone/firewall", headers=H).json() == {"asked": True} and asked == [1]
    path = Path(client.post("/api/phone/export", headers=H).json()["path"])
    assert path.suffix == ".linja" and path.parent.name == "手机题库" and shown == [path]
    assert len(json.loads(gzip.decompress(path.read_bytes()))["questions"]) == 4
    again = Path(client.post("/api/phone/export", headers=H).json()["path"])
    assert again != path and path.is_file()  # an earlier file is not replaced
    assert client.post("/api/phone/stop", headers=H).json() == {"open": False}
    assert client.get("/api/phone", headers=H).json()["open"] is False


def test_a_refused_firewall_change_is_said(ctx: services.Context, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused() -> None:
        raise PermissionError("Windows did not allow it")

    monkeypatch.setattr(phone, "allow_in_firewall", refused)
    ctx.local_clients = frozenset({"testclient"})
    r = TestClient(create_app(ctx, TOKEN, run_workers=False)).post("/api/phone/firewall", headers=H)
    assert r.status_code == 409 and "did not allow" in r.text


@pytest.mark.skipif(sys.platform == "win32", reason="other systems have no such firewall")
def test_no_windows_firewall_elsewhere() -> None:
    assert phone.firewall_state() == "none"
    phone.allow_in_firewall()
