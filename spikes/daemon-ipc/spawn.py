"""Start the daemon so that it outlives, and holds no handle of, the client that started it."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import endpoint as ep

DAEMON = Path(__file__).with_name("daemon.py")


def start_daemon(endpoint: ep.Endpoint) -> str:
    """Return how the daemon was launched (recorded by the harness)."""
    command = [sys.executable, str(DAEMON), "--home", str(endpoint.home)]
    if timeout := os.environ.get("TCT_IDLE_TIMEOUT"):
        command += ["--idle-timeout", timeout]
    errors = open(endpoint.daemon_dir / "daemon.err", "ab")  # noqa: SIM115
    options = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": errors,
        "close_fds": True,
        "cwd": str(endpoint.home),
    }
    try:
        if sys.platform != "win32":
            process = subprocess.Popen(command, start_new_session=True, **options)
            how = "new-session"
        elif os.environ.get("TCT_DETACH") == "wmi":
            _start_through_wmi(command, str(endpoint.home))
            return "wmi"
        else:
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                process = subprocess.Popen(
                    command,
                    creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB,
                    **options,
                )
                how = "breakaway"
            except PermissionError:  # the enclosing Job Object forbids breakaway
                process = subprocess.Popen(command, creationflags=flags, **options)
                how = "inside-job"
    finally:
        errors.close()
    # Reap the child if this client is long-lived (the MCP relay), so no zombie remains.
    threading.Thread(target=process.wait, daemon=True).start()
    return how


def _start_through_wmi(command: list[str], cwd: str) -> None:
    """Win32_Process.Create: the new process belongs to WMI, not to the caller's Job Object.

    It does not inherit the caller's environment, hence everything travels on the command line.
    """
    import win32com.client

    service = win32com.client.GetObject("winmgmts:root\\cimv2")
    startup = service.Get("Win32_ProcessStartup").SpawnInstance_()
    startup.ShowWindow = 0
    process_class = service.Get("Win32_Process")
    params = process_class.Methods_("Create").InParameters.SpawnInstance_()
    params.CommandLine = subprocess.list2cmdline(command)
    params.CurrentDirectory = cwd
    params.ProcessStartupInformation = startup
    result = process_class.ExecMethod_("Create", params)
    if result.ReturnValue != 0:
        raise OSError(f"Win32_Process.Create returned {result.ReturnValue}")
