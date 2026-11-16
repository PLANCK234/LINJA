"""Teacher role (REQUIREMENTS §4.1, ARCHITECTURE §7): reads the rubric and the
work, predicts where marks are lost and suggests fixes. Never redoes the work;
the score is an estimate only."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from linja.backends import BackendError, ChatBackend, Usage
from linja.packs.loader import data_block

_ISSUE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["severity", "criterion", "problem", "suggestion"],
    "properties": {
        "severity": {"type": "string", "enum": ["major", "minor"]},
        "criterion": {"type": "string"},
        "problem": {"type": "string"},
        "suggestion": {"type": "string"},
    },
}
REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["estimated_score", "needs_revision", "summary", "issues"],
    "properties": {
        "estimated_score": {"type": "string"},
        "needs_revision": {"type": "boolean"},
        "summary": {"type": "string"},
        "issues": {"type": "array", "items": _ISSUE},
    },
}

REVIEW_TASK = """You are the Teacher role of LINJA. Grade a student's submission draft against the assignment and its
grading criteria, as a strict but fair marker would. Do not redo the work and do not run any commands.

Return JSON with:
- estimated_score: your estimate in the course's own scale if one is given (e.g. "32/40"), otherwise "".
- needs_revision: true only if fixing your MAJOR issues would clearly change the grade.
- summary: one or two sentences.
- issues: concrete problems, each with severity (major = likely to lose marks; minor = polish), the grading
  criterion it relates to, the problem, and an actionable suggestion. Do not invent requirements that the
  assignment does not state. Parts the report marks as needing the student (personal data, recordings,
  signatures) are not issues of the draft.
{guidance}"""


@dataclass
class TeacherReview:
    estimated_score: str
    needs_revision: bool
    summary: str
    issues: list[dict[str, str]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)

    @property
    def wants_revision(self) -> bool:
        """Revise only for major issues the Teacher itself says matter (§7)."""
        return self.needs_revision and any(i.get("severity") == "major" for i in self.issues)

    def feedback_text(self) -> str:
        lines = [f"Estimated score: {self.estimated_score or 'n/a'}", f"Summary: {self.summary}", ""]
        for i in self.issues:
            lines.append(f"- [{i['severity']}] ({i['criterion']}) {i['problem']} -> {i['suggestion']}")
        return "\n".join(lines)


def review(chat: ChatBackend, sections: list[tuple[str, str]], guidance: str) -> TeacherReview:
    _, block = data_block(sections)
    extra = f"\nCourse-specific grading guidance from the pack:\n{guidance.strip()}\n" if guidance.strip() else ""
    prompt = REVIEW_TASK.format(guidance=extra) + f"\n{block}\n"
    last: BackendError | None = None
    for _ in range(2):  # ARCHITECTURE §7: retry a failed structured output once
        try:
            result = chat.complete(prompt, REVIEW_SCHEMA)
            break
        except BackendError as err:
            last = err
    else:
        assert last is not None
        raise last
    d = result.data
    return TeacherReview(d["estimated_score"], d["needs_revision"], d["summary"], d["issues"], result.usage)
