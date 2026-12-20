"""Fixes from the ponytail review of Phase 38: each case failed before the fix."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core import machinepolicy, winregistry
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.install import explorer
from telcontar.install.uninstall import _data_refusal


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
