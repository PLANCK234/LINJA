"""Coach role (REQUIREMENTS §4.1, §4.6, §4.10): teaches the student. Writes the study
material of each assignment, and (``learning/``) the course knowledge base and
questions. Never touches deliverables, never submits. Single text-in calls.
"""

from __future__ import annotations

from linja.backends import BackendError, ChatBackend, Usage
from linja.packs.loader import data_block

DISTILL_TASK = """You are the Coach role of LINJA. Write study material for the student from a completed assignment.
Do not run any commands. Write in {language}, in Markdown. Keep it concise and useful for review.

Cover, with a heading for each:
1. What this assignment tests.
2. Prerequisite knowledge.
3. Approach and key decisions in the solution.
4. Where marks are easily lost.
5. What you learn from it, plus 2-3 self-test questions (answers at the end).

Be honest about anything the solution did not complete; do not present unfinished parts as done.
{pack_guidance}"""


def distill(chat: ChatBackend, sections: list[tuple[str, str]], pack_guidance: str, language: str) -> tuple[str, Usage]:
    _, block = data_block(sections)
    guidance = f"\nPack guidance:\n{pack_guidance.strip()}\n" if pack_guidance.strip() else ""
    prompt = DISTILL_TASK.format(language=language, pack_guidance=guidance) + f"\n{block}\n"
    result = chat.complete(prompt)
    if not result.text.strip():
        raise BackendError("distillation returned empty text")
    return result.text, result.usage
