"""Turn Canvas HTML (assignment descriptions, syllabus, pages) into plain text and
classified links, plus the rule-based flags of ARCHITECTURE §6.

The HTML is untrusted course content: it is parsed, never executed or followed.
Ported from the M0 spike reader (spikes/m0/page_reader.py); the page-DOM
selectors for L3 stay out until canvas_page exists (M5).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urljoin, urlsplit

VOID_TAGS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }
)  # fmt: skip
SKIP_TEXT_TAGS = frozenset({"script", "style", "noscript", "template", "head"})
BLOCK_TAGS = frozenset(
    {
        "p", "div", "section", "article", "header", "footer", "aside", "main",
        "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "tr",
        "blockquote", "pre", "figure", "figcaption", "dl", "dt", "dd", "hr",
    }
)  # fmt: skip

# Matches Canvas file URLs such as /files/569, /courses/1/files/569/download,
# /api/v1/courses/1/files/569. Documented in file.endpoint_attributes.html only
# indirectly (data-api-returntype="File"); the path shape is observed convention.
FILE_PATH_RE = re.compile(r"^(?:/api/v1)?(?:/(?:courses|groups|users)/\d+)?/files/(\d+)(?:/|$)")

# ARCHITECTURE §6: "very short and mostly external links" is provisionally
# < SHORT_TEXT_CHARS of prose, >= 1 external link, no Canvas attachment.
SHORT_TEXT_CHARS = 200
EXTERNAL_SUBMISSION_TYPES = frozenset({"external_tool"})
# Offline or nothing to submit online (in-class tests, attendance). Not "external
# platform": the task is not elsewhere, it is something only the student can do.
OFFLINE_SUBMISSION_TYPES = frozenset({"on_paper", "none"})


# --------------------------------------------------------------------------- DOM


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict[str, str]
    parent: Node | None = None
    children: list[Node | str] = field(default_factory=list)

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def iter(self) -> list[Node]:
        out: list[Node] = []
        stack: list[Node] = [self]
        while stack:
            node = stack.pop()
            out.append(node)
            stack.extend(reversed([c for c in node.children if isinstance(c, Node)]))
        return out


class _TreeBuilder(HTMLParser):
    """Tolerant tree builder: real pages have unclosed tags, so end tags pop the
    stack only when a matching open element exists."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self._stack: list[Node] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: (v or "") for k, v in attrs}, parent=self._stack[-1])
        self._stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: (v or "") for k, v in attrs}, parent=self._stack[-1])
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i].tag == tag:
                del self._stack[i:]
                return

    def handle_data(self, data: str) -> None:
        self._stack[-1].children.append(data)


def parse_html(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


# -------------------------------------------------------------------------- text


def node_text(node: Node) -> str:
    """Readable plain text: block elements become line breaks, list items get
    bullets, script/style are dropped."""
    parts: list[str] = []

    def walk(n: Node | str) -> None:
        if isinstance(n, str):
            parts.append(n)
            return
        if n.tag in SKIP_TEXT_TAGS:
            return
        if n.tag == "br":
            parts.append("\n")
            return
        block = n.tag in BLOCK_TAGS
        if block:
            parts.append("\n")
        if n.tag == "li":
            parts.append("- ")
        for child in n.children:
            walk(child)
        if block:
            parts.append("\n")

    walk(node)
    lines = [re.sub("[ \\t\\r\\f\\v\\u00a0]+", " ", ln).strip() for ln in "".join(parts).split("\n")]
    out: list[str] = []
    for ln in lines:
        if out and out[-1] == "-" and ln:
            # <li><p>text</p></li>: the block child pushed text off the bullet line.
            out[-1] = f"- {ln}"
            continue
        if not ln and out and out[-1] == "-":
            continue
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


# ------------------------------------------------------------------------- links

LinkKind = Literal["canvas_file", "canvas_other", "external"]


@dataclass
class Link:
    kind: LinkKind
    url: str
    label: str
    source: str  # "a", "img", "iframe"
    file_id: str | None = None
    api_endpoint: str | None = None
    api_returntype: str | None = None


def _same_host(url: str, base_url: str | None) -> bool:
    if not base_url:
        return False
    return urlsplit(url).netloc.lower() == urlsplit(base_url).netloc.lower()


def extract_links(root: Node, base_url: str | None) -> list[Link]:
    links: list[Link] = []
    seen: set[str] = set()
    for node in root.iter():
        if node.tag == "a":
            raw, source = node.attrs.get("href", ""), "a"
        elif node.tag in ("img", "iframe"):
            raw, source = node.attrs.get("src", ""), node.tag
        else:
            continue
        raw = raw.strip()
        if not raw or raw.startswith("#"):
            continue
        relative = urlsplit(raw).scheme == "" and urlsplit(raw).netloc == ""
        url = urljoin(base_url, raw) if base_url else raw
        if urlsplit(url).scheme not in ("http", "https", ""):
            continue  # javascript:, mailto:, data: etc. are never followed
        if url in seen:
            continue
        seen.add(url)

        returntype = node.attrs.get("data-api-returntype") or None
        endpoint = node.attrs.get("data-api-endpoint") or None
        on_canvas = relative or _same_host(url, base_url)
        match = FILE_PATH_RE.match(urlsplit(url).path) if on_canvas else None
        if returntype == "File" or match:
            kind: LinkKind = "canvas_file"
        elif on_canvas or returntype:
            kind = "canvas_other"
        else:
            kind = "external"
        if match is None and endpoint:
            match = FILE_PATH_RE.match(urlsplit(endpoint).path)

        label = node_text(node) if source == "a" else node.attrs.get("alt", "") or node.attrs.get("title", "")
        links.append(
            Link(
                kind=kind,
                url=url,
                label=label,
                source=source,
                file_id=match.group(1) if match and kind == "canvas_file" else None,
                api_endpoint=endpoint,
                api_returntype=returntype,
            )
        )
    return links


# --------------------------------------------------------------- external check


@dataclass
class ExternalCheck:
    """``hit``: task lives on an external platform. ``offline``: offline or no
    online submission. The two are independent TODO categories (ARCHITECTURE §6)."""

    hit: bool
    reasons: list[str]
    offline: bool
    offline_reasons: list[str]


def check_external_platform(submission_types: list[str] | None, text: str, links: list[Link]) -> ExternalCheck:
    """ARCHITECTURE §6 rule-based flags.

    A hit only produces a TODO later; it never blocks anything."""
    reasons: list[str] = []
    offline_reasons: list[str] = []
    for t in submission_types or []:
        if t in EXTERNAL_SUBMISSION_TYPES:
            reasons.append(f"submission_type={t}")
        elif t in OFFLINE_SUBMISSION_TYPES:
            offline_reasons.append(f"submission_type={t}")
    external = [lk for lk in links if lk.kind == "external"]
    has_canvas_files = any(lk.kind == "canvas_file" for lk in links)
    # "Mostly external links": short alone is not enough. A short description that
    # ships Canvas attachments still has its material on Canvas.
    if external and not has_canvas_files:
        prose = text
        for lk in external:
            if lk.label:
                prose = prose.replace(lk.label, "")
        if len(prose.strip()) < SHORT_TEXT_CHARS:
            reasons.append(
                f"short description ({len(prose.strip())} chars excluding link labels) "
                f"with {len(external)} external link(s)"
            )
    return ExternalCheck(
        hit=bool(reasons), reasons=reasons, offline=bool(offline_reasons), offline_reasons=offline_reasons
    )


@dataclass
class HtmlContent:
    text: str
    links: list[Link]

    @property
    def attachments(self) -> list[Link]:
        return [lk for lk in self.links if lk.kind == "canvas_file"]


def read_html(html: str, base_url: str | None) -> HtmlContent:
    root = parse_html(html or "")
    return HtmlContent(text=node_text(root), links=extract_links(root, base_url))
