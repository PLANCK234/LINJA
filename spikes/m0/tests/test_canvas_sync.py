"""Tests for the sync spike against a fake transport. No network, no real data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import canvas_sync as cs

BASE = "https://canvas.example.edu"
TOKEN = "fake-token-123"
COOKIE = "canvas_session=fake-session; _csrf_token=fake%2Bcsrf; log_session_id=abc"


class FakeCanvas:
    """Routes GETs by URL and records the headers each request carried."""

    def __init__(self, routes: dict[str, cs.Response]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: dict[str, str]) -> cs.Response:
        self.calls.append((url, headers))
        if url not in self.routes:
            return cs.Response(404, {"content-type": "text/plain"}, b"nope", url)
        return self.routes[url]


def json_resp(url: str, data: object, *, link: str | None = None, prefix: bool = False) -> cs.Response:
    body = json.dumps(data).encode()
    headers = {"content-type": "application/json; charset=utf-8", "x-request-cost": "0.1"}
    if link:
        headers["link"] = link
    return cs.Response(200, headers, (cs.JSON_HIJACK_PREFIX + body) if prefix else body, url)


COURSES_URL = f"{BASE}/api/v1/courses?enrollment_state=active&include%5B%5D=term&per_page=100"


def test_parse_link_header() -> None:
    value = (
        '<https://c.example/api/v1/x?page=1>; rel="current",'
        '<https://c.example/api/v1/x?page=2>; rel="next",'
        '<https://c.example/api/v1/x?page=9>; rel="last"'
    )
    rels = cs.parse_link_header(value)
    assert rels["next"] == "https://c.example/api/v1/x?page=2"
    assert rels["last"].endswith("page=9")
    assert cs.parse_link_header(None) == {}


def test_token_auth_header_and_pagination() -> None:
    page2 = f"{BASE}/api/v1/courses?page=2&per_page=100"
    fake = FakeCanvas(
        {
            COURSES_URL: json_resp(COURSES_URL, [{"id": 1}], link=f'<{page2}>; rel="next"'),
            page2: json_resp(page2, [{"id": 2}]),
        }
    )
    client = cs.CanvasClient(BASE, "token", TOKEN, fake)
    assert [c["id"] for c in client.list_courses()] == [1, 2]
    assert all(h["Authorization"] == f"Bearer {TOKEN}" for _, h in fake.calls)
    assert all("Cookie" not in h for _, h in fake.calls)


def test_cookie_auth_strips_while1_and_records_evidence() -> None:
    fake = FakeCanvas({COURSES_URL: json_resp(COURSES_URL, [{"id": 1}], prefix=True)})
    client = cs.CanvasClient(BASE, "cookie", "Cookie: " + COOKIE, fake)
    assert client.list_courses() == [{"id": 1}]
    assert fake.calls[0][1]["Cookie"] == COOKIE
    assert "Authorization" not in fake.calls[0][1]
    assert client.evidence.requests[0]["while1_prefix"] is True
    assert client.evidence.cookie_names == ["_csrf_token", "canvas_session", "log_session_id"]


def test_evidence_never_contains_secrets() -> None:
    fake = FakeCanvas({COURSES_URL: json_resp(COURSES_URL, [])})
    client = cs.CanvasClient(BASE, "cookie", COOKIE, fake)
    client.list_courses()
    dumped = json.dumps(client.evidence.__dict__)
    assert "fake-session" not in dumped and "fake%2Bcsrf" not in dumped
    assert "fake" not in repr(client)


def test_pagination_refuses_foreign_host() -> None:
    fake = FakeCanvas({COURSES_URL: json_resp(COURSES_URL, [], link='<https://evil.example/x>; rel="next"')})
    client = cs.CanvasClient(BASE, "token", TOKEN, fake)
    with pytest.raises(cs.CanvasError, match="another host"):
        client.list_courses()


@pytest.mark.parametrize(
    ("status", "pattern"),
    [(401, "401"), (403, "403"), (429, "rate limited"), (500, "HTTP 500")],
)
def test_http_errors_are_explained(status: int, pattern: str) -> None:
    fake = FakeCanvas({COURSES_URL: cs.Response(status, {"content-type": "application/json"}, b"{}", COURSES_URL)})
    client = cs.CanvasClient(BASE, "token", TOKEN, fake)
    with pytest.raises(cs.CanvasError, match=pattern):
        client.list_courses()


def test_html_response_means_not_authenticated() -> None:
    fake = FakeCanvas({COURSES_URL: cs.Response(200, {"content-type": "text/html"}, b"<html>", COURSES_URL)})
    client = cs.CanvasClient(BASE, "cookie", COOKIE, fake)
    with pytest.raises(cs.CanvasError, match="not authenticated"):
        client.list_courses()


def test_redirect_to_login_is_reported() -> None:
    fake = FakeCanvas({COURSES_URL: cs.Response(302, {"location": "/login/saml"}, b"", COURSES_URL)})
    client = cs.CanvasClient(BASE, "cookie", COOKIE, fake)
    with pytest.raises(cs.CanvasError, match="login page"):
        client.list_courses()


def test_download_does_not_leak_credentials_to_storage_host(tmp_path: Path) -> None:
    file_api = f"{BASE}/api/v1/files/2201"
    dl = f"{BASE}/files/2201/download?download_frd=1"
    storage = "https://files.storage.example/signed/abc?sig=xyz"
    fake = FakeCanvas(
        {
            file_api: json_resp(file_api, {"id": 2201, "display_name": "starter.zip", "url": dl, "size": 5}),
            dl: cs.Response(302, {"location": storage}, b"", dl),
            storage: cs.Response(200, {"content-type": "application/zip"}, b"PK\x03\x04!", storage),
        }
    )
    client = cs.CanvasClient(BASE, "token", TOKEN, fake)
    path = client.download(client.get_file("2201"), tmp_path)
    assert path.read_bytes() == b"PK\x03\x04!"
    headers_by_url = dict(fake.calls)
    assert "Authorization" in headers_by_url[dl]
    assert "Authorization" not in headers_by_url[storage]
    assert client.evidence.requests[-1]["redirects"] == ["files.storage.example (no credentials)"]
    # A second download never overwrites the first.
    assert client.download(client.get_file("2201"), tmp_path).name == "starter-2.zip"


def test_get_file_refuses_foreign_endpoint() -> None:
    client = cs.CanvasClient(BASE, "token", TOKEN, FakeCanvas({}))
    with pytest.raises(cs.CanvasError, match="refusing"):
        client.get_file("https://evil.example/api/v1/files/1")


def test_download_without_url_explains() -> None:
    client = cs.CanvasClient(BASE, "token", TOKEN, FakeCanvas({}))
    with pytest.raises(cs.CanvasError, match="no download url"):
        client.download({"id": 1, "locked_for_user": True}, Path("unused"))


def test_base_url_must_be_https() -> None:
    with pytest.raises(cs.CanvasError):
        cs.CanvasClient("http://canvas.example.edu", "token", TOKEN, FakeCanvas({}))


def test_transport_only_ever_issues_get() -> None:
    # Guard for AGENTS.md rule 2: the spike has no write path at all.
    source = Path(cs.__file__).read_text(encoding="utf-8")
    assert 'method="GET"' in source
    for verb in ("POST", "PUT", "DELETE", "PATCH"):
        assert f'method="{verb}"' not in source


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('a<b>:c"d.pdf', "a_b__c_d.pdf"),
        ("CON.txt", "_CON.txt"),
        ("trailing. ", "trailing"),
        ("", "file"),
    ],
)
def test_safe_filename(raw: str, expected: str) -> None:
    assert cs.safe_filename(raw) == expected


def test_safe_filename_length() -> None:
    assert len(cs.safe_filename("x" * 500 + ".pdf")) <= 120


def test_summarize_assignment_uses_reader() -> None:
    a = {
        "id": 9,
        "name": "HW",
        "description": '<p>Go to <a href="https://ext.example.org/hw">site</a></p>',
        "submission_types": ["external_tool"],
        "rubric": [{"description": "Correctness", "points": 5, "ratings": [{"description": "Full", "points": 5}]}],
    }
    s = cs.summarize_assignment(a, BASE)
    assert s["has_rubric"] is True
    assert s["rubric"][0]["ratings"][0]["points"] == 5
    assert s["reader"]["external"]["hit"] is True
    assert s["reader"]["external"]["offline"] is False


def test_main_refuses_output_inside_repo(capsys: pytest.CaptureFixture[str]) -> None:
    repo = Path(cs.__file__).resolve().parents[2]
    code = cs.main(["--base-url", BASE, "--auth", "token", "--out", str(repo / "x"), "courses"])
    assert code == 2
    assert "inside the repository" in capsys.readouterr().err


def test_material_name_filter_skips_course_codes() -> None:
    assert cs.MATERIAL_NAME_RE.search("Grading Rubric.pdf")
    assert cs.MATERIAL_NAME_RE.search("课程大纲.docx")
    assert not cs.MATERIAL_NAME_RE.search("AIXX1234 Lecture 3.pdf")


def test_policy_excerpts_are_verbatim_and_not_overlapping() -> None:
    text = "Intro. Use of generative AI tools such as ChatGPT must be disclosed. End."
    ex = cs.policy_excerpts(text, width=40)
    assert len(ex) == 1
    assert "generative AI" in ex[0]
    assert cs.policy_excerpts("Nothing relevant in AIXX1234.") == []


def test_context_tolerates_forbidden_endpoints(tmp_path: Path) -> None:
    b = f"{BASE}/api/v1/courses/5"

    def paged(path: str, extra: str = "") -> str:
        return f"{b}{path}?{extra}per_page=100"

    files_url = paged("/files")
    fake = FakeCanvas(
        {
            paged("/tabs"): json_resp(paged("/tabs"), [{"id": "home"}, {"id": "syllabus"}]),
            f"{b}?include%5B%5D=syllabus_body": json_resp(
                f"{b}?include%5B%5D=syllabus_body",
                {
                    "default_view": "wiki",
                    "syllabus_body": "<p>Generative AI use must be acknowledged.</p>"
                    '<a href="/courses/5/files/77" data-api-endpoint="https://canvas.example.edu/api/v1/courses/5/files/77"'
                    ' data-api-returntype="File">Grading Rubric.pdf</a>',
                },
            ),
            f"{b}/front_page": cs.Response(404, {"content-type": "application/json"}, b"{}", f"{b}/front_page"),
            paged("/modules", "include%5B%5D=items&"): json_resp(
                paged("/modules", "include%5B%5D=items&"),
                [{"name": "Course Info", "items": [{"type": "File", "title": "Syllabus.pdf", "content_id": 78}]}],
            ),
            files_url: cs.Response(403, {"content-type": "application/json"}, b"{}", files_url),
            paged("/rubrics"): cs.Response(401, {"content-type": "application/json"}, b"{}", paged("/rubrics")),
            f"{b}/files/77": json_resp(f"{b}/files/77", {"id": 77, "display_name": "Grading Rubric.pdf"}),
        }
    )
    client = cs.CanvasClient(BASE, "cookie", COOKIE, fake)
    result = cs.cmd_context(client, tmp_path, "5", download_candidates=0)
    names = {c["name"] for c in result["material_candidates"]}
    assert names == {"Grading Rubric.pdf", "Syllabus.pdf"}
    assert result["ai_policy_excerpts"]["syllabus"]
    assert "files" not in result and "rubrics" not in result
    assert any(n.startswith("files:") for n in client.evidence.notes)
