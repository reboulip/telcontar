"""The ``tct`` version surface."""

import json
import subprocess
import sys
from importlib.metadata import entry_points

from typer.testing import CliRunner

from telcontar import __version__
from telcontar.cli.main import app

runner = CliRunner()


def test_version_flag() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"tct {__version__}"


def test_version_json() -> None:
    result = runner.invoke(app, ["version", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output) == {"name": "telcontar", "version": __version__}


def test_module_execution() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "telcontar", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"tct {__version__}"


def test_tct_console_script_is_installed() -> None:
    scripts = {ep.name: ep.value for ep in entry_points(group="console_scripts")}
    assert scripts["tct"] == "telcontar.cli.main:main"
