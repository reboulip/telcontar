"""The app in a window of its own on Windows: Microsoft Edge without tabs (``msedge --app``).

One window: a page opened with ``w=1`` waits on ``/api/window`` for the next address, so the next launch
gives it to the open page (``app.show`` in the daemon) and brings the window to the front, which a
program cannot do with a browser tab. pywebview was refused: its .NET loader has no ARM64 build
(clr_loader 0.3.1). Without Edge, ``tct app`` uses the browser."""

from __future__ import annotations

import sys


def edge() -> str | None:
    """The path of ``msedge.exe``, or ``None``: not on Windows, or Edge was removed."""
    if sys.platform == "win32":
        import winreg

        key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                return str(winreg.QueryValue(hive, key)) or None
            except OSError:
                continue
    return None


def is_ours(title: str) -> bool:
    """The titles of the app page (``App.jsx``). A browser adds its own name to a tab's title."""
    return title == "telcontar" or title.endswith(" - telcontar")


def windows() -> list[int]:
    """The app's open windows, the front one first.

    shortcut: a launch while the first window still loads (no title yet) opens a second one; keep a lock
    if users meet it."""
    found: list[int] = []
    if sys.platform == "win32":
        import win32gui

        def look(handle: int, _: object) -> None:
            if (
                win32gui.IsWindowVisible(handle)
                and win32gui.GetClassName(handle).startswith("Chrome_WidgetWin_")
                and is_ours(win32gui.GetWindowText(handle))
            ):
                found.append(handle)

        win32gui.EnumWindows(look, None)
    return found


def bring_to_front(handle: int) -> None:
    if sys.platform == "win32":
        import pywintypes
        import win32con
        import win32gui

        try:
            if win32gui.IsIconic(handle):
                win32gui.ShowWindow(handle, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(handle)
        except pywintypes.error:
            pass  # Windows refused the front: the window blinks in the taskbar


def start(url: str) -> None:
    """A new window on ``url``. Raises ``OSError`` when Edge cannot start."""
    import subprocess

    program = edge()
    if program is None:
        raise OSError("Microsoft Edge is not installed")
    command = [program, f"--app={url}", "--window-size=1280,860", "--no-first-run"]
    subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
