"""Start the daemon so that it outlives, and holds no handle of, the client that started it.

The daemon takes its directories as arguments (``--home``, ``--user-home``): a launch through WMI
inherits no environment, so nothing may travel through it.

Launch on Windows, in order: not in a Job Object -> a plain detached process; in one -> break away
from it; if the job forbids that -> WMI (the process then belongs to WMI, not to the job); if WMI
fails -> start inside the job. A daemon inside a kill-on-close job dies with its host, and the
jobs it ran resume at the next start (D-08). ``daemon.status`` reports ``in_job_object``.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from telcontar.core.home import ensure_private_dir
from telcontar.daemon.endpoint import Endpoint

logger = logging.getLogger(__name__)


def daemon_command(endpoint: Endpoint, user_home: Path | None = None) -> list[str]:
    """The command line of a daemon for ``endpoint``."""
    if getattr(sys, "frozen", False):  # a frozen build has no ``-m``: the exe is ``tct`` itself
        command = [sys.executable, "daemon"]
    else:
        command = [sys.executable, "-m", "telcontar", "daemon"]
    command += ["--home", str(endpoint.home.root)]
    if user_home is not None:
        command += ["--user-home", str(user_home)]
    return command


def start_daemon(
    endpoint: Endpoint, user_home: Path | None = None, *, method: str | None = None
) -> str:
    """Launch the daemon and return how (``new-session``, ``detached``, ``breakaway``, ``wmi``,
    ``inside-job``). ``method`` forces ``wmi`` on Windows (tests)."""
    ensure_private_dir(endpoint.daemon_dir)
    command = daemon_command(endpoint, user_home)
    cwd = str(endpoint.home.root)
    if sys.platform == "win32" and method == "wmi":
        from telcontar.daemon import _win32

        _win32.start_through_wmi(command, cwd)
        return "wmi"
    errors = open(endpoint.err_file, "ab")  # noqa: SIM115
    options: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": errors,
        "close_fds": True,
        "cwd": cwd,
    }
    try:
        if sys.platform != "win32":
            process = subprocess.Popen(command, start_new_session=True, **options)
            how = "new-session"
        else:
            from telcontar.daemon import _win32

            process, how = _win32.launch(command, cwd, options)
            if process is None:
                return how
    finally:
        errors.close()
    # Reap the child if this client is long-lived (the MCP facade), so no zombie remains.
    threading.Thread(target=process.wait, daemon=True).start()
    return how


def pid_alive(pid: int) -> bool:
    """Whether a process with this pid exists (best effort)."""
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # type: ignore[attr-defined]
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return not _is_zombie(pid)


def _is_zombie(pid: int) -> bool:
    """A process that ended but was never reaped (its parent is gone and init does not wait, as
    in a container whose first process is not an init) counts as dead. Linux only."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as stat:
            fields = stat.read().rpartition(b")")[2].split()
    except OSError:
        return False
    return bool(fields) and fields[0] == b"Z"
