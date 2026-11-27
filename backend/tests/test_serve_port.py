"""`linja serve` and the port (ARCHITECTURE §13): another program on 8765 must not keep LINJA
from starting (found on a Mac, 2026-11-26)."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from linja import cli


@pytest.fixture
def taken() -> Iterator[int]:
    """A port another program is listening on."""
    other = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    other.bind(("127.0.0.1", 0))
    other.listen(1)
    yield other.getsockname()[1]
    other.close()


def test_a_free_first_choice_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    free = probe.getsockname()[1]
    probe.close()
    monkeypatch.setattr(cli, "DEFAULT_PORT", free)
    sock = cli.listen("127.0.0.1", None)
    try:
        assert sock.getsockname()[1] == free
    finally:
        sock.close()


def test_a_taken_first_choice_gives_way_to_a_free_port(taken: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "DEFAULT_PORT", taken)
    sock = cli.listen("127.0.0.1", None)
    try:
        port = sock.getsockname()[1]
        assert port not in (taken, 0)
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass  # it really listens
    finally:
        sock.close()


def test_a_port_asked_for_is_not_swapped(taken: int) -> None:
    with pytest.raises(cli.PortBusy) as err:
        cli.listen("127.0.0.1", taken)
    assert err.value.port == taken


def test_serve_on_a_taken_port_says_so_and_leaves_no_address(
    home: Path, taken: int, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.delenv("LINJA_API_TOKEN", raising=False)
    assert cli.main(["serve", "--port", str(taken)]) == 2
    assert str(taken) in capsys.readouterr().err
    assert not (home / "run" / "api.json").exists()


class _Linja(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        ok = self.path == "/api/todos" and self.headers.get("Authorization") == "Bearer good"
        self.send_response(200 if ok else 401)
        self.end_headers()
        self.wfile.write(b"[]")

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def running() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), _Linja)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _write(info: Path, url: str, token: str) -> None:
    info.parent.mkdir(parents=True, exist_ok=True)
    info.write_text(json.dumps({"url": url, "token": token}), encoding="utf-8")


def test_a_running_backend_is_recognised_by_its_token(tmp_path: Path, running: str, taken: int) -> None:
    info = tmp_path / "api.json"
    assert cli._running_backend(info) is None  # nothing written
    _write(info, running, "good")
    assert cli._running_backend(info) == running
    _write(info, running, "stale")  # a backend that was killed and replaced by another program
    assert cli._running_backend(info) is None
    _write(info, f"http://127.0.0.1:{taken}", "good")  # something else, not answering HTTP
    assert cli._running_backend(info) is None
    _write(info, "http://192.168.1.2:8765", "good")  # never asked beyond this computer
    assert cli._running_backend(info) is None
    info.write_text("{", encoding="utf-8")
    assert cli._running_backend(info) is None


def test_serve_does_not_start_a_second_backend(
    home: Path, running: str, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.delenv("LINJA_API_TOKEN", raising=False)
    info = home / "run" / "api.json"
    _write(info, running, "good")
    before = info.read_text(encoding="utf-8")
    assert cli.main(["serve"]) == 0
    assert running in capsys.readouterr().out
    assert info.read_text(encoding="utf-8") == before
