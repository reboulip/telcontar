"""Shared pytest fixtures."""

from __future__ import annotations

import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from telcontar.core import machinepolicy, winregistry
from tests.support.registry import MemoryRegistry


@pytest.fixture
def tct_home(tmp_path) -> Path:
    """The 2.x user-state root of the current test (not created on disk)."""
    return tmp_path / "tct-home"


@pytest.fixture(autouse=True)
def _isolated_tct_home(tct_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point TCT_HOME at an ephemeral directory so no 2.x code touches real user state."""
    monkeypatch.setenv("TCT_HOME", str(tct_home))
    # The CLI tests run the core in the test process. Tests of the daemon delete this variable.
    monkeypatch.setenv("TCT_IN_PROCESS", "1")
    # No test reaches the real OS keyring (a daemon subprocess inherits this too): tests that need
    # keys pass an InMemoryKeyring (tests/support/keyring.py).
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")
    # No test reaches a real registry key: on Windows every key goes under a disposable HKCU key,
    # removed after the test; elsewhere the registry is an in-memory fake.
    root = f"Software\\telcontar-test-{uuid.uuid4().hex}"
    monkeypatch.setenv(winregistry.ROOT_VAR, root)
    # No test reads the real machine policy: its file is a missing path and its registry is the
    # fake (or, on Windows, the disposable key above). A daemon subprocess reads the real one.
    monkeypatch.setattr(machinepolicy, "policy_file", lambda: tct_home.parent / "no-policy.toml")
    monkeypatch.setattr(machinepolicy, "machine_registry", lambda: winregistry.make_registry())
    # No test finds the 1.x settings of the developer's own home.
    monkeypatch.setattr("telcontar.install.setup.legacy_1x_config_dir", lambda: tct_home / "no-1x")
    if sys.platform != "win32":
        fake = MemoryRegistry()
        monkeypatch.setattr(winregistry, "make_registry", lambda: fake)
        yield
        return
    try:
        yield
    finally:
        winregistry.WindowsRegistry(None).delete_tree("HKCU", root)
