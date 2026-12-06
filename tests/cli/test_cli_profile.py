"""``tct profile convert``."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli.main import app
from telcontar.core.profiles import parse_document

runner = CliRunner()
TOML = Path(__file__).parents[1] / "fixtures/profiles-1x/research_papers.toml"


def tct(*args: str, code: int = 0) -> Result:
    result = runner.invoke(app, ["profile", "convert", *args])
    assert result.exit_code == code, result.output
    return result


def test_convert_prints_the_markdown_profile() -> None:
    text = tct(str(TOML)).stdout
    assert parse_document(text)[0].id == "research_papers"


def test_convert_json_and_output_file(tmp_path: Path) -> None:
    out = tmp_path / "research.md"
    result = json.loads(tct(str(TOML), "-o", str(out), "--json").stdout)
    assert result["id"] == "research_papers" and result["version"] == 1
    assert out.read_text(encoding="utf-8") == result["markdown"]
    assert "wrote" in tct(str(TOML), "-o", str(tmp_path / "two.md")).stdout


def test_convert_never_overwrites(tmp_path: Path) -> None:
    out = tmp_path / "keep.md"
    out.write_text("mine", encoding="utf-8")
    error = json.loads(tct(str(TOML), "-o", str(out), "--json", code=1).stdout)["error"]
    assert error["code"] == "path_exists" and out.read_text(encoding="utf-8") == "mine"


def test_convert_reports_an_unusable_file_and_a_missing_one(tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text('name = "x"\n', encoding="utf-8")
    error = json.loads(tct(str(bad), "--json", code=2).stdout)["error"]
    assert error["code"] == "invalid_argument"
    tct(str(tmp_path / "absent.toml"), code=2)  # a usage error from the argument check


def test_the_profile_group_is_listed() -> None:
    assert "profile" in runner.invoke(app, ["--help"]).stdout
