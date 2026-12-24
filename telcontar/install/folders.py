"""Let this program write in the folders that Windows protects (Defender's controlled folder access).

Only an administrator may allow a program, so Windows asks the user (UAC): telcontar never allows
itself in silence. Defender reads the permission when a program starts: the daemon must start again
(``reopen``). Only the packaged ``tct.exe`` can be allowed: with uv the program is Python itself, and
allowing it would allow every Python script.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.repository.base import can_allow_folders
from telcontar.install.manage import Result, manifest_path, read_manifest, write_atomic

TARGET = "folders"


def _quoted(text: str) -> str:
    """A PowerShell literal. It takes the curly quotes for quotes too."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def script(verb: str, program: str, powershell: str) -> str:
    """Start ``<verb>-MpPreference`` for ``program`` as an administrator, and give its exit code."""
    inner = f"{verb}-MpPreference -ErrorAction Stop -ControlledFolderAccessAllowedApplications "
    return (
        f"$p = Start-Process {_quoted(powershell)} -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
        f"-ErrorAction Stop -ArgumentList '-NoProfile','-Command',{_quoted(inner + _quoted(program))}"
        "; exit $p.ExitCode"
    )


def elevated(verb: str) -> bool:
    """Whether the user accepted and Defender took it. Tests replace this one function."""
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    powershell = str(system / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    done = subprocess.run(
        [powershell, "-NoProfile", "-Command", script(verb, sys.executable, powershell)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    return done.returncode == 0


def allow(home: TctHome) -> None:
    """Ask Windows, and so the user, to let this program write in the protected folders."""
    if not can_allow_folders():
        raise TctError(
            ErrorCode.not_supported,
            "only the Windows packages of telcontar can be allowed in the protected folders",
            "Pick a folder outside Documents, Desktop and Pictures.",
        )
    if not elevated("Add"):
        raise TctError(
            ErrorCode.write_refused,
            "Windows did not allow telcontar in the protected folders",
            "Accept the question of Windows, or ask your administrator. Or pick another folder.",
        )
    manifest = read_manifest(home)
    manifest[TARGET] = {"program": sys.executable}
    write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))


def disallow(home: TctHome, ask: bool) -> Result:
    """Take the permission back. ``ask``: somebody is there to answer Windows. The manifest is
    untrusted: only this very program is ever named to Defender."""
    result = Result(TARGET)
    if not (ask and elevated("Remove")):
        result.notes.append(
            f"{sys.executable} is still allowed in the protected folders: remove it in Windows "
            "Security > Ransomware protection"
        )
        return result
    result.changes.append("remove the permission to write in the protected folders")
    manifest = read_manifest(home)
    manifest.pop(TARGET, None)
    write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return result


def reopen(home: TctHome, base: list[str]) -> None:
    """Start ``tct allow-folders --reopen`` detached: it stops this daemon and opens the app again,
    on the base of ``base`` (its arguments). Tests replace this one function."""
    if sys.platform != "win32":
        raise TctError(ErrorCode.not_supported, "Windows only")
    from telcontar.daemon import _win32

    quiet = {name: subprocess.DEVNULL for name in ("stdin", "stdout", "stderr")}
    command = [sys.executable, "allow-folders", "--reopen", *base]
    _win32.launch(command, str(home.root), {**quiet, "close_fds": True})
