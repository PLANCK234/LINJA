"""`local` source (L4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from linja.core import todos
from linja.sources import local


def test_add_copies_files_and_never_touches_originals(conn, tmp_path) -> None:
    original = tmp_path / "brief.pdf"
    original.write_bytes(b"%PDF-original")
    aid = local.add_assignment(conn, tmp_path / "ws", "Essay 2", "Write about graphs.", [original], "ask", "CS201")
    row = conn.execute("SELECT * FROM assignment WHERE id = ?", (aid,)).fetchone()
    assert row["source"] == "local" and row["state"] == "AWAITING_GO"
    adir = Path(row["dir"])
    assert adir.parent == tmp_path / "ws" / "local" / "CS201"
    assert (adir / "source" / "attachments" / "brief.pdf").read_bytes() == b"%PDF-original"
    assert original.read_bytes() == b"%PDF-original" and original.exists()
    assert "Write about graphs." in (adir / "source" / "assignment.md").read_text("utf-8")
    assert [r["kind"] for r in todos.open_todos(conn, aid)] == ["local_submit"]


def test_due_date_is_stored_as_utc(conn, tmp_path) -> None:
    aid = local.add_assignment(conn, tmp_path, "T", "x", [], "manual", due_at="2026-12-01T23:59:00+08:00")
    row = conn.execute("SELECT due_at, state FROM assignment WHERE id = ?", (aid,)).fetchone()
    assert row["due_at"] == "2026-12-01T15:59:00Z" and row["state"] == "IDLE"


@pytest.mark.parametrize(
    ("title", "text", "files", "msg"),
    [("", "x", [], "title"), ("T", "  ", [], "text"), ("T", "x", [Path("no-such-file.pdf")], "not a file")],
)
def test_invalid_input_is_explained(conn, tmp_path, title, text, files, msg) -> None:
    with pytest.raises(local.LocalSourceError, match=msg):
        local.add_assignment(conn, tmp_path, title, text, files, "ask")


def test_bad_due_date(conn, tmp_path) -> None:
    with pytest.raises(local.LocalSourceError, match="due date"):
        local.add_assignment(conn, tmp_path, "T", "x", [], "ask", due_at="next friday")


def test_two_adds_with_same_title_get_separate_folders(conn, tmp_path) -> None:
    a = local.add_assignment(conn, tmp_path, "Same", "x", [], "ask")
    b = local.add_assignment(conn, tmp_path, "Same", "y", [], "ask")
    dirs = {r["dir"] for r in conn.execute("SELECT dir FROM assignment WHERE id IN (?, ?)", (a, b))}
    assert len(dirs) == 2


def test_cli_add(home, capsys) -> None:
    from linja import cli

    assert cli.main(["add", "--title", "HW", "--text", "Solve x^2=4"]) == 0
    assert "linja run" in capsys.readouterr().out
    assert cli.main(["add", "--title", "HW"]) == 2
