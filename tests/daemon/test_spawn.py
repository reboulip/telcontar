"""How the daemon is launched: command line and process helpers."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from telcontar.core.home import TctHome
from telcontar.daemon.endpoint import Endpoint
from telcontar.daemon.spawn import daemon_command, pid_alive


def _endpoint(tmp_path: Path) -> Endpoint:
    return Endpoint(TctHome(tmp_path / "home"), "unused")


def test_the_command_passes_the_directories_as_arguments(tmp_path: Path) -> None:
    command = daemon_command(_endpoint(tmp_path), tmp_path / "user")
    assert command[:4] == [sys.executable, "-m", "telcontar", "daemon"]
    assert command[command.index("--home") + 1] == str(tmp_path / "home")
    assert command[command.index("--user-home") + 1] == str(tmp_path / "user")


def test_without_a_user_home_the_option_is_left_out(tmp_path: Path) -> None:
    assert "--user-home" not in daemon_command(_endpoint(tmp_path))


def test_a_frozen_build_runs_its_own_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    command = daemon_command(_endpoint(tmp_path))
    assert command[:2] == [sys.executable, "daemon"]
    assert "-m" not in command


def test_pid_alive_tells_a_live_process_from_a_gone_one() -> None:
    assert pid_alive(os.getpid())
    assert not pid_alive(2**22 + 12345)
