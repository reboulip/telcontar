"""``tct migrate``: the one-time copy of the 1.x model settings and key (G0 point 2).

Contract tests, not journeys: they use an in-memory keyring and a fake 1.x config folder, and never
touch the real home or the real keyring.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from telcontar.cli.commands import migrate as cli_migrate
from telcontar.cli.main import app
from telcontar.core.home import TctHome
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import load_user_config
from tests.support.keyring import FailingKeyring, InMemoryKeyring

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/organizer-1x/sirh-S"
LEGACY_KEY = ("telcontar", "llm_api_key")
ENV = "LLM_BASE_URL=https://acme.openai.azure.com/\nLLM_MODEL=gpt-5\nLLM_API_VERSION=2025-01-01\n"


@pytest.fixture
def home(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
def legacy_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "legacy-home" / ".telcontar"
    folder.mkdir(parents=True)
    (folder / "config.env").write_text(ENV, encoding="utf-8")
    return folder


@pytest.fixture
def keyring_backend() -> InMemoryKeyring:
    return InMemoryKeyring({LEGACY_KEY: "sk-legacy"})


@pytest.fixture(autouse=True)
def isolate(
    monkeypatch: pytest.MonkeyPatch, legacy_dir: Path, keyring_backend: InMemoryKeyring
) -> None:
    monkeypatch.setattr(cli_migrate, "legacy_1x_config_dir", lambda: legacy_dir)
    monkeypatch.setattr(cli_migrate, "make_keystore", lambda: KeyStore(keyring_backend))


def accept(_: str) -> bool:
    return True


def test_the_provider_id_comes_from_the_host() -> None:
    pid = cli_migrate.provider_id
    assert pid("https://acme.openai.azure.com/openai") == "azure"
    assert pid("https://api.mammouth.ai/v1") == "mammouth"
    assert pid("https://api.openai.com/v1") == "openai"
    assert pid("http://localhost:11434/v1") == "localhost"
    assert pid("https://llm.corp.example/v1") == "llm-corp-example"
    assert pid("not a url") == "openai-compatible"


def test_the_settings_file_is_parsed_leniently(tmp_path: Path) -> None:
    (tmp_path / "config.env").write_text(
        "# c\n\nllm_model = m\nBAD LINE\nA=b=c\n", encoding="utf-8"
    )
    assert cli_migrate.read_1x_settings(tmp_path) == {"LLM_MODEL": "m", "A": "b=c"}
    assert cli_migrate.read_1x_settings(tmp_path / "absent") == {}


def test_a_confirmed_copy_writes_the_entry_and_the_key_and_leaves_1x_alone(
    home: TctHome, legacy_dir: Path, keyring_backend: InMemoryKeyring
) -> None:
    before = (legacy_dir / "config.env").read_bytes()
    outcome = cli_migrate.copy_model_key(home, legacy_dir, accept)
    assert outcome == {"provider": "azure", "copied": True, "reason": ""}
    assert keyring_backend.entries[("telcontar.provider.azure", "api_key")] == "sk-legacy"
    assert keyring_backend.entries[LEGACY_KEY] == "sk-legacy"  # copied, not moved
    assert (legacy_dir / "config.env").read_bytes() == before
    providers = load_user_config(home).providers
    assert {k: v.model_dump(exclude_none=True) for k, v in providers.items()} == {
        "azure": {
            "base_url": "https://acme.openai.azure.com/",
            "model": "gpt-5",
            "api_version": "2025-01-01",
            "api": "chat_completions",
        }
    }
    assert keyring_backend.writes() == [("set", "telcontar.provider.azure", "api_key")]


def test_nothing_is_copied_without_a_yes(
    home: TctHome, legacy_dir: Path, keyring_backend: InMemoryKeyring
) -> None:
    outcome = cli_migrate.copy_model_key(home, legacy_dir, lambda _: False)
    assert outcome and outcome["copied"] is False and outcome["reason"] == "not confirmed"
    assert keyring_backend.writes() == [] and not home.config_file.exists()


def test_it_is_once_only(home: TctHome, legacy_dir: Path) -> None:
    assert cli_migrate.copy_model_key(home, legacy_dir, accept)["copied"] is True  # type: ignore[index]
    again = cli_migrate.copy_model_key(home, legacy_dir, accept)
    assert again and again["copied"] is False and "already exists" in again["reason"]


def test_an_existing_2x_entry_is_never_overwritten(
    home: TctHome, legacy_dir: Path, keyring_backend: InMemoryKeyring
) -> None:
    home.root.mkdir(parents=True)
    home.config_file.write_text("[providers.azure]\nmodel = 'mine'\n", encoding="utf-8")
    outcome = cli_migrate.copy_model_key(home, legacy_dir, accept)
    assert outcome and outcome["copied"] is False
    assert keyring_backend.writes() == [] and "mine" in home.config_file.read_text(encoding="utf-8")


def test_no_1x_endpoint_means_nothing_to_offer(home: TctHome, tmp_path: Path) -> None:
    assert cli_migrate.copy_model_key(home, tmp_path / "nowhere", accept) is None


def test_no_1x_key_is_reported(
    home: TctHome, legacy_dir: Path, keyring_backend: InMemoryKeyring
) -> None:
    del keyring_backend.entries[LEGACY_KEY]
    outcome = cli_migrate.copy_model_key(home, legacy_dir, accept)
    assert outcome and outcome["reason"] == "no 1.x key found" and not home.config_file.exists()


def test_an_unavailable_keyring_is_reported_and_writes_no_config(
    home: TctHome, legacy_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_migrate, "make_keystore", lambda: KeyStore(FailingKeyring()))
    outcome = cli_migrate.copy_model_key(home, legacy_dir, accept)
    assert outcome and outcome["copied"] is False and outcome["reason"]
    assert not home.config_file.exists()


# -- through the command -------------------------------------------------------------------------

runner = CliRunner()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    copy = tmp_path / "sirh"
    shutil.copytree(FIXTURE, copy)
    return copy


def test_the_command_copies_the_key_with_yes(
    folder: Path, keyring_backend: InMemoryKeyring
) -> None:
    result = runner.invoke(app, ["migrate", str(folder), "--yes", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["status"] == "migrated" and data["model_key"]["copied"] is True
    assert ("telcontar.provider.azure", "api_key") in keyring_backend.entries


def test_json_mode_without_yes_asks_for_nothing_and_copies_nothing(
    folder: Path, keyring_backend: InMemoryKeyring
) -> None:
    data = json.loads(runner.invoke(app, ["migrate", str(folder), "--json"]).stdout)
    assert data["model_key"] == {"copied": False, "reason": "pass --yes to copy it"}
    assert keyring_backend.writes() == []


def test_the_prompt_is_asked_in_human_mode(folder: Path, keyring_backend: InMemoryKeyring) -> None:
    result = runner.invoke(app, ["migrate", str(folder)], input="n\n")
    assert result.exit_code == 0, result.output
    assert "Copy the 1.x model settings" in result.stdout and "not confirmed" in result.stdout
    assert keyring_backend.writes() == []
