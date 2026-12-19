"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def tct_home(tmp_path) -> Path:
    """The 2.x user-state root of the current test (not created on disk)."""
    return tmp_path / "tct-home"


@pytest.fixture(autouse=True)
def _isolated_tct_home(tct_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point TCT_HOME at an ephemeral directory so no 2.x code touches real user state."""
    monkeypatch.setenv("TCT_HOME", str(tct_home))
    # The CLI tests run the core in the test process. Tests of the daemon delete this variable.
    monkeypatch.setenv("TCT_IN_PROCESS", "1")
    # No test reaches the real OS keyring (a daemon subprocess inherits this too): tests that need
    # keys pass an InMemoryKeyring (tests/support/keyring.py).
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")
