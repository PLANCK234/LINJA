"""Finding a school's Canvas address by its name, and addresses typed loosely. No network: the
answers are shaped like the live one recorded in docs/spikes/canvas-school-search."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from linja.sources import canvas_api
from linja.sources.canvas_api import CanvasError, Response, find_schools, origin_of
from tests.conftest import H

ANSWER = [
    {"id": 1, "name": "Example University", "domain": "canvas.example.edu", "distance": None, "authentication_provider": None},
    {"id": 2, "name": "Example  University ", "domain": "canvas.example.edu", "distance": None, "authentication_provider": "3"},
    {"id": 3, "name": "Example College", "domain": "example.instructure.com", "distance": None, "authentication_provider": ""},
    {"id": 4, "name": "Odd One", "domain": "https://evil.example/path", "distance": None},
    {"id": 5, "name": "", "domain": "blank.example.edu"},
    "not a school",
]  # fmt: skip


def transport_with(body: Any, status: int = 200, asked: list[str] | None = None) -> Any:
    def transport(url: str, headers: dict[str, str]) -> Response:
        if asked is not None:
            asked.append(url)
        return Response(status, {}, json.dumps(body).encode(), url)

    return transport


def test_schools_come_back_with_their_address() -> None:
    asked: list[str] = []
    found = find_schools("  example   uni ", transport_with(ANSWER, asked=asked))
    assert found == [
        {"name": "Example University", "url": "https://canvas.example.edu"},
        {"name": "Example College", "url": "https://example.instructure.com"},
    ]
    assert asked[0].startswith(canvas_api.SCHOOL_SEARCH + "?")
    assert "search_term=example+uni" in asked[0]


def test_too_short_a_name_is_not_sent() -> None:
    asked: list[str] = []
    assert find_schools(" a ", transport_with(ANSWER, asked=asked)) == []
    assert asked == []


def test_a_refusal_is_reported() -> None:
    with pytest.raises(CanvasError):
        find_schools("example", transport_with({"errors": []}, status=503))
    with pytest.raises(CanvasError):
        find_schools("example", lambda url, headers: Response(200, {}, b"<html>", url))


def test_the_list_is_kept_short() -> None:
    many = [{"name": f"School {i}", "domain": f"s{i}.instructure.com"} for i in range(30)]
    assert len(find_schools("school", transport_with(many))) == 8


@pytest.mark.parametrize(
    ("typed", "origin"),
    [
        ("https://canvas.example.edu", "https://canvas.example.edu"),
        ("canvas.example.edu", "https://canvas.example.edu"),
        ("  Canvas.Example.edu/courses/12?x=1 ", "https://canvas.example.edu"),
        ("https://canvas.example.edu/login/canvas", "https://canvas.example.edu"),
    ],
)
def test_an_address_is_read_however_it_was_typed(typed: str, origin: str) -> None:
    assert origin_of(typed) == origin


def test_plain_http_is_still_refused() -> None:
    with pytest.raises(ValueError):
        origin_of("http://canvas.example.edu")


def test_the_search_through_the_api(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(canvas_api, "find_schools", lambda q: [{"name": q, "url": "https://x.instructure.com"}])
    r = client.get("/api/sources/canvas/schools", params={"q": "Example"}, headers=H)
    assert r.status_code == 200
    assert r.json()["schools"] == [{"name": "Example", "url": "https://x.instructure.com"}]

    def down(q: str) -> Any:
        raise CanvasError(canvas_api.ErrorKind.NETWORK, "cannot reach")

    monkeypatch.setattr(canvas_api, "find_schools", down)
    assert client.get("/api/sources/canvas/schools", params={"q": "Example"}, headers=H).status_code == 502


class _Main:
    def __init__(self, answer: Any) -> None:
        self.answer, self.asked = answer, []

    def complete(self, prompt: str, schema: Any = None) -> Any:
        self.asked.append(prompt)
        if isinstance(self.answer, Exception):
            raise self.answer
        from linja.backends import ChatResult

        return ChatResult(json.dumps(self.answer), self.answer)


def test_main_gives_the_english_name() -> None:
    from linja import services

    main = _Main({"names": ["Example University", "EU", "Example University", "示例大学", ""]})
    assert services._school_names(main, "示例大学") == ["Example University", "EU"]
    assert "示例大学" in main.asked[0]
    assert services._school_names(_Main(RuntimeError("no AI")), "示例大学") == []


def test_words_in_chinese_are_searched_by_their_english_name(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from linja import services

    def search(q: str) -> list[dict[str, str]]:
        return (
            [{"name": "Example University", "url": "https://canvas.example.edu"}] if q == "Example University" else []
        )

    monkeypatch.setattr(canvas_api, "find_schools", search)
    monkeypatch.setattr(services, "_school_names", lambda main, q: ["Example University"])
    r = client.get("/api/sources/canvas/schools", params={"q": "示例大学"}, headers=H).json()
    assert r == {
        "schools": [{"name": "Example University", "url": "https://canvas.example.edu"}],
        "tried": ["Example University"],
    }
    # English words go straight to the list; Main is not asked.
    monkeypatch.setattr(services, "_school_names", lambda main, q: pytest.fail("Main asked"))
    assert client.get("/api/sources/canvas/schools", params={"q": "Nowhere"}, headers=H).json()["schools"] == []
