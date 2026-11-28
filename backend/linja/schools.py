"""Finding a school's Canvas address from a few words of its name, on this computer (owner,
2026-11-28: no AI translation; keep the list, with Chinese names, and match it).

``data/schools.json`` is made by ``tools/schools.py``: every school in Canvas's public school list
(name and address) and, where Wikidata knows it, its Chinese names. A search is matched against the
English and Chinese names: the whole name, part of it, near spellings of Chinese names (shared
pairs of characters), and initials ("HKUST"). Nothing leaves this computer for it."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).with_name("data") / "schools.json"
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯豈-﫿]")
# Words every school has: no help in telling two apart, nor in initials.
_COMMON = {"the", "of", "and", "at", "in", "for", "de", "du", "la", "le"}
LEAST = 0.45  # how good a match must be to be offered
_SCHOOLISH = {"university", "college", "institute", "school", "academy", "polytechnic"}


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().replace("&", " and ")
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def _squeeze(text: str) -> str:
    """Chinese names without spaces and brackets: a bracketed part of a name matches without its brackets."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).lower())


def _pairs(text: str) -> set[str]:
    return {text[i : i + 2] for i in range(len(text) - 1)} or {text}


def _initials(name: str) -> str:
    return "".join(w[0] for w in norm(name).split() if w not in _COMMON and w[0].isalpha())


def _within(short: str, long: str) -> bool:
    """Every character of ``short`` in ``long``, in order: "港科大广州" in "香港科技大学广州"."""
    it = iter(long)
    return all(ch in it for ch in short)


@lru_cache(maxsize=1)
def _counts() -> tuple[dict[str, int], int]:
    """In how many Chinese names each pair of characters is, and how many names there are."""
    seen: dict[str, int] = {}
    names = [z for school in _schools() for z in school["zh"]]
    for z in names:
        for pair in _pairs(z):
            seen[pair] = seen.get(pair, 0) + 1
    return seen, max(1, len(names))


@lru_cache(maxsize=1)
def _weights() -> dict[str, float]:
    """How telling each pair of characters is: "大学" is in most names, "港科" in few."""
    seen, total = _counts()
    return {pair: math.log(1 + total / n) for pair, n in seen.items()}


def _telling(text: str) -> bool:
    """Whether the words name something: at least one pair of characters few names share ("大学"
    alone, in nearly every name, would match them all)."""
    seen, total = _counts()
    return any(seen.get(pair, 0) <= max(1, total // 20) for pair in _pairs(text))


def _similar(a: str, b: str) -> float:
    """Shared pairs of characters, each counted by how telling it is (a weighted Dice coefficient)."""
    w = _weights()
    rare = math.log(1 + max(1, len(w)))
    pa, pb = _pairs(a), _pairs(b)
    size = sum(w.get(x, rare) for x in pa) + sum(w.get(x, rare) for x in pb)
    return 2 * sum(w.get(x, rare) for x in pa & pb) / size if size else 0.0


@lru_cache(maxsize=1)
def _schools() -> list[dict[str, Any]]:
    try:
        rows = json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for name, domain, zh in rows:
        out.append(
            {
                "name": name,
                "url": f"https://{domain}",
                "en": norm(name),
                "initials": _initials(name),
                "zh": [_squeeze(z) for z in zh],
            }
        )
    return out


def _score(q: str, school: dict[str, Any]) -> float:
    if _CJK.search(q):
        s = _squeeze(q)
        telling = _telling(s)
        best = 0.0
        for z in school["zh"]:
            if s == z:
                return 1.0
            if telling and (s in z or z in s):
                best = max(best, 0.7 + 0.3 * min(len(s), len(z)) / max(len(s), len(z)))
            elif telling and len(s) >= 2 and _within(s, z):
                best = max(best, 0.55 + 0.3 * len(s) / len(z))  # a short form: 港科大, 北大
            else:
                best = max(best, _similar(s, z))
        return best
    n = norm(q)
    if not n:
        return 0.0
    if n == school["en"]:
        return 1.0
    initials = 0.85 if n.replace(" ", "") == school["initials"] and len(n) >= 2 else 0.0
    words = [w for w in n.split() if w not in _COMMON] or n.split()
    have = school["en"].split()
    # Each word typed found at the start of a word of the name ("hong kong sci" ~ "hong kong science").
    found = sum(1 for w in words if any(h.startswith(w) for h in have))
    if not found:
        return initials
    share = found / len(words)
    score = 0.5 * share + 0.2 * share * min(1.0, len(n) / max(1, len(school["en"]))) + (0.1 if share == 1 else 0)
    if f" {n} " in f" {school['en']} ":
        score += 0.15  # the words as typed, together: "university of michigan" before "eastern michigan university"
    if _SCHOOLISH & set(have):
        score += 0.08  # a university before a course or a company's training account of the same name
    if len(words) == 1 and words[0] in have:
        score += 0.08  # the very word, as in "… - MIT"
    return min(1.0, max(score, initials))


def search(q: str, limit: int = 8) -> list[dict[str, str]]:
    """The schools best matching what was typed, best first: {name, url}."""
    q = " ".join(q.split())[:80]
    if len(q) < 2:
        return []
    scored = [(score, s) for s in _schools() if (score := _score(q, s)) >= LEAST]
    scored.sort(key=lambda x: (-x[0], len(x[1]["name"])))
    return [{"name": s["name"], "url": s["url"]} for _, s in scored[:limit]]


def available() -> bool:
    return bool(_schools())
