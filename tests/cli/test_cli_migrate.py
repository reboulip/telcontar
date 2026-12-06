"""``tct migrate`` and the ``migration_required`` answer of the other commands."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli.commands import migrate as cli_migrate
from telcontar.cli.main import app
from telcontar.core.safety.keystore import KeyStore
from tests.support.keyring import InMemoryKeyring
from tests.support.repository import tree_snapshot

runner = CliRunner()
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/organizer-1x/sirh-S"


@pytest.fixture(autouse=True)
def no_real_keyring_or_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cli_migrate, "legacy_1x_config_dir", lambda: tmp_path / "no-1x-home")
    monkeypatch.setattr(cli_migrate, "make_keystore", lambda: KeyStore(InMemoryKeyring()))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    copy = tmp_path / "sirh"
    shutil.copytree(FIXTURE, copy)
    return copy


def tct(*args: str, code: int = 0) -> Result:
    result = runner.invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result


def as_json(*args: str, code: int = 0) -> Any:
    return json.loads(tct(*args, "--json", code=code).stdout)


def test_a_dry_run_prints_the_counts_and_changes_nothing(folder: Path) -> None:
    before = tree_snapshot(folder)
    out = tct("migrate", str(folder), "--dry-run").stdout
    assert out.startswith("would migrate: 136 documents, 2 quarantined, 1 archived")
    assert "(profile is_it_project)" in out and "files in _quarantine/" in out
    assert tree_snapshot(folder) == before


def test_the_migration_scans_and_a_second_run_is_a_no_op(folder: Path) -> None:
    done = as_json("migrate", str(folder))
    assert done["status"] == "migrated" and done["scan"]["unchanged"] == 136
    assert done["scan"]["new"] == 24 and done["model_key"] is None  # no 1.x endpoint here
    again = as_json("migrate", str(folder))
    assert again["status"] == "nothing_to_do" and again["scan"] is None
    human = tct("migrate", str(folder)).stdout
    assert human.startswith("already migrated: 136 documents")


def test_the_human_output_tells_what_happened(folder: Path) -> None:
    out = tct("migrate", str(folder)).stdout
    assert out.startswith("migrated: 136 documents")
    assert (
        "the 1.x folder is now .organizer.migrated-" in out and "scan: 24 new, 136 unchanged" in out
    )


def test_the_other_commands_ask_for_the_migration(folder: Path) -> None:
    error = as_json("status", "--kb", str(folder), code=3)["error"]
    assert error["code"] == "migration_required" and error["data"] == {"path": str(folder)}
    assert "tct migrate" in error["hint"]
    assert "tct migrate" in tct("scan", "--kb", str(folder), code=3).output
    tct("init", str(folder), code=3)
    tct("migrate", str(folder))
    assert as_json("status", "--kb", str(folder))["documents"]["tracked"] == 160


def test_bad_arguments_are_usage_errors(folder: Path, tmp_path: Path) -> None:
    assert (
        as_json("migrate", str(folder), "--profile", "nope", code=2)["error"]["code"]
        == "invalid_argument"
    )
    assert not (folder / ".tct").exists()
    tct("migrate", str(tmp_path), code=2)  # no .organizer here
