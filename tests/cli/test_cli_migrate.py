"""``tct migrate`` and the ``migration_required`` answer of the other commands."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli import app as cli
from telcontar.cli.commands import app as cli_app
from telcontar.cli.commands import migrate as cli_migrate
from telcontar.cli.commands import plan
from telcontar.cli.main import app
from telcontar.core.repository.base import migration_required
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


def test_a_person_at_a_terminal_is_offered_the_migration(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plan, "interactive", lambda: True)
    monkeypatch.setattr(cli_app, "interactive", lambda: True)
    before = tree_snapshot(folder)
    said_no = runner.invoke(app, ["status", "--kb", str(folder)], input="n\n")
    assert said_no.exit_code == 3 and "Migrate it now?" in said_no.output
    assert tree_snapshot(folder) == before
    as_json("status", "--kb", str(folder), code=3)  # a program is never asked
    # Enter is a yes, and the command then runs
    done = runner.invoke(app, ["status", "--kb", str(folder)], input="\n")
    assert done.exit_code == 0 and "160 documents tracked" in done.output


def test_the_app_offers_it_too_and_opens_whatever_the_answer(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plan, "interactive", lambda: True)
    monkeypatch.setattr(cli_app, "interactive", lambda: True)
    asked = []

    async def url(kb: str | None, screen: str = "dashboard", *, offer: bool = False) -> str:
        asked.append(offer)
        if offer:
            raise migration_required(folder)
        return "http://127.0.0.1:1/app"

    monkeypatch.setattr(cli_app, "_url", url)
    monkeypatch.setattr(cli_app, "window_possible", lambda: False)
    monkeypatch.setattr(cli_app, "open_browser", lambda _: True)
    monkeypatch.setattr(cli, "_in_process", False)
    monkeypatch.setattr("typer.confirm", lambda *_, **__: False)
    cli_app.open_app(kb=None, browser=False, as_json=False)
    assert asked == [True, False]
