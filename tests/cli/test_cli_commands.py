"""The seven base commands of ``tct``, through the real Typer app and an in-process client.

The tests are plain functions: the CLI runs its own event loop (``asyncio.run``).
"""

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
    return root


def test_init_creates_then_reports_the_existing_base(base: Path) -> None:
    created = as_json("init", str(base))
    assert created["created"] is True and created["profile"] == "generic"
    assert as_json("init", str(base))["created"] is False


def test_a_scan_log_show_stats_diff_rebuild_session(base: Path) -> None:
    as_json("init", str(base))
    scan = as_json("scan", "--kb", str(base))
    assert scan["counts"]["new"] == 8

    kinds = [event["kind"] for event in as_json("log", "--kb", str(base))["events"]]
    assert "scan" in kinds and "init" in kinds
    assert as_json("log", "--kb", str(base), "--kind", "scan")["events"][0]["kind"] == "scan"

    shown = as_json("show", str(base / "docs/file-0.txt"), "--kb", str(base))
    assert shown["path"] == "docs/file-0.txt" and shown["state"] == "new"
    by_id = as_json("show", shown["doc_id"], "--kb", str(base))
    assert by_id == shown

    assert as_json("stats", "--kb", str(base))["documents"] == 8
    diff = as_json("diff", "2000-01-01", "--kb", str(base))
    assert len(diff["new"]) == 8

    mutate_tree(base)
    as_json("scan", "--kb", str(base))
    rebuilt = as_json("rebuild", "--index", "--kb", str(base))
    assert rebuilt["scope"] == "index" and rebuilt["documents"] == 10
    graph = as_json("rebuild", "--graph", "--kb", str(base))
    assert graph["scope"] == "graph" and graph["nodes"] >= 10 and graph["documents"] is None
    both = as_json("rebuild", "--all", "--kb", str(base))
    assert both["scope"] == "all" and both["documents"] == 10 and both["nodes"] >= 10


def test_the_current_folder_is_used_when_no_kb_is_given(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    as_json("init", str(base))
    monkeypatch.chdir(base / "docs")  # a folder inside the base finds the base
    assert as_json("scan")["counts"]["new"] == 8
    shown = as_json("show", "file-0.txt")  # relative to the current folder
    assert shown["path"] == "docs/file-0.txt"


def test_human_output_is_readable(base: Path) -> None:
    tct("init", str(base))
    assert "scan done: 8 new" in tct("scan", "--kb", str(base)).stdout
    assert "docs/file-0.txt" in tct("show", str(base / "docs/file-0.txt"), "--kb", str(base)).stdout
    assert "8 documents" in tct("stats", "--kb", str(base)).stdout


def test_errors_use_exit_codes_and_a_json_error_object(base: Path, tmp_path: Path) -> None:
    as_json("init", str(base))
    as_json("scan", "--kb", str(base))
    bad = as_json("show", "nothing.txt", "--kb", str(base), code=2)
    assert bad["error"]["code"] == "invalid_argument" and bad["error"]["hint"]
    outside = tmp_path / "plain"
    outside.mkdir()
    missing = as_json("scan", "--kb", str(outside), code=1)
    assert missing["error"]["code"] == "kb_not_found"
    human = tct("show", "nothing.txt", "--kb", str(base), code=2)
    assert "invalid_argument" in human.output  # on stderr, merged by the runner


def test_rebuild_must_name_what_it_rebuilds(base: Path) -> None:
    as_json("init", str(base))
    assert tct("rebuild", "--kb", str(base), code=2).exit_code == 2


def test_every_command_module_is_registered() -> None:
    names = {c.callback.__name__ for c in app.registered_commands if c.callback}
    assert {
        "init",
        "scan",
        "log",
        "show",
        "diff",
        "rebuild",
        "stats",
        "version",
        "status",
        "duplicates",
    } <= names
