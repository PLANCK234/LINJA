"""M0 spike: extract the task text and attachment links from Canvas assignment HTML.

Two inputs are supported:

* ``description`` -- the ``description`` HTML fragment returned by the Canvas
  assignments API (L1/L2).
* ``page`` -- a full assignment page saved from a browser (stands in for what the
  L3 built-in window would see).

The page DOM is NOT documented by Instructure. The selectors in ``PAGE_SELECTORS``
are guesses that this spike exists to verify; every result reports which selector
matched so a wrong guess is visible instead of silently producing garbage.

Assignment HTML is untrusted input. This module only parses it; nothing in it is
executed or followed.

Standard library only. Throwaway code: see docs/spikes/m0-canvas.local.md.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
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


@dataclass(frozen=True)
class Selector:
    """Tiny subset of CSS: an optional ancestor constraint plus tag/id/classes."""

    tag: str | None = None
    id: str | None = None
    classes: frozenset[str] = frozenset()
    within_id: str | None = None

    def describe(self) -> str:
        own = (self.tag or "") + (f"#{self.id}" if self.id else "")
        own += "".join(f".{c}" for c in sorted(self.classes))
        return f"#{self.within_id} {own}" if self.within_id else own

    def matches(self, node: Node) -> bool:
        if self.tag and node.tag != self.tag:
            return False
        if self.id and node.attrs.get("id") != self.id:
            return False
        if self.classes and not self.classes <= node.classes:
            return False
        if self.within_id:
            anc = node.parent
            while anc is not None and anc.attrs.get("id") != self.within_id:
                anc = anc.parent
            if anc is None:
                return False
        return True


def find_first(root: Node, selector: Selector) -> Node | None:
    for node in root.iter():
        if selector.matches(node):
            return node
    return None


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


# ----------------------------------------------------------------------- results


@dataclass
class Extraction:
    kind: Literal["description", "page"]
    title: str | None
    text: str
    due_raw: str | None
    links: list[Link]
    external: ExternalCheck
    matched: dict[str, str]
    failures: list[str]

    @property
    def attachments(self) -> list[Link]:
        return [lk for lk in self.links if lk.kind == "canvas_file"]

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["attachment_count"] = len(self.attachments)
        return d


def extract_from_description(
    html: str,
    base_url: str | None = None,
    submission_types: list[str] | None = None,
    title: str | None = None,
) -> Extraction:
    root = parse_html(html or "")
    text = node_text(root)
    links = extract_links(root, base_url)
    failures = [] if text or links else ["description is empty"]
    return Extraction(
        kind="description",
        title=title,
        text=text,
        due_raw=None,
        links=links,
        external=check_external_platform(submission_types, text, links),
        matched={},
        failures=failures,
    )


# Unverified guesses at the Canvas assignment page DOM, tried in order.
PAGE_SELECTORS: dict[str, list[Selector]] = {
    "title": [
        Selector(tag="h1", classes=frozenset({"title"}), within_id="assignment_show"),
        Selector(tag="h1", classes=frozenset({"title"})),
        Selector(tag="h2", classes=frozenset({"title"}), within_id="assignment_show"),
    ],
    "description": [
        Selector(classes=frozenset({"description", "user_content"}), within_id="assignment_show"),
        Selector(classes=frozenset({"description", "user_content"})),
        Selector(classes=frozenset({"user_content"}), within_id="assignment_show"),
    ],
    "due": [
        Selector(classes=frozenset({"date_text"}), within_id="assignment_show"),
        Selector(classes=frozenset({"date_text"})),
        Selector(tag="time"),
    ],
}


def extract_from_page(html: str, base_url: str | None = None, submission_types: list[str] | None = None) -> Extraction:
    root = parse_html(html or "")
    matched: dict[str, str] = {}
    failures: list[str] = []
    found: dict[str, Node] = {}
    for part, candidates in PAGE_SELECTORS.items():
        for sel in candidates:
            node = find_first(root, sel)
            if node is not None:
                found[part] = node
                matched[part] = sel.describe()
                break

    title: str | None = node_text(found["title"]) if "title" in found else None
    if not title:
        title_tag = find_first(root, Selector(tag="title"))
        if title_tag is not None:
            # <title> is a weak fallback: it usually carries the course name too.
            title = "".join(c for c in title_tag.children if isinstance(c, str)).strip() or None
            if title:
                matched["title"] = "title (fallback)"
    if not title:
        failures.append("title not found")

    due_raw: str | None = None
    if "due" in found:
        node = found["due"]
        due_raw = node.attrs.get("datetime") or node_text(node) or None
    if due_raw is None:
        failures.append("due date not found (may simply have none)")

    if "description" in found:
        desc = found["description"]
        text = node_text(desc)
        links = extract_links(desc, base_url)
    else:
        # Without a confident description node, scanning the whole page would mix
        # navigation chrome into the task. Report failure so the caller falls back
        # to "user picks the content manually" (ARCHITECTURE §6).
        text, links = "", []
        failures.append("description not found; fall back to manual selection")

    return Extraction(
        kind="page",
        title=title,
        text=text,
        due_raw=due_raw,
        links=links,
        external=check_external_platform(submission_types, text, links),
        matched=matched,
        failures=failures,
    )


def outline(html: str, max_depth: int = 12) -> str:
    """Tag/id/class skeleton with all text removed, so page structure can be shared
    in an issue or spike note without leaking course content."""
    lines: list[str] = []

    def walk(node: Node, depth: int) -> None:
        if depth > max_depth or node.tag in SKIP_TEXT_TAGS:
            return
        if node.tag != "#root":
            ident = f"#{node.attrs['id']}" if node.attrs.get("id") else ""
            cls = "".join(f".{c}" for c in sorted(node.classes))
            extra = " [data-api-returntype]" if "data-api-returntype" in node.attrs else ""
            lines.append("  " * depth + node.tag + ident + cls + extra)
        for child in node.children:
            if isinstance(child, Node):
                walk(child, depth + 1)

    walk(parse_html(html), -1)
    return "\n".join(lines)


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("html_file", type=Path, help="saved page or description HTML")
    parser.add_argument("--kind", choices=["page", "description"], default="page")
    parser.add_argument("--base-url", help="Canvas origin, e.g. https://school.instructure.com")
    parser.add_argument("--submission-type", action="append", default=[], help="repeatable; feeds the external check")
    parser.add_argument("--outline", action="store_true", help="print the text-free DOM skeleton only")
    args = parser.parse_args(argv)

    html = args.html_file.read_text(encoding="utf-8", errors="replace")
    if args.outline:
        print(outline(html))
        return 0
    if args.kind == "page":
        result = extract_from_page(html, args.base_url, args.submission_type)
    else:
        result = extract_from_description(html, args.base_url, args.submission_type)
    json.dump(result.to_dict(), sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 1 if "description not found; fall back to manual selection" in result.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
