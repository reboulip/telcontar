"""Fixes from the ponytail review of Phase 38: each case failed before the fix."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from telcontar.core import machinepolicy, winregistry
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.install import explorer
from telcontar.core.userconfig import load_user_config, update_user_config
from telcontar.install.manage import manifest_path, write_atomic
from telcontar.install.uninstall import _data_refusal, uninstall_explorer, uninstall_setup


def test_the_menu_command_must_be_a_full_path(tct_home: Path) -> None:
    with pytest.raises(TctError) as error:
        explorer.install(TctHome(tct_home), command="tct")
    assert error.value.code == ErrorCode.invalid_argument


def test_a_data_folder_inside_a_base_is_refused(tmp_path: Path) -> None:
    (tmp_path / "base" / ".tct").mkdir(parents=True)
    inner = tmp_path / "base" / "telcontar-data"
    inner.mkdir()
    assert _data_refusal(inner)


def test_registry_subkeys_in_the_machine_policy_fail_closed() -> None:
    found = winregistry.make_registry()
    assert found is not None
    found.set("HKLM", machinepolicy.REGISTRY_KEY + "\\allow.provider_hosts", "1", "*.example.com")
    with pytest.raises(TctError) as error:
        machinepolicy.load()
    assert error.value.code == ErrorCode.config_invalid


def test_a_menu_cut_short_by_a_failed_removal_is_finished_by_the_next_run(tct_home: Path) -> None:
    home = TctHome(tct_home)
    command = r"C:\Program Files\telcontar\tct.exe"
    explorer.install(home, command=command)
    found = winregistry.make_registry()
    assert found is not None
    root = explorer.ROOTS[0]
    found.delete_tree("HKCU", rf"{root}\shell\04-agent")  # what a failed delete_tree left behind
    result = uninstall_explorer(home)
    assert result.changes == [f"remove HKCU\\{root}", f"remove HKCU\\{explorer.ROOTS[1]}"]
    assert found.subkeys("HKCU", root) == []


def test_uninstall_setup_leaves_a_runtime_provider_it_did_not_choose(tct_home: Path) -> None:
    home = TctHome(tct_home)
    update_user_config(home, {"runtime": {"provider": "mine"}})
    record = {"config": ["runtime.provider"], "keyring": [], "models": [], "bases": []}
    write_atomic(manifest_path(home), json.dumps({"setup": record}).encode())
    result = uninstall_setup(home)
    assert load_user_config(home).runtime.provider == "mine" and not result.changes
    assert "left alone" in result.notes[0]
