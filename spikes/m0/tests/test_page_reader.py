"""Tests for the page reader. All fixtures are invented; no real course content."""

from __future__ import annotations

import page_reader as pr

BASE = "https://canvas.example.edu"

DESCRIPTION = """
<p>Implement <strong>merge sort</strong> and analyse its complexity.</p>
<ul><li>Part A: code</li><li>Part B: write-up</li></ul>
<p>Starter code:
  <a class="instructure_file_link" title="starter.zip"
     href="https://canvas.example.edu/courses/11/files/2201?wrap=1"
     data-api-endpoint="https://canvas.example.edu/api/v1/courses/11/files/2201"
     data-api-returntype="File">starter.zip</a>
</p>
<p>See also <a href="/courses/11/pages/style-guide"
   data-api-endpoint="https://canvas.example.edu/api/v1/courses/11/pages/style-guide"
   data-api-returntype="Page">the style guide</a>
   and <a href="https://docs.python.org/3/">Python docs</a>.</p>
<img src="/courses/11/files/2202/preview" alt="diagram.png">
<a href="javascript:alert(1)">bad</a>
<a href="#top">top</a>
<script>ignore_me()</script>
"""


def test_description_text_keeps_structure_and_drops_script() -> None:
    r = pr.extract_from_description(DESCRIPTION, BASE)
    assert "merge sort" in r.text
    assert "- Part A: code" in r.text
    assert "ignore_me" not in r.text
    assert r.failures == []


def test_description_links_are_classified() -> None:
    r = pr.extract_from_description(DESCRIPTION, BASE)
    by_label = {lk.label: lk for lk in r.links}
    starter = by_label["starter.zip"]
    assert starter.kind == "canvas_file"
    assert starter.file_id == "2201"
    assert starter.api_endpoint == "https://canvas.example.edu/api/v1/courses/11/files/2201"
    assert by_label["the style guide"].kind == "canvas_other"
    assert by_label["Python docs"].kind == "external"
    image = by_label["diagram.png"]
    assert (image.kind, image.source, image.file_id) == ("canvas_file", "img", "2202")
    assert image.url == "https://canvas.example.edu/courses/11/files/2202/preview"
    assert len(r.attachments) == 2


def test_unsafe_and_fragment_links_are_ignored() -> None:
    r = pr.extract_from_description(DESCRIPTION, BASE)
    assert all(not lk.url.startswith("javascript:") for lk in r.links)
    assert all(lk.label != "top" for lk in r.links)


def test_file_link_on_other_host_is_external() -> None:
    html = '<a href="https://evil.example.com/courses/1/files/5">x</a>'
    r = pr.extract_from_description(html, BASE)
    assert r.links[0].kind == "external"
    assert r.links[0].file_id is None


def test_links_are_deduplicated() -> None:
    html = '<a href="/files/7">a</a><a href="/files/7">b</a>'
    assert len(pr.extract_from_description(html, BASE).links) == 1


def test_empty_description_reports_failure() -> None:
    r = pr.extract_from_description("", BASE)
    assert r.failures == ["description is empty"]


def test_external_by_submission_type() -> None:
    r = pr.extract_from_description(DESCRIPTION, BASE, ["external_tool"])
    assert r.external.hit
    assert "submission_type=external_tool" in r.external.reasons


def test_on_paper_and_none_are_offline_not_external() -> None:
    for t in ("on_paper", "none"):
        r = pr.extract_from_description(DESCRIPTION, BASE, [t])
        assert not r.external.hit
        assert r.external.offline
        assert r.external.offline_reasons == [f"submission_type={t}"]


def test_external_by_short_text_with_external_link() -> None:
    html = '<p>Complete it on <a href="https://quiz.example.org/hw3">the quiz site</a>.</p>'
    r = pr.extract_from_description(html, BASE, ["online_upload"])
    assert r.external.hit
    assert r.external.reasons[0].startswith("short description")


def test_long_description_with_external_link_is_not_external() -> None:
    r = pr.extract_from_description("<p>" + "word " * 100 + '<a href="https://x.org">ref</a></p>', BASE)
    assert not r.external.hit


def test_no_external_signal() -> None:
    r = pr.extract_from_description(DESCRIPTION, BASE, ["online_upload"])
    assert not r.external.hit
    assert r.external.reasons == []
    assert not r.external.offline


PAGE = f"""<!doctype html><html><head><title>HW3: Sorting</title>
<script>window.ENV = {{"secret": 1}};</script></head>
<body><nav><a href="/courses">Courses</a></nav>
<div id="content"><div id="assignment_show">
  <h1 class="title">HW3: Sorting</h1>
  <ul class="student-assignment-overview">
    <li><span class="title">Due</span><span class="value"><span class="date_text">Nov 20 at 11:59pm</span></span></li>
  </ul>
  <div class="description user_content">{DESCRIPTION}</div>
</div></div></body></html>"""


def test_page_extraction_uses_assignment_selectors() -> None:
    r = pr.extract_from_page(PAGE, BASE)
    assert r.title == "HW3: Sorting"
    assert r.matched["title"] == "#assignment_show h1.title"
    assert r.due_raw == "Nov 20 at 11:59pm"
    assert "merge sort" in r.text
    assert "Courses" not in r.text  # navigation chrome excluded
    assert len(r.attachments) == 2
    assert r.failures == []


def test_page_without_description_falls_back_to_manual() -> None:
    html = "<html><head><title>Some page</title></head><body><p>hello</p></body></html>"
    r = pr.extract_from_page(html, BASE)
    assert r.title == "Some page"
    assert r.matched["title"] == "title (fallback)"
    assert "description not found; fall back to manual selection" in r.failures
    assert r.text == ""
    assert r.links == []


def test_page_with_time_element_uses_datetime_attribute() -> None:
    html = (
        '<h1 class="title">T</h1><time datetime="2026-11-20T23:59:00Z">soon</time>'
        '<div class="description user_content"><p>x</p></div>'
    )
    r = pr.extract_from_page(html, BASE)
    assert r.due_raw == "2026-11-20T23:59:00Z"


def test_tolerates_unclosed_and_stray_tags() -> None:
    html = '<div class="description user_content"><p>one<p>two</span><li>three</div><p>after'
    r = pr.extract_from_page(html, BASE)
    assert "one" in r.text and "two" in r.text and "three" in r.text
    assert "after" not in r.text


def test_outline_has_no_text() -> None:
    skeleton = pr.outline(PAGE)
    assert "div#assignment_show" in skeleton
    assert "a.instructure_file_link [data-api-returntype]" in skeleton
    assert "merge sort" not in skeleton
    assert "secret" not in skeleton


def test_cli_returns_1_when_description_missing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "p.html"
    f.write_text("<p>nothing</p>", encoding="utf-8")
    assert pr.main([str(f)]) == 1
    f.write_text(PAGE, encoding="utf-8")
    assert pr.main([str(f), "--base-url", BASE]) == 0


def test_list_item_wrapping_paragraph_keeps_bullet_on_text() -> None:
    r = pr.extract_from_description("<ul><li><p>Max length: 5 minutes.</p></li><li><p>MP4.</p></li></ul>", BASE)
    assert r.text == "- Max length: 5 minutes.\n\n- MP4."
