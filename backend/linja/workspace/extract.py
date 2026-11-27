"""Plain text from course material files (PDF, DOCX, text), for Main, which is a
text-in/JSON-out call (ARCHITECTURE §7). Files are untrusted; parse errors are
reported, never fatal."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

MAX_PDF_PAGES = 60
TEXT_SUFFIXES = {".txt", ".md", ".csv", ".py", ".tex", ".json", ".html", ".htm"}


@dataclass
class Extracted:
    text: str
    error: str | None = None


def extract_text(path: Path) -> Extracted:
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            return Extracted(_pdf(path))
        if suffix == ".docx":
            return Extracted(_docx(path))
        if suffix in TEXT_SUFFIXES:
            return Extracted(path.read_text(encoding="utf-8", errors="replace"))
        return Extracted("", f"unsupported file type {suffix or '(none)'}")
    except Exception as err:  # noqa: BLE001 - untrusted files: any parser failure is data, not a crash
        return Extracted("", f"{type(err).__name__}: {err}")


def _pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = reader.pages[:MAX_PDF_PAGES]
    return "\n\n".join((p.extract_text() or "").strip() for p in pages).strip()


def _docx(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)
