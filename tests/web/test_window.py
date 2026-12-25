"""The app's window on a real Windows desktop with Microsoft Edge (``ci-windows.yml``)."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from telcontar.cli.commands import app as app_cli
from telcontar.web import window
from tests.daemon.conftest import daemon_home  # noqa: F401  (a fixture, used by name)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Microsoft Edge on Windows")


def until(done: Callable[[], bool], what: str) -> None:
    end = time.monotonic() + 60
    while not done():
        assert time.monotonic() < end, (what, titles())
        time.sleep(0.2)


def titles() -> list[str]:
    import win32gui

    found: list[str] = []
    win32gui.EnumWindows(lambda handle, _: found.append(win32gui.GetWindowText(handle)), None)
    return sorted({title for title in found if title})


def test_a_second_launch_uses_the_same_window(
    daemon_home: object,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import win32con
    import win32gui

    monkeypatch.delenv("TCT_IN_PROCESS", raising=False)

    def tct(*args: str) -> None:
        subprocess.run([sys.executable, "-m", "telcontar", *args], check=True, timeout=120)

    for name in ("first", "second"):
        (tmp_path / name).mkdir()
        tct("init", str(tmp_path / name))
    assert app_cli.window_possible() and window.windows() == []
    try:
        tct("app", "--kb", str(tmp_path / "first"))
        until(lambda: "first - telcontar" in titles(), "the first window")
        [handle] = window.windows()
        tct("app", "--kb", str(tmp_path / "second"))
        until(lambda: win32gui.GetWindowText(handle) == "second - telcontar", "the same window")
        assert window.windows() == [handle]
    finally:
        for found in window.windows():
            win32gui.PostMessage(found, win32con.WM_CLOSE, 0, 0)
