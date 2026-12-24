"""``tct analyze``: prepares the work and prints the worklist id; it never serves the worklist."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli.main import app
from tests.support.scan import build_tree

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
    build_tree(root, 4)
    tct("init", str(root))
    tct("scan", "--kb", str(root))
    return root


def test_analyze_prints_the_worklist_the_estimate_and_what_it_left_out(base: Path) -> None:
    result = as_json("analyze", "--kb", str(base), "--depth", "L3", "--model", "some-model")
    assert result["items"] == 4 and result["depth"] == "L3"
    assert result["worklist_id"].startswith("wl-") and result["estimate"]["model"] == "some-model"
    human = tct("analyze", "--kb", str(base)).stdout
    assert "worklist wl-" in human and "4 documents at L2" in human
    assert "estimate:" in human and "no price known" in human
    assert "tct-analyse-document" in human


def test_reproduce_by_selects_nothing_when_no_field_has_that_producer(base: Path) -> None:
    result = as_json("analyze", "--kb", str(base), "--reproduce-by", "nobody / *")
    assert result["items"] == 0


def test_a_run_above_the_cap_exits_with_the_budget_code(base: Path) -> None:
    config = base / ".tct/kb.toml"
    text = config.read_text(encoding="utf-8")
    assert "cap_tokens = 0" in text
    config.write_text(text.replace("cap_tokens = 0", "cap_tokens = 10"), encoding="utf-8")
    result = tct("analyze", "--kb", str(base), code=4)
    assert "budget_exceeded" in result.output
