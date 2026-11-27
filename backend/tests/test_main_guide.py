"""Main knows LINJA well enough to walk a student through it, also without an AI (REQUIREMENTS §8.1
Main 了解 LINJA 的每一处, “我想学某某”, 出了问题先自己解决)."""

from __future__ import annotations

from typing import Any

from linja import pet_talk, prompts, services
from linja.backends import BackendError
from linja.selfcourse import service as self_service


def test_the_guide_names_real_buttons() -> None:
    """Every "English | 中文" pair in the guide is a label the pages really use."""
    import json
    import re
    from pathlib import Path

    web = Path(__file__).resolve().parents[2] / "apps" / "web" / "src" / "i18n"
    en = set(json.loads((web / "en.json").read_text("utf-8")).values())
    zh = set(json.loads((web / "zh-CN.json").read_text("utf-8")).values())
    shell = Path(__file__).resolve().parents[2] / "apps" / "desktop" / "src-tauri" / "i18n"
    en |= set(json.loads((shell / "en.json").read_text("utf-8")).values())
    zh |= set(json.loads((shell / "zh-CN.json").read_text("utf-8")).values())
    pairs = re.findall(r'"([^"|]+) \| ([^"]+)"', prompts._read("main/guide.md"))
    pairs = [p for p in pairs if p != ("English", "中文")]  # the guide's own note on the format
    assert len(pairs) > 15

    def bare(s: str) -> str:
        return "".join(s.split())  # the guide wraps its lines; labels are compared without spaces

    en, zh = {bare(v) for v in en}, {bare(v) for v in zh}
    for e, z in pairs:
        assert bare(e) in en, e
        assert bare(z) in zh, z


def test_without_an_ai_the_first_questions_still_get_answers() -> None:
    assert "设置" in (pet_talk.builtin_answer("LINJA 能做什么，怎么开始？") or "")
    assert pet_talk.builtin_answer("怎么隐藏桌宠") is not None
    assert pet_talk.builtin_answer("how do I hide the pet?") is not None
    assert pet_talk.builtin_answer("今天天气怎么样") is None


def test_a_failed_ai_falls_back_to_the_built_in_answer(ctx: services.Context) -> None:
    class Down:
        def complete(self, *a: Any, **k: Any) -> Any:
            raise BackendError("codex was not found on this computer")

    ctx.backend_factory = lambda cfg, scratch: Down()
    conn = ctx.connect()
    out = self_service.home_say(ctx, conn, "怎么把桌宠隐藏？")
    said = pet_talk.messages(conn)
    assert out.get("reply_id") and said[-1]["status"] == "done" and "隐藏" in said[-1]["body"]
    conn.close()


def test_i_want_to_learn_says_where_things_are_and_offers_to_collect(ctx: services.Context) -> None:
    class Main:
        def complete(self, prompt: str, schema: Any = None, **k: Any) -> Any:
            from linja.backends import ChatResult

            if "Decide what the student wants" in prompt:
                data = {"intent": "create_course", "topic": "PDE", "details": "", "adjust": [], "reason": ""}
                return ChatResult("", data)
            raise BackendError("not in this test")

    ctx.backend_factory = lambda cfg, scratch: Main()
    conn = ctx.connect()
    self_service.home_say(ctx, conn, "我想学 PDE")
    body = pet_talk.messages(conn)[-1]["body"]
    assert "PDE" in body and "资料" in body and "Searcher" in body
    row = conn.execute("SELECT * FROM course WHERE source = 'self'").fetchone()
    assert str(self_service.folders(row)["materials"]) in body
    # "Collect material for PDE" then goes into that course, not a new one.
    assert self_service._course_named(conn, "PDE")["id"] == row["id"]
    conn.close()
