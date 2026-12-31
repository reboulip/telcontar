"""``tct <command>`` imports the module of that command only (BL3)."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from telcontar.cli.commands import module_of
from telcontar.cli.main import app


def run(*args: str) -> subprocess.CompletedProcess[str]:
    code = (
        "import sys; from telcontar.cli.main import main\n"
        "try: main()\n"
        "finally: print('SETUP', 'telcontar.cli.commands.setup' in sys.modules)"
    )
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        # typer forces colours on GitHub, and they cut `--kb` in two
        env={**os.environ, "_TYPER_FORCE_DISABLE_TERMINAL": "1"},
    )


def test_every_command_is_found_by_its_name() -> None:
    """A command in a module of another name would be missing from the short path."""
    where = {}
    for command in app.registered_commands:
        assert command.callback is not None
        where[command.name or command.callback.__name__.replace("_", "-")] = (
            command.callback.__module__
        )
    for group in app.registered_groups:
        assert group.typer_instance is not None and group.name
        first = group.typer_instance.registered_commands[0].callback
        assert first is not None
        where[group.name] = first.__module__
    assert {"status", "uninstall", "explorer", "mcp"} <= set(where)
    assert where == {name: f"telcontar.cli.commands.{module_of(name)}" for name in where}


@pytest.mark.parametrize("name", ["statu", "--help", "../setup", "os", ""])
def test_what_is_not_a_command_has_no_module(name: str) -> None:
    assert module_of(name) is None


def test_one_command_leaves_the_others_out() -> None:
    result = run("status", "--help")
    assert "SETUP False" in result.stdout and "--kb" in result.stdout, result.stderr


def test_help_and_a_typing_error_see_every_command() -> None:
    assert "contradictions" in run("--help").stdout
    typo = run("statu")
    assert "SETUP True" in typo.stdout and "status" in typo.stderr
