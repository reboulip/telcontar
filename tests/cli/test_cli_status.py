"""``tct status``."""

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


def as_json(*args: str, code: int = 0) -> Any:
    return json.loads(tct(*args, "--json", code=code).stdout)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    build_tree(root, 8)
    tct("init", str(root))
    tct("scan", "--kb", str(root))
    mutate_tree(root)
    tct("scan", "--kb", str(root))
    return root


def test_the_human_output_follows_the_template(base: Path) -> None:
    lines = tct("status", "--kb", str(base)).stdout.splitlines()
    assert lines[0] == "Base « base » · profile generic · 10 documents tracked"
    assert lines[1] == "Files      : 2 new · 1 modified · 2 moved · 1 missing · 2 duplicates"
    assert lines[2].startswith("Knowledge  : L0 0 · L1 9 · L2 0 · L3 0 · L4 0 · 0 stale · 0 failed")
    assert (
        lines[3] == "Reliability: 5 % (title 13 % · type 0 % · summary 0 %)"
    )  # title: filename source
    assert lines[4] == "Suggestion : analyse the 2 new documents"
    assert lines[5] == "Suggestion : review the 2 duplicates → tct status --state duplicate"


def test_json_is_the_core_result(base: Path) -> None:
    result = as_json("status", "--kb", str(base))
    assert result["v"] == 1 and result["documents"]["tracked"] == 10
    assert str(base) not in json.dumps(result)


def test_filters(base: Path) -> None:
    folder = as_json("status", "--kb", str(base), "--path", "docs")
    assert folder["filters"]["path"] == "docs"
    absolute = as_json("status", "--kb", str(base), "--path", str(base / "notes"))
    assert absolute["filters"]["path"] == "notes"
    both = as_json("status", "--kb", str(base), "--state", "new", "--state", "modified")
    assert both["documents"]["tracked"] == 3 and both["filters"]["state"] == ["new", "modified"]
    assert as_json("status", "--kb", str(base), "--type", "report")["documents"]["tracked"] == 0


def test_a_bad_filter_is_a_usage_error(base: Path) -> None:
    error = as_json("status", "--kb", str(base), "--state", "nope", code=2)["error"]
    assert error["code"] == "invalid_argument"
    tct("status", "--kb", str(base), "--path", "/elsewhere", code=2)


def test_status_without_a_base_fails_cleanly(tmp_path: Path) -> None:
    tct("status", "--kb", str(tmp_path), code=1)
