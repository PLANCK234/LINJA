"""States, database, secrets, workspace paths, i18n coverage."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from linja.core import db
from linja.core.states import ALLOWED, State, TransitionError, transition
from linja.settings import secrets
from linja.workspace import paths
from tests.conftest import make_assignment, make_course

# ---------------------------------------------------------------- state machine


@pytest.mark.parametrize(("frm", "to"), [(f, t) for f, ts in ALLOWED.items() for t in ts])
def test_every_allowed_edge(conn: sqlite3.Connection, tmp_path: Path, frm: State, to: State) -> None:
    aid = make_assignment(conn, make_course(conn, tmp_path), state=frm.value)
    assert transition(conn, aid, to, "test") is frm
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == to
    ev = conn.execute("SELECT * FROM event WHERE type = 'state_changed'").fetchone()
    assert f'"to": "{to}"' in ev["payload"]


ILLEGAL = [(f, t) for f in State for t in State if t not in ALLOWED[f]]


@pytest.mark.parametrize(("frm", "to"), ILLEGAL[:: max(1, len(ILLEGAL) // 40)])
def test_illegal_edges_are_rejected(conn: sqlite3.Connection, tmp_path: Path, frm: State, to: State) -> None:
    aid = make_assignment(conn, make_course(conn, tmp_path), state=frm.value)
    with pytest.raises(TransitionError):
        transition(conn, aid, to)
    assert conn.execute("SELECT state FROM assignment WHERE id = ?", (aid,)).fetchone()[0] == frm


def test_no_edge_skips_review_or_jumps_to_ready() -> None:
    assert State.READY not in ALLOWED[State.SOLVING]
    assert State.DISTILLING not in ALLOWED[State.SOLVING]
    for s in State:
        if s is not State.DISTILLING:
            assert State.READY not in ALLOWED[s] and State.READY_PARTIAL not in ALLOWED[s]


# --------------------------------------------------------------------- database


def test_migrate_is_idempotent_and_versioned(tmp_path: Path) -> None:
    c = db.connect(tmp_path / "a.db")
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    db.migrate(c)
    c.close()
    db.connect(tmp_path / "a.db").close()


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    raw = sqlite3.connect(tmp_path / "b.db")
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(RuntimeError, match="newer"):
        db.connect(tmp_path / "b.db")


def test_utcnow_format() -> None:
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", db.utcnow())


# ---------------------------------------------------------------------- secrets


def test_long_secret_round_trips_through_chunks(fake_keyring) -> None:
    cookie = "canvas_session=" + "x" * 3000 + "; _csrf_token=abc"
    secrets.set("canvas:h:cookie", cookie)
    assert secrets.get("canvas:h:cookie") == cookie
    assert all(len(v) <= 1280 for v in fake_keyring.store.values())
    assert fake_keyring.store[("LINJA", "canvas:h:cookie#n")] == "4"


def test_overwrite_and_delete_leave_no_chunks(fake_keyring) -> None:
    secrets.set("k", "a" * 2500)
    secrets.set("k", "short")
    assert secrets.get("k") == "short"
    assert len(fake_keyring.store) == 2
    secrets.delete("k")
    assert fake_keyring.store == {} and secrets.get("k") is None
    secrets.delete("k")  # idempotent


def test_torn_secret_is_an_error_not_a_partial_value(fake_keyring) -> None:
    secrets.set("k", "a" * 2500)
    del fake_keyring.store[("LINJA", "k#1")]
    with pytest.raises(secrets.SecretError, match="incomplete"):
        secrets.get("k")


def test_empty_secret_refused(fake_keyring) -> None:
    with pytest.raises(secrets.SecretError):
        secrets.set("k", "")


# -------------------------------------------------------------------- workspace


@pytest.mark.parametrize(
    ("raw", "expected"),
    [('a<b>:c"d.pdf', "a_b__c_d.pdf"), ("CON.txt", "_CON.txt"), ("trailing. ", "trailing"), ("", "file"),
     (".bashrc", ".bashrc")],
)  # fmt: skip
def test_safe_filename(raw: str, expected: str) -> None:
    assert paths.safe_filename(raw) == expected


def test_a_title_with_dots_is_not_cut_at_a_space() -> None:
    """2026-11-28: "14 3.4.4 MPI_Allreduce 与数据分发" became "14 3.4.4 MPI_Allreduce " (Windows drops the
    trailing space, and writing into the folder failed)."""
    name = paths.safe_filename("14 3.4.4 MPI_Allreduce 与数据分发", 90)
    assert name == "14 3.4.4 MPI_Allreduce 与数据分发"
    cut = paths.safe_filename("1.2 " + "word " * 40, 30)
    assert len(cut) <= 30 and not cut.endswith((" ", "."))
    assert paths.safe_filename("report.final.PDF") == "report.final.PDF"
    assert paths.safe_filename("x" * 200 + ".ipynb", 40).endswith(".ipynb")


def test_slug_keeps_cjk_and_is_safe() -> None:
    assert paths.slug("In-Class Test – Week 03") == "In-Class-Test-Week-03"
    assert paths.slug("实验 1：图像滤波") == "实验-1-图像滤波"
    assert paths.slug("CON") == "_CON"
    assert paths.slug("???") == "untitled"
    assert len(paths.slug("x" * 300)) <= 60


def test_versions_are_never_reused(tmp_path: Path) -> None:
    n1, v1 = paths.next_version_dir(tmp_path, "ai")
    v1.mkdir()
    (tmp_path / "ai" / "v7").mkdir()
    (tmp_path / "ai" / "notes").mkdir()
    n2, _ = paths.next_version_dir(tmp_path, "ai")
    assert (n1, n2) == (1, 8)


def test_archive_source_keeps_old_copy(tmp_path: Path) -> None:
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "a.md").write_text("old", "utf-8")
    dest = paths.archive_source(tmp_path)
    assert dest is not None and (dest / "a.md").read_text("utf-8") == "old"
    assert list((tmp_path / "source").iterdir()) == []
    assert paths.archive_source(tmp_path) is None  # empty source: nothing to archive


def test_rmtree_refuses_outside_root(tmp_path: Path) -> None:
    root = tmp_path / "scratch"
    (root / "solver").mkdir(parents=True)
    paths.safe_rmtree_within(root / "solver", root)
    assert not (root / "solver").exists()
    for bad in (root, tmp_path, root / ".." / "x"):
        with pytest.raises(ValueError):
            paths.safe_rmtree_within(bad, root)


# ------------------------------------------------------------------------- i18n


def test_every_literal_i18n_key_exists() -> None:
    from linja.i18n import _catalog

    catalog = _catalog("zh-CN")
    root = Path(__file__).resolve().parents[1] / "linja"
    used: set[str] = set()
    for f in root.rglob("*.py"):
        used |= set(re.findall(r"""\bt\(\s*["']([a-z_]+(?:\.[a-zA-Z_]+)+)["']""", f.read_text("utf-8")))
    assert used, "scanner found no keys"
    assert sorted(used - catalog.keys()) == []
    for s in State:
        assert f"state.{s}" in catalog
    for s in ("READY", "READY_PARTIAL", "BLOCKED", "FAILED"):
        assert f"cli.run_result.{s}" in catalog
    for level in ("blocking", "info"):
        assert f"todo.level.{level}" in catalog


def test_catalog_follows_copy_rules() -> None:
    """DESIGN.md §8: no exclamation marks, no emoji."""
    from linja.i18n import _catalog

    for key, text in _catalog("zh-CN").items():
        assert "!" not in text and "！" not in text, key
        assert not re.search(r"[\U0001F300-\U0001FAFF]", text), key


def test_concurrent_first_connections_migrate_once(tmp_path: Path) -> None:
    """The server opens the same fresh database from several threads at once."""
    import threading

    errors: list[BaseException] = []

    def open_db() -> None:
        try:
            db.connect(tmp_path / "shared.db").close()
        except BaseException as err:  # noqa: BLE001 - collected and asserted below
            errors.append(err)

    threads = [threading.Thread(target=open_db) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert errors == []
    c = db.connect(tmp_path / "shared.db")
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)


def test_v4_keeps_existing_reviews(tmp_path: Path) -> None:
    """Upgrading a v3 database must not lose reviews (REQUIREMENTS §9: upgrades keep data)."""
    raw = sqlite3.connect(tmp_path / "old.db")
    raw.isolation_level = None
    for version in range(3):
        for stmt in db.MIGRATIONS[version].split(";"):
            if stmt.strip():
                raw.execute(stmt)
    raw.execute("PRAGMA user_version = 3")
    raw.execute("INSERT INTO course (source, external_id, name, code, dir) VALUES ('canvas', '1', 'n', 'c', 'd')")
    raw.execute(
        "INSERT INTO assignment (course_id, source, external_id, title, content_hash, state, dir, discovered_at, "
        "updated_at) VALUES (1, 'canvas', '1', 't', 'h', 'READY', 'd', 'x', 'x')"
    )
    raw.execute("INSERT INTO run (assignment_id, status, started_at) VALUES (1, 'done', 'x')")
    raw.execute("INSERT INTO review (run_id, round, needs_revision, summary, created_at) VALUES (1, 1, 0, 'kept', 'x')")
    raw.close()
    c = db.connect(tmp_path / "old.db")
    assert c.execute("SELECT summary FROM review").fetchone()[0] == "kept"
    c.execute("INSERT INTO review (round, needs_revision, created_at) VALUES (1, 0, 'x')")  # run_id now optional


def test_connection_can_be_closed_from_another_thread(tmp_path: Path) -> None:
    """FastAPI may open a request's connection in one worker thread and close it in
    another; that must not raise (found live in the desktop shell)."""
    import threading

    c = db.connect(tmp_path / "x.db")
    errors: list[BaseException] = []

    def close() -> None:
        try:
            c.execute("SELECT 1")
            c.close()
        except BaseException as err:  # noqa: BLE001 - asserted below
            errors.append(err)

    th = threading.Thread(target=close)
    th.start()
    th.join()
    assert errors == []
