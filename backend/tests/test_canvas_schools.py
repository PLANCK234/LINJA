"""Finding a school's Canvas address by its name, and addresses typed loosely. No network: the
answers are shaped like the live one recorded in docs/spikes/canvas-school-search."""

from __future__ import annotations

import json
from pathlib import Path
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


# Fictional schools: the list kept on this computer, English and Chinese names (linja/schools.py).
LIST = [
    ["The Example University of Science and Technology (Riverside)", "eust-rs.instructure.com",
     ["示例科技大学（河畔）", "示例科大河畔"]],
    ["Example Polytechnic University", "canvas.expoly.edu", ["示例理工大学"]],
    ["Northfield University", "northfield.instructure.com", ["北原大学"]],
    ["Northfield Community College", "nfcc.instructure.com", []],
    ["Other Arts University", "arts.instructure.com", ["他乡艺术大学"]],
]  # fmt: skip


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from linja import schools

    data = tmp_path / "schools.json"
    data.write_text(json.dumps(LIST, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(schools, "DATA", data)
    schools._schools.cache_clear()
    schools._weights.cache_clear()
    schools._counts.cache_clear()
    yield
    schools._schools.cache_clear()
    schools._weights.cache_clear()
    schools._counts.cache_clear()


@pytest.mark.parametrize(
    ("typed", "first"),
    [
        ("示例科技大学河畔", "The Example University of Science and Technology (Riverside)"),  # no brackets
        ("示例科技大学（河畔）", "The Example University of Science and Technology (Riverside)"),
        ("示例科大", "The Example University of Science and Technology (Riverside)"),  # its short name
        ("科大河畔", "The Example University of Science and Technology (Riverside)"),  # in order, not whole
        ("示例理工", "Example Polytechnic University"),
        ("北原", "Northfield University"),
        ("EUSTR", "The Example University of Science and Technology (Riverside)"),  # initials
        ("example poly", "Example Polytechnic University"),
        ("Northfield", "Northfield University"),
    ],
)
def test_the_list_on_this_computer_knows_english_and_chinese_names(kept: None, typed: str, first: str) -> None:
    from linja import schools

    got = schools.search(typed)
    assert got and got[0]["name"] == first, got
    assert got[0]["url"].startswith("https://")


def test_a_shared_word_like_university_alone_matches_nothing(kept: None) -> None:
    from linja import schools

    assert schools.search("大学") == [], "a word every name has names nothing"
    assert [x["name"] for x in schools.search("他乡大学")][:1] == ["Other Arts University"]
    assert schools.search("完全不相干") == []


def test_canvas_is_asked_only_for_a_school_the_list_does_not_have(
    kept: None, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def search(q: str) -> list[dict[str, str]]:
        asked.append(q)
        return [{"name": "Brand New College", "url": "https://bnc.instructure.com"}] if q == "Brand New" else []

    monkeypatch.setattr(canvas_api, "find_schools", search)
    r = client.get("/api/sources/canvas/schools", params={"q": "示例科大"}, headers=H).json()
    assert r["schools"][0]["url"] == "https://eust-rs.instructure.com" and r["tried"] == [] and asked == []
    r = client.get("/api/sources/canvas/schools", params={"q": "Brand New"}, headers=H).json()
    assert r["schools"] == [{"name": "Brand New College", "url": "https://bnc.instructure.com"}] and asked == [
        "Brand New"
    ]


def test_the_list_that_ships_is_there_and_quick() -> None:
    import time

    from linja import schools

    schools._schools.cache_clear()
    schools._weights.cache_clear()
    schools._counts.cache_clear()
    assert schools.available(), "backend/linja/data/schools.json (tools/schools.py)"
    start = time.perf_counter()
    schools.search("示例")
    schools.search("university")
    assert time.perf_counter() - start < 2, "a search is a moment, not an AI call"
