"""``tct export``."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from telcontar.cli.main import app
from tests.support.scan import build_tree


def test_export_writes_the_registers_and_says_where(tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 3)
    runner = CliRunner()
    for args in (["init", str(base)], ["scan", "--kb", str(base)]):
        assert runner.invoke(app, args).exit_code == 0
    done = runner.invoke(app, ["export", "index", "--kb", str(base), "--json"])
    assert done.exit_code == 0, done.output
    [item] = json.loads(done.stdout)["files"]
    assert (item["outcome"], item["path"]) == ("created", ".tct/notes/registers/INDEX.md")
    planned = runner.invoke(app, ["export", "index", "--to", "out", "--kb", str(base)])
    assert planned.exit_code == 0 and "tct plan approve" in planned.stdout
