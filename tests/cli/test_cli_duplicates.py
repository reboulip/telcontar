"""``tct duplicates``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli.main import app
from tests.support.scan import build_tree, mutate_tree

runner = CliRunner()


def tct(*args: str, code: int = 0) -> Result:
    result = runner.invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result


def as_json(*args: str) -> Any:
    return json.loads(tct(*args, "--json").stdout)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    build_tree(root, 8)
    tct("init", str(root))
    tct("scan", "--kb", str(root))
    return root


def test_no_duplicates_in_a_fresh_tree_says_so(base: Path) -> None:
    assert as_json("duplicates", "--kb", str(base)) == {"groups": [], "files": 0, "extra": 0}
    assert tct("duplicates", "--kb", str(base)).stdout.strip() == "no duplicates"


def test_identical_files_are_one_group(base: Path) -> None:
    mutate_tree(base)
    tct("scan", "--kb", str(base))
    result = as_json("duplicates", "--kb", str(base))
    assert result["files"] == 2 and len(result["groups"]) == 1
    group = result["groups"][0]
    assert group["content_id"].startswith("sha256:") and len(group["paths"]) == 2
    assert group["paths"] == sorted(group["paths"])
    assert "docs/copy-of-1.txt" in group["paths"]
    human = tct("duplicates", "--kb", str(base)).stdout
    assert human.splitlines()[0] == "1 group of identical files, 2 files (1 extra copy)"
    assert "  docs/copy-of-1.txt" in human and "2 copies" in human
