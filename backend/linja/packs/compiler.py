"""Prompt compiler (owner, 2026-11-17): assembles a role's prompt from its task, the
student's own (trusted) input, and course data in budgeted sections.

Every section has a budget so one huge file cannot crowd out the rest, and the whole
data block has a ceiling well under the AI backend's input limit. Course data stays
inside the data block (ARCHITECTURE §9, §15); only the student's own words and the
role's task are outside it. The compiled prompt is archived with the run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from linja.packs.loader import data_block

TOTAL_BUDGET = 400_000  # characters of course data per prompt


@dataclass
class Section:
    title: str
    text: str
    budget: int


@dataclass
class PromptCompiler:
    task: str
    total_budget: int = TOTAL_BUDGET
    trusted: list[tuple[str, str]] = field(default_factory=list)
    data: list[Section] = field(default_factory=list)
    tail: str = ""  # instructions repeated after the data (e.g. the output format)

    def add_trusted(self, title: str, text: str) -> PromptCompiler:
        if text.strip():
            self.trusted.append((title, text.strip()))
        return self

    def add_data(self, title: str, text: str, budget: int) -> PromptCompiler:
        if text.strip():
            self.data.append(Section(title, text.strip(), budget))
        return self

    def sections(self) -> list[tuple[str, str]]:
        """Data sections cut to their own budget, then to the total, in order."""
        out, used = [], 0
        for s in self.data:
            room = min(s.budget, self.total_budget - used)
            if room <= 0:
                break
            piece = s.text[:room]
            used += len(piece)
            out.append((s.title, piece + ("\n[...truncated]" if len(piece) < len(s.text) else "")))
        return out

    def compile(self) -> str:
        parts = [self.task.strip()]
        for title, text in self.trusted:
            parts.append(f"## {title}\n\n{text}")
        sections = self.sections()
        if sections:
            _, block = data_block(sections)
            parts.append(block)
        if self.tail.strip():
            parts.append(self.tail.strip())
        return "\n\n".join(parts) + "\n"

    def archive(self, path: Path) -> str:
        prompt = self.compile()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(prompt, encoding="utf-8")
        return prompt
