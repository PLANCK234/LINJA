"""Two languages (REQUIREMENTS §4.10.01, ARCHITECTURE 9.2): catalogs, names on disk,
to-dos, and translations of learning content that never touch what is graded."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from linja import i18n, services
from linja.backends import BackendError, ChatResult, Usage
from linja.core import todos
from linja.learning import compiler, mistakes, practice, translate
from linja.scheduler import executor as executor_mod
from linja.settings import config as cfgmod

REPO = Path(__file__).parents[2]
CATALOGS = {
    "backend": REPO / "backend/linja/i18n",
    "web": REPO / "apps/web/src/i18n",
    "shell": REPO / "apps/desktop/src-tauri/i18n",
}


def _names(text: str) -> list[str]:
    return sorted(re.findall(r"\{(\w+)\}", text))


@pytest.mark.parametrize("where", CATALOGS)
def test_catalogs_have_the_same_keys_and_placeholders(where: str) -> None:
    en = json.loads((CATALOGS[where] / "en.json").read_text("utf-8"))
    zh = json.loads((CATALOGS[where] / "zh-CN.json").read_text("utf-8"))
    assert set(en) == set(zh)
    assert [k for k in en if _names(en[k]) != _names(zh[k])] == []
    assert [k for k in en if not en[k].strip()] == []
    # An English catalog with Chinese in it is an untranslated entry (the switch names itself).
    assert [k for k in en if re.search(r"[一-鿿]", en[k]) and k != "lang.toZh"] == []
    assert [k for k, v in en.items() if "!" in v] == []  # DESIGN §8


def test_english_is_the_default() -> None:
    assert cfgmod.UiSettings(language="en").language == "en"
    raw = (Path(cfgmod.__file__)).read_text("utf-8")
    assert 'DEFAULT_LANGUAGE = "en"' in raw


def test_names_on_disk_do_not_follow_the_language() -> None:
    i18n.set_language("en")
    assert i18n.disk("library.root") == i18n.t("library.root", "zh-CN") != i18n.t("library.root")


def test_relocalize_renders_again_and_leaves_other_text_alone() -> None:
    zh = i18n.t("todo.needs_user", "zh-CN", item="Sign the form", reason="personal")
    assert i18n.relocalize(zh, "todo.", "en") == i18n.t(
        "todo.needs_user", "en", item="Sign the form", reason="personal"
    )
    assert i18n.relocalize("something else", "todo.", "en") == "something else"


def test_todos_are_the_same_todo_in_both_languages(conn: sqlite3.Connection) -> None:
    for lang in ("en", "zh"):
        i18n.set_language(lang)
        todos.add(conn, todos.NewTodo(todos.Kind.FALLBACK, "info", i18n.t("todo.fallback_missed")), dedupe=True)
    rows = todos.open_todos(conn)
    assert len(rows) == 1
    for lang in ("en", "zh"):
        i18n.set_language(lang)
        assert todos.shown(rows[0])["body"] == i18n.t("todo.fallback_missed")


# -------------------------------------------------------------- which language


def test_language_of_ignores_formulas_and_code() -> None:
    assert translate.language_of("The learning rate controls the step size.") == "en"
    assert translate.language_of("学习率 (learning rate) 控制每一步的大小。") == "zh"
    assert translate.language_of("损失 $\\mathrm{softmax}(x_i) = \\frac{a}{b}$ `def train(model, data):`") == "zh"


def _course(conn: sqlite3.Connection) -> int:
    cur = conn.execute(
        "INSERT INTO course (source, external_id, name, code, dir) VALUES ('local', '1', 'C', 'ABCD 1000', 'd')"
    )
    return int(cur.lastrowid or 0)


def _point(conn: sqlite3.Connection, cid: int, title: str, body: str) -> int:
    cur = conn.execute(
        "INSERT INTO knowledge_point (course_id, chapter, title, body, created_at, updated_at) "
        "VALUES (?, 'Basics', ?, ?, '2026-01-01', '2026-01-01')",
        (cid, title, body),
    )
    return int(cur.lastrowid or 0)


def _question(
    conn: sqlite3.Connection, cid: int, kp: int, kind: str, stem: str, options: list[str], answer: str
) -> int:
    cur = conn.execute(
        "INSERT INTO question (course_id, knowledge_point_id, kind, stem, options_json, answer, explanation, "
        "source_hint, created_at) VALUES (?, ?, ?, ?, ?, ?, 'Because the definition says so.', 'p', '2026-01-01')",
        (cid, kp, kind, stem, json.dumps(options), answer),
    )
    return int(cur.lastrowid or 0)


def test_the_default_language_is_not_the_one_shown(ctx: services.Context) -> None:
    services.update_settings(ctx, {"ui.default_language": "en"})
    assert (i18n.default_language(), i18n.language()) == ("en", "en")
    assert ctx.load_config().ui.chinese_since == ""
    services.update_settings(ctx, {"ui.default_language": "zh"})
    assert (i18n.default_language(), i18n.language()) == ("zh", "zh")  # the interface follows
    services.update_settings(ctx, {"ui.language": "en"})
    assert (i18n.default_language(), i18n.language()) == ("zh", "en")
    assert services.get_settings(ctx)["ui"] == {"language": "en", "default_language": "zh"}
    services.update_settings(ctx, {"ui.default_language": "en", "ui.language": "zh"})
    assert (i18n.default_language(), i18n.language()) == ("en", "zh")
    with pytest.raises(ValueError):
        services.update_settings(ctx, {"ui.default_language": "fr"})
    with pytest.raises(ValueError):
        services.update_settings(ctx, {"ui.chinese_since": "2026-01-01T00:00:00Z"})


def test_the_first_choice_of_chinese_is_remembered(ctx: services.Context) -> None:
    services.update_settings(ctx, {"ui.default_language": "zh"})
    cfg = ctx.load_config()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", cfg.ui.chinese_since)
    cfg.ui.chinese_since = "2026-01-01T00:00:00Z"
    ctx.save_config(cfg)
    for lang in ("en", "zh"):
        services.update_settings(ctx, {"ui.default_language": lang})
    assert ctx.load_config().ui.chinese_since == "2026-01-01T00:00:00Z"


@pytest.mark.parametrize(("lang", "name"), [("en", "English"), ("zh", "简体中文")])
def test_the_coach_writes_the_default_language(
    ctx: services.Context, monkeypatch: pytest.MonkeyPatch, lang: str, name: str
) -> None:
    """Whatever the course already has, and whatever is shown right now."""
    conn = ctx.connect()
    cid = _course(conn)
    _point(conn, cid, "梯度下降", "沿着负梯度方向一步一步更新参数。")
    _point(conn, cid, "Learning rate", "The step size used by gradient descent.")
    i18n.set_default_language(lang)
    i18n.set_language(translate.other(lang))
    seen: list[str] = []
    monkeypatch.setattr(compiler, "write_lab_briefs", lambda c, i, chat, language, **_: seen.append(language))
    monkeypatch.setattr(compiler, "ensure_subject", lambda *a, **k: None)
    monkeypatch.setattr(compiler, "needs_organizing", lambda *a: False)
    monkeypatch.setattr(services.Context, "backend", lambda self, cfg, role=None, gate=True: FakeTranslator())
    services.prepare_course(ctx, conn, cid)
    conn.close()
    assert seen == [name]


@pytest.mark.parametrize(("lang", "name"), [("en", "English"), ("zh", "简体中文")])
def test_mistakes_are_explained_in_the_default_language(
    ctx: services.Context, monkeypatch: pytest.MonkeyPatch, lang: str, name: str
) -> None:
    conn = ctx.connect()
    qid = _saved_mistake(conn)
    conn.execute("UPDATE mistake_detail SET status = 'pending'")
    i18n.set_default_language(lang)
    i18n.set_language(translate.other(lang))
    seen: list[str] = []
    monkeypatch.setattr(mistakes, "generate", lambda c, q, chat, language, scratch: seen.append(language))
    monkeypatch.setattr(services.Context, "backend", lambda self, cfg, role=None, gate=True: FakeTranslator())
    monkeypatch.setattr(ctx, "run_inline", True)
    services.start_mistake(ctx, qid)
    conn.close()
    assert seen == [name]


# -------------------------------------------------------------- what is accepted


SRC = {"stem": "The step is $\\eta$, called ____.", "options": ["a", "b"], "answer": "", "explanation": "By $x$."}


@pytest.mark.parametrize(
    "change",
    [
        {"stem": "步长叫做 ____。"},  # the formula is gone
        {"stem": "步长 $\\eta$ 叫做什么？"},  # the blank is gone
        {"options": ["甲"]},  # an option is gone
        {"options": ["甲", ""]},
        {"explanation": ""},
        {"answer": "学习率"},  # an answer the original does not give here
    ],
)
def test_unfaithful_translations_are_not_used(change: dict[str, Any]) -> None:
    good = {"stem": "步长是 $\\eta$，叫做 ____。", "options": ["甲", "乙"], "answer": "", "explanation": "由 $x$。"}
    assert translate.accept(SRC, good, "zh") == good
    assert translate.accept(SRC, good | change, "zh") is None


def test_a_text_returned_untranslated_is_not_a_translation() -> None:
    body = "Gradient descent moves the parameters step by step along the negative gradient of the loss function."
    src = {"title": "Gradient descent", "chapter": "", "body": body}
    assert translate.accept(src, dict(src), "zh") is None


# -------------------------------------------------------------- the job


class FakeTranslator:
    """Translates by prefixing; records what it was asked."""

    def __init__(self, fail: bool = False) -> None:
        self.prompts: list[str] = []
        self.fail = fail

    def complete(self, prompt: str, schema: Any = None, **_: Any) -> ChatResult:
        self.prompts.append(prompt)
        if self.fail:
            raise BackendError("quota exceeded")
        if schema is None:
            return ChatResult("# 翻译好的文档，内容都在这里", None, Usage())
        fields = schema["properties"]["items"]["items"]["properties"]
        items = []
        for m in re.finditer(r"(k\d+)[^\n]*\n+(?:[^\n{]*\n)*?(\{.*\})", prompt):
            src = json.loads(m.group(2))
            assert set(src) == set(fields) - {"key"}
            out: dict[str, Any] = {"key": m.group(1)}
            for k, v in src.items():
                out[k] = (
                    [f"译文{x}" for x in v] if isinstance(v, list) else (f"这是中文译文，意思一样：{v}" if v else "")
                )
            items.append(out)
        return ChatResult("", {"items": items}, Usage())


def test_points_then_questions_and_nothing_twice(conn: sqlite3.Connection) -> None:
    cid = _course(conn)
    kp = _point(conn, cid, "Learning rate", "The step size $\\eta$ used by gradient descent.")
    _question(conn, cid, kp, "fill", "The step size is called ____.", [], "learning rate")
    fake = FakeTranslator()
    seen = []
    while (batch := translate.next_batch(conn)) is not None:
        seen.append(batch.entity)
        assert translate.run(conn, batch, lambda: fake) == 1, fake.prompts[-1]
    assert seen == ["knowledge_point", "question"]
    # The text changed: the old translation is not shown and a new one is made.
    conn.execute("UPDATE knowledge_point SET body = 'A new text about the step size.' WHERE id = ?", (kp,))
    rows = conn.execute("SELECT * FROM knowledge_point").fetchall()
    assert translate.point_translations(conn, rows) == {}
    again = translate.next_batch(conn)
    assert again is not None and again.entity == "knowledge_point"


def test_an_unusable_translation_is_remembered(conn: sqlite3.Connection) -> None:
    cid = _course(conn)
    _point(conn, cid, "Learning rate", "The step size $\\eta$ used by gradient descent.")

    class Bad(FakeTranslator):
        def complete(self, prompt: str, schema: Any = None, **_: Any) -> ChatResult:
            return ChatResult(
                "", {"items": [{"key": "k1", "title": "学习率", "chapter": "基础", "body": "步长。"}]}, Usage()
            )

    batch = translate.next_batch(conn)
    assert batch is not None and translate.run(conn, batch, lambda: Bad()) == 0
    assert translate.next_batch(conn) is None
    assert translate.point_translations(conn, conn.execute("SELECT * FROM knowledge_point").fetchall()) == {}


def test_older_chinese_content_only_on_request(conn: sqlite3.Connection) -> None:
    cid = _course(conn)
    _point(conn, cid, "梯度下降", "沿着负梯度方向一步一步更新参数。")
    assert translate.next_batch(conn) is None
    batch = translate.next_batch(conn, older=True)
    assert batch is not None and batch.target == "en"


def test_chinese_content_is_translated_from_the_day_chinese_is_the_default(conn: sqlite3.Connection) -> None:
    cid = _course(conn)
    old = _point(conn, cid, "梯度下降", "沿着负梯度方向一步一步更新参数。")
    new = _point(conn, cid, "学习率", "每一步更新参数时步子的大小。")
    conn.execute("UPDATE knowledge_point SET updated_at = '2026-11-24T10:00:00Z' WHERE id = ?", (new,))
    since = "2026-11-24T00:00:00Z"
    for default in ("zh", "en"):  # switching the default back later does not lose it
        i18n.set_default_language(default)
        batch = translate.next_batch(conn, chinese_since=since)
        assert batch is not None and batch.target == "en"
        assert [i for i, _ in batch.items] == [new]
    batch = translate.next_batch(conn, older=True, chinese_since=since)
    assert batch is not None and {i for i, _ in batch.items} == {old, new}


def test_what_is_not_in_the_default_language_goes_first(conn: sqlite3.Connection) -> None:
    cid = _course(conn)
    _point(conn, cid, "梯度下降", "沿着负梯度方向一步一步更新参数。")
    _point(conn, cid, "Learning rate", "The step size used by gradient descent.")
    for default in ("zh", "en"):
        i18n.set_default_language(default)
        batch = translate.next_batch(conn, older=True)
        assert batch is not None and batch.target == default and len(batch.items) == 1


def _saved_mistake(conn: sqlite3.Connection) -> int:
    cid = _course(conn)
    kp = _point(conn, cid, "Learning rate", "The step size used by gradient descent.")
    qid = _question(conn, cid, kp, "fill", "The step size is called ____.", [], "learning rate")
    base = {"explanation": "By the definition of the step.", "language": "", "solution": "", "verified": True}
    variants = [
        base | {"kind": "choice", "stem": "Which is the step?", "options": ["rate", "batch"], "answer": "rate"},
        base | {"kind": "true_false", "stem": "The step is fixed.", "options": [], "answer": "false"},
    ]
    conn.execute(
        "INSERT INTO mistake_detail (question_id, manual, status, summary, lesson, variants_json, updated_at) "
        "VALUES (?, 1, 'done', 'The name of the step.', 'Look at $x$ first.', ?, '2026-01-01T00:00:00Z')",
        (qid, json.dumps(variants)),
    )
    return qid


def test_saved_mistakes_are_translated_with_their_variants(conn: sqlite3.Connection) -> None:
    qid = _saved_mistake(conn)
    kinds = []
    while (batch := translate.next_batch(conn)) is not None:
        kinds.append(batch.entity)
        assert translate.run(conn, batch, lambda: FakeTranslator()) == 1
    assert kinds == ["knowledge_point", "question", "mistake_detail"]
    detail = mistakes.detail(conn, qid)
    assert detail is not None and detail["summary"] == "The name of the step."  # the original stays
    tr = detail["tr"]
    assert tr["lang"] == "zh" and tr["summary"].startswith("这是") and "$x$" in tr["lesson"]
    choice, tf = tr["variants"]
    assert choice["options"] == ["译文rate", "译文batch"] and choice["answer"] == "译文rate"
    assert tf["answer"] == "false" and tf["verified"] is True
    # A new explanation makes the old translation unusable until it is done again.
    conn.execute("UPDATE mistake_detail SET lesson = 'Another lesson.' WHERE question_id = ?", (qid,))
    detail = mistakes.detail(conn, qid)
    assert detail is not None and detail["tr"] is None
    conn.execute("UPDATE mistake_detail SET status = 'pending' WHERE question_id = ?", (qid,))
    detail = mistakes.detail(conn, qid)
    assert detail is not None and detail["tr"] is None


def test_hidden_courses_are_not_translated(conn: sqlite3.Connection) -> None:
    cid = _course(conn)
    _point(conn, cid, "Learning rate", "The step size used by gradient descent.")
    conn.execute("UPDATE course SET hidden = 1")
    assert translate.next_batch(conn) is None


def test_weekly_packs_and_study_documents(conn: sqlite3.Connection, tmp_path: Path) -> None:
    cid = _course(conn)
    path = tmp_path / "week.md"
    path.write_text("# Week 1\n\nThis week is about trees and how to walk them.", encoding="utf-8")
    conn.execute(
        "INSERT INTO weekly_pack (course_id, week_start, status, path, created_at) VALUES (?, '2026-11-16', 'done', ?, 'x')",
        (cid, str(path)),
    )
    batch = translate.next_batch(conn)
    assert batch is not None and batch.entity == "weekly_pack"
    assert translate.run(conn, batch, lambda: FakeTranslator()) == 1
    tr = translate.document_tr(conn, "weekly_pack", 1, path.read_text("utf-8"))
    assert tr is not None and tr["lang"] == "zh"
    learn = tmp_path / "a" / "learn"
    learn.mkdir(parents=True)
    (learn / "notes.md").write_text("What this assignment teaches: walking a tree.", encoding="utf-8")
    conn.execute(
        "INSERT INTO assignment (course_id, source, external_id, title, content_hash, dir, state, discovered_at, "
        "updated_at) "
        "VALUES (?, 'local', 'a1', 'A', 'h', ?, 'IDLE', 'x', 'x')",
        (cid, str(learn.parent)),
    )
    batch = translate.next_batch(conn)
    assert batch is not None and batch.entity == "study_doc:notes.md"
    assert translate.run(conn, batch, lambda: FakeTranslator()) == 1
    assert translate.next_batch(conn) is None


# -------------------------------------------------------------- what is graded


def test_answers_stay_the_originals(conn: sqlite3.Connection) -> None:
    cid = _course(conn)
    kp = _point(conn, cid, "Learning rate", "The step size used by gradient descent.")
    choice = _question(
        conn, cid, kp, "choice", "Which one is the step size?", ["learning rate", "batch"], "learning rate"
    )
    fill = _question(conn, cid, kp, "fill", "The step size is called ____.", [], "learning rate")
    rows = {int(r["id"]): r for r in conn.execute("SELECT * FROM question")}
    for qid, tr in (
        (choice, {"stem": "哪一个是步长？", "options": ["学习率", "批大小"], "answer": "", "explanation": "由定义。"}),
        (fill, {"stem": "步长叫做 ____。", "options": [], "answer": "学习率", "explanation": "由定义。"}),
    ):
        translate.save(conn, "question", qid, "zh", translate._question(rows[qid]), tr)
    pid = practice.create(conn, "daily", cid, [choice, fill], "x")
    hidden = practice.view(conn, pid)["questions"]
    assert hidden[0]["tr"] == {"lang": "zh", "stem": "哪一个是步长？", "options": ["学习率", "批大小"]}
    assert hidden[0]["options"] == ["learning rate", "batch"]
    q = practice.record(conn, pid, choice, "learning rate")
    assert q["attempt"]["correct"] and q["answer"] == "learning rate" and q["tr"]["answer"] == "学习率"
    # A fill-in answer may be typed in the language the student reads.
    assert practice.record(conn, pid, fill, "学习率")["attempt"]["correct"]


# -------------------------------------------------------------- settings and the executor


def test_switching_tells_every_window(ctx: services.Context) -> None:
    services.update_settings(ctx, {"ui.language": "en"})
    assert i18n.language() == "en"
    conn = ctx.connect()
    assert conn.execute("SELECT COUNT(*) FROM event WHERE type = 'language_changed'").fetchone()[0] == 1
    conn.close()
    with pytest.raises(ValueError):
        services.update_settings(ctx, {"ui.language": "fr"})


def test_the_executor_paces_failures(ctx: services.Context, monkeypatch: pytest.MonkeyPatch) -> None:
    conn = ctx.connect()
    cid = _course(conn)
    _point(conn, cid, "Learning rate", "The step size used by gradient descent.")
    fake = FakeTranslator(fail=True)
    monkeypatch.setattr(services.Context, "backend", lambda self, cfg, role=None, gate=True: fake)
    ex = executor_mod.Executor(ctx)
    assert ex._translate_content(conn) is None
    asked = len(fake.prompts)
    assert asked and ex._translate_content(conn) is None and len(fake.prompts) == asked  # waiting
    ex._content_next = 0.0
    fake.fail = False
    assert ex._translate_content(conn) is not None
    conn.close()


def test_earlier_chinese_content_is_only_asked_about_when_there_is_some(conn: sqlite3.Connection) -> None:
    assert not translate.has_older(conn, "")
    conn.execute(
        "INSERT INTO course (source, external_id, name, code, term, dir) VALUES ('canvas', '1', 'n', 'c', 't', 'd')"
    )
    for title, at in (("Sorting", "2026-01-01"), ("排序算法的稳定性与复杂度", "2026-06-01")):
        conn.execute(
            "INSERT INTO knowledge_point (course_id, title, body, created_at, updated_at) VALUES (1, ?, 'b', ?, ?)",
            (title, at, at),
        )
    assert translate.has_older(conn, "") and translate.has_older(conn, "2026-07-01")
    assert not translate.has_older(conn, "2026-03-01")
