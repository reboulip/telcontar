"""``tct sample``."""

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
    build_tree(root, 20)
    tct("init", str(root))
    tct("scan", "--kb", str(root))
    return root


def test_sample_opens_a_session_and_shows_a_round(base: Path) -> None:
    out = as_json("sample", "--kb", str(base))
    assert out["round"] == 1 and len(out["picks"]) == 2 and out["population"] == 20
    text = tct("sample", "--kb", str(base)).stdout
    assert "resumed" in text and "Zones read: 0/2" in text and "keep going" in text
    assert (
        as_json("sample", "--kb", str(base), "--session", out["session_id"])["picks"]
        == out["picks"]
    )


def test_sample_before_a_scan_says_what_to_do(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    tct("init", str(root))
    result = runner.invoke(app, ["sample", "--kb", str(root)])
    assert result.exit_code != 0 and "kb_scan" in result.output
