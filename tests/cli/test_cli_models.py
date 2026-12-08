"""``tct models list | pull | verify`` over a ``file://`` mirror."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli.commands import models as models_command
from telcontar.cli.main import app
from telcontar.core.home import TctHome
from telcontar.core.inference import store
from telcontar.core.inference.manifest import ModelEntry
from telcontar.core.userconfig import update_user_config
from tests.support.tier0 import make_mirror, tiny_entry

runner = CliRunner()


def tct(*args: str, code: int = 0) -> Result:
    result = runner.invoke(app, ["models", *args])
    assert result.exit_code == code, result.output
    return result


@pytest.fixture
def entry(monkeypatch: pytest.MonkeyPatch) -> ModelEntry:
    one = tiny_entry()
    monkeypatch.setattr(models_command, "load_manifest", lambda: {one.key: one})
    return one


def test_list_shows_the_manifest_with_licence_and_install_state(entry: ModelEntry) -> None:
    data = json.loads(tct("list", "--json").stdout)
    (row,) = data["models"]
    assert row["key"] == "tiny" and row["installed"] is False and row["licence"] == "apache-2.0"
    assert row["chinese_origin"] is False and row["producer"] == "tct-tier0/tiny@2"
    assert "not installed" in tct("list").stdout


def test_pull_dry_run_downloads_nothing(entry: ModelEntry, tct_home: Path) -> None:
    data = json.loads(tct("pull", "--dry-run", "--json").stdout)
    assert data["dry_run"] is True and data["models"][0]["download_mb"] >= 0
    assert not store.installed(TctHome(tct_home), entry)


def test_pull_from_the_configured_mirror_then_verify(
    entry: ModelEntry, tct_home: Path, tmp_path: Path
) -> None:
    home = TctHome(tct_home)
    update_user_config(home, {"models": {"mirror": make_mirror(tmp_path / "mirror", entry)}})
    pulled = json.loads(tct("pull", "--json").stdout)
    assert pulled["models"][0]["installed"] is True and store.installed(home, entry)
    assert json.loads(tct("verify", "--json").stdout) == {"ok": True, "models": {"tiny": []}}
    store.file_path(home, entry, "tokenizer.json").write_bytes(b"{x")
    bad = json.loads(tct("verify", "--json", code=1).stdout)
    assert bad["ok"] is False and bad["models"]["tiny"][0]["problem"] == "hash_mismatch"


def test_pull_reports_a_failure_with_its_reason(entry: ModelEntry, tmp_path: Path) -> None:
    update_user_config(TctHome.from_env(), {"models": {"mirror": (tmp_path / "none").as_uri()}})
    error = json.loads(tct("pull", "--json", code=1).stdout)["error"]
    assert error["code"] == "model_unavailable" and error["data"]["reason"] == "download_failed"


def test_an_unknown_model_key_is_an_invalid_argument(entry: ModelEntry) -> None:
    error = json.loads(tct("verify", "nope", "--json", code=2).stdout)["error"]
    assert error["code"] == "invalid_argument"
