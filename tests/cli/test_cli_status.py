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


def _row(lines: list[str], label: str) -> list[str]:
    """The cells of the row that starts with ``label`` (cells split on 2+ spaces)."""
    line = next(line for line in lines if line.startswith(label))
    return line.split()[1:]


def test_the_human_output_is_three_tables_and_the_suggestions(base: Path) -> None:
    lines = tct("status", "--kb", str(base)).stdout.splitlines()
    assert lines[0] == "Base « base »  profile generic, 10 documents tracked"
    header = lines[1].split()
    assert header == ["new", "unchanged", "modified", "moved", "missing", "ignored", "duplicate"]
    assert _row(lines, "Files") == ["2", "4", "1", "2", "1", "0", "2"]
    assert "L0 L1 L2 L3 L4 stale failed exclud… quaran… trashed" in " ".join(lines[4].split())
    assert _row(lines, "Knowl") == ["0", "9", "0", "0", "0", "0", "0", "0", "0", "0"]
    assert _row(lines, "Reliability") == [
        "5",
        "%",
        "13",
        "%",
        "0",
        "%",
        "0",
        "%",
    ]  # title: filename
    assert lines[-2:] == [
        "Suggestion: analyse the 2 new documents",
        "Suggestion: review the 2 duplicates → tct duplicates",
    ]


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


def test_status_says_nothing_about_the_readme_unless_it_is_not_maintained(tmp_path: Path) -> None:
    from tests.support.scan import build_tree

    root = tmp_path / "base"
    build_tree(root, 4)
    runner.invoke(app, ["init", str(root)])
    runner.invoke(app, ["scan", "--kb", str(root)])
    shown = runner.invoke(app, ["status", "--kb", str(root)]).output
    assert "README" not in shown  # nothing to say: no sheet yet
    sheet = json.loads(runner.invoke(app, ["status", "--kb", str(root), "--json"]).stdout)
    assert sheet["readme"] == "none"
