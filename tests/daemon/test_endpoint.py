"""Where the daemon listens: one endpoint per home, never in ``$XDG_RUNTIME_DIR``."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from telcontar.core.home import TctHome
from telcontar.daemon.endpoint import MAX_SOCKET_PATH, resolve

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="unix socket paths")


@posix_only
def test_the_socket_lives_under_the_home(tmp_path: Path) -> None:
    root = tmp_path / "h"
    endpoint = resolve(TctHome(root))
    assert endpoint.address == str(root / "daemon" / "daemon.sock")
    assert endpoint.pid_file == root / "daemon" / "daemon.pid"
    assert endpoint.log_file.name == "daemon.log"


@posix_only
def test_a_long_home_falls_back_to_a_short_hashed_path(tmp_path: Path) -> None:
    home = TctHome(tmp_path / ("deep-" * 25))
    address = resolve(home).address
    assert len(os.fsencode(address)) <= MAX_SOCKET_PATH
    assert address.startswith(f"/tmp/telcontar-{os.getuid()}/")
    assert address == resolve(home).address  # stable
    assert address != resolve(TctHome(tmp_path / ("deep-" * 24))).address


@posix_only
def test_xdg_runtime_dir_is_never_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    assert "run" not in resolve(TctHome(tmp_path / "h")).address.replace(str(tmp_path), "")
