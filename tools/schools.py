"""Make backend/linja/data/schools.json: every school in Canvas's public school list with its
address, and the Chinese names Wikidata (CC0) has for it, so the school search works on the
student's computer and in Chinese without asking an AI (owner, 2026-11-28).

    uv run --no-project --python 3.12 tools/schools.py [--canvas FILE] [--wikidata FILE]

Canvas's list is read page by page (about 110 pages, a couple of minutes). Wikidata allows one
query a minute at times, so its part takes up to half an hour; --canvas and --wikidata reuse files
an earlier run kept in tools/.schools-cache/ (schools-canvas.json, schools-wikidata.json)."""

from __future__ import annotations

import argparse
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "backend" / "linja" / "data" / "schools.json"
CANVAS = "https://canvas.instructure.com/api/v1/accounts/search"
WIKIDATA = "https://query.wikidata.org/sparql"
AGENT = "LINJA-school-list (open-source study assistant; builds a list of schools now and then)"
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
# Kinds of institution whose Chinese names are looked up (Wikidata items).
KINDS = [
    "Q3918", "Q38723", "Q189004", "Q902104", "Q875538", "Q15936437", "Q23002054", "Q1371037", "Q1188663",
    "Q1663017", "Q494230", "Q2385804", "Q3354859", "Q62078547", "Q1321960", "Q4671277", "Q20971972",
    "Q1244442", "Q2143781", "Q9826",
]  # fmt: skip
CHINESE = ("zh-hans", "zh-cn", "zh", "zh-hant", "zh-hk", "zh-tw")


def get(url: str, accept: str) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": accept})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read(), r.headers.get("Link", "")


def canvas_list() -> list[dict[str, str]]:
    url, rows = f"{CANVAS}?per_page=100", []
    while url:
        body, link = get(url, "application/json")
        rows += [{"name": " ".join(str(x.get("name") or "").split()), "domain": str(x.get("domain") or "")}
                 for x in json.loads(body)]  # fmt: skip
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = m.group(1) if m else ""
        time.sleep(0.2)
    print(f"Canvas: {len(rows)} schools")
    return rows


def wikidata_names() -> dict[str, dict[str, list[str] | str]]:
    rows: dict[str, dict[str, list[str] | str]] = {}
    for qid in KINDS:
        langs = ", ".join(f'"{c}"' for c in CHINESE)
        # Chinese names: the label and its other names too (港科大, 北大).
        query = f"""SELECT ?item ?en ?zh ?alias WHERE {{
  ?item wdt:P31 wd:{qid} .
  {{ ?item rdfs:label ?zh }} UNION {{ ?item skos:altLabel ?zh }} FILTER(LANG(?zh) IN ({langs}))
  ?item rdfs:label ?en . FILTER(LANG(?en) = "en")
  OPTIONAL {{ ?item skos:altLabel ?alias . FILTER(LANG(?alias) = "en") }}
}}"""
        url = WIKIDATA + "?" + urllib.parse.urlencode({"query": query, "format": "json"})
        for attempt in range(4):
            try:
                body, _ = get(url, "application/sparql-results+json")
                break
            except Exception as err:  # noqa: BLE001 - rate limited or busy: wait, try again, then go on
                print(f"{qid}: attempt {attempt + 1} failed ({str(err)[:60]})")
                time.sleep(65)
        else:
            continue
        for b in json.loads(body)["results"]["bindings"]:
            row = rows.setdefault(b["item"]["value"].rsplit("/", 1)[-1], {"en": b["en"]["value"], "zh": [], "alias": []})
            for key, value in (("zh", b["zh"]["value"]), ("alias", b.get("alias", {}).get("value"))):
                if value and value not in row[key]:
                    row[key].append(value)  # type: ignore[union-attr]
        print(f"Wikidata {qid}: {len(rows)} institutions with a Chinese name so far")
        time.sleep(65)
    return rows


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().replace("&", " and ")
    text = re.sub(r"\bthe\b", " ", text)
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def build(canvas: list[dict[str, str]], wiki: dict[str, dict[str, list[str] | str]]) -> list[list[object]]:
    zh_of: dict[str, list[str]] = {}
    for row in wiki.values():
        for en in [row["en"], *row["alias"]]:  # type: ignore[misc]
            zh_of.setdefault(norm(str(en)), []).extend(row["zh"])  # type: ignore[arg-type]
    out, seen = [], set()
    for s in canvas:
        name, domain = s["name"], s["domain"].strip().lower()
        if not name or not _HOST.match(domain) or (name, domain) in seen:
            continue
        seen.add((name, domain))
        # Canvas adds to a name what Wikidata does not ("… - MIT", "… | NUS Users", "… (Staff)"):
        # the name without it is tried too.
        bare = [name, re.split(r"\s+[-|–]\s+", name)[0], re.sub(r"\s*\([^)]*\)\s*$", "", name)]
        zh = [z for b in dict.fromkeys(bare) for z in zh_of.get(norm(b), [])]
        out.append([name, domain, list(dict.fromkeys(zh))[:8]])  # for matching only
    return sorted(out, key=lambda r: (str(r[0]).lower(), str(r[1])))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--canvas", type=Path)
    ap.add_argument("--wikidata", type=Path)
    args = ap.parse_args()
    keep = REPO / "tools" / ".schools-cache"  # the raw downloads, for a rerun; not shipped, not committed
    keep.mkdir(exist_ok=True)
    canvas = json.loads(args.canvas.read_text(encoding="utf-8")) if args.canvas else canvas_list()
    wiki = json.loads(args.wikidata.read_text(encoding="utf-8")) if args.wikidata else wikidata_names()
    (keep / "schools-canvas.json").write_text(json.dumps(canvas, ensure_ascii=False), encoding="utf-8")
    (keep / "schools-wikidata.json").write_text(json.dumps(wiki, ensure_ascii=False), encoding="utf-8")
    rows = build(canvas, wiki)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(REPO)}: {len(rows)} schools, {sum(1 for r in rows if r[2])} with Chinese names, "
          f"{OUT.stat().st_size / 1e6:.1f} MB")  # fmt: skip


if __name__ == "__main__":
    main()
