"""Fixtures of the daemon tests: a short real ``TCT_HOME`` and the clean-up of its daemon.

A unix socket path is limited to about 100 bytes, and pytest's ``tmp_path`` is longer than that on
some machines (the endpoint then falls back to ``/tmp/telcontar-<uid>/``). The daemon tests use a
short folder of their own so both paths stay visible in the tests that are about them.
"""

from __future__ import annotations

import os
import shutil
import signal
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from telcontar.core.home import TctHome
from telcontar.daemon.endpoint import resolve
from telcontar.daemon.spawn import pid_alive


def daemon_pid(home: TctHome) -> int | None:
    pid_file = home.daemon_dir / "daemon.pid"
    try:
        return int(pid_file.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None


def wait_until(check, timeout: float = 10.0) -> bool:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return bool(check())


def hard_kill(pid: int) -> None:
    """End a process at once, without letting it clean up (SIGKILL; TerminateProcess on Windows)."""
    sig = signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def kill_daemon(home: TctHome) -> None:
    """Stop the daemon of ``home`` whatever it is doing (a test teardown)."""
    pid = daemon_pid(home)
    if pid is not None and pid_alive(pid):
        hard_kill(pid)
        wait_until(lambda: not pid_alive(pid), 5)


@pytest.fixture
def daemon_home(monkeypatch: pytest.MonkeyPatch) -> Iterator[TctHome]:
    root = Path(tempfile.mkdtemp(prefix="tct-")).resolve()
    monkeypatch.setenv("TCT_HOME", str(root))
    monkeypatch.delenv("TCT_IN_PROCESS", raising=False)
    # A safety net: a test that forgets a daemon cannot leave it running for long.
    (root / "config.toml").write_text("[daemon]\nidle_timeout = 20\n", encoding="utf-8")
    home = TctHome(root)
    yield home
    kill_daemon(home)
    address = Path(resolve(home).address)
    if not str(address).startswith(str(root)):  # the /tmp fallback lives outside the home
        address.unlink(missing_ok=True)
    shutil.rmtree(root, ignore_errors=True)
