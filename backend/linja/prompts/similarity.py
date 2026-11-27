"""Soft retrieval for the prompt compiler (ARCHITECTURE 9.1): TF-IDF vectors and cosine
similarity in plain Python, no dependency. English is split into words, Chinese into
overlapping two-character pieces, so "数学分析" matches "分析" and "数学" both."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable

_WORD = re.compile(r"[a-z][a-z+#]{1,}")
_HAN = re.compile(r"[一-鿿]+")
_STOP = {
    "the", "and", "for", "with", "from", "into", "this", "that", "are", "was", "will", "you", "your", "our",
    "course", "lecture", "week", "slides", "slide", "notes", "class", "introduction", "intro", "chapter",
    "part", "pdf", "pptx", "docx", "assignment", "homework", "lab", "final", "midterm", "exam", "fall",
    "spring", "summer", "winter", "semester", "term", "university", "page", "section",
}  # fmt: skip


def tokens(text: str) -> list[str]:
    low = (text or "").lower()
    # A light stem: the first five letters, so "probabilistic" meets "probability" and
    # "graphical" meets "graph".
    out = [w[:5] for w in _WORD.findall(low) if w not in _STOP]
    for run in _HAN.findall(low):
        out.extend(run[i : i + 2] for i in range(len(run) - 1))
        if len(run) == 1:
            out.append(run)
    return out


class Index:
    """A small TF-IDF index over named documents."""

    def __init__(self, docs: Iterable[tuple[str, str]]) -> None:
        self.names: list[str] = []
        counts: list[Counter[str]] = []
        for name, text in docs:
            self.names.append(name)
            counts.append(Counter(tokens(text)))
        df: Counter[str] = Counter()
        for c in counts:
            df.update(c.keys())
        n = len(counts) or 1
        self.idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}
        self.vectors = [self._vector(c) for c in counts]

    def _vector(self, c: Counter[str]) -> dict[str, float]:
        v = {t: (1 + math.log(f)) * self.idf.get(t, 0.0) for t, f in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def search(self, text: str, k: int = 5) -> list[tuple[str, float]]:
        q = self._vector(Counter(t for t in tokens(text) if t in self.idf))
        scored = [
            (name, sum(w * vec.get(t, 0.0) for t, w in q.items()))
            for name, vec in zip(self.names, self.vectors, strict=True)
        ]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:k]
