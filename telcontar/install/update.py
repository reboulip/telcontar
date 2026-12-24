"""Look for a newer release, and install it over an MSI install.

Two network calls: the release list of the project on GitHub (when the app opens, unless the user
turned ``[updates] check`` off, and on the app's button or ``tct update``), then the MSI, only when
the user asks. Neither sends anything about the user, the machine or a base. The MSI is run only when its
SHA-256 is the one GitHub publishes for that file; the packages are not signed (ADR-20), so this
trusts the project's GitHub releases, as a download by hand does.

The MSI does the replacement itself (``packaging/windows/telcontar.wxs``): it stops telcontar,
replaces the program, keeps the data folder and the integrations, and opens the app again.
Another kind of install is told what to run or where to download.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import sysconfig
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from telcontar import __version__
from telcontar.core import machinepolicy
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome, ensure_private_dir, user_home

REPO = "reboulip/telcontar"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
PAGES = f"https://github.com/{REPO}/releases"
UV_COMMAND = "uv tool upgrade telcontar"
TIMEOUT = 20.0
CHUNK = 1 << 20

How = Literal["msi", "uv", "other"]
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+)|\.(dev)(\d+))?")
_STAGES = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 9}


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    """Its page, for a person."""
    msi_url: str | None = None
    """The MSI of this machine's architecture, when the release has one with a published hash."""
    sha256: str = ""
    size: int = 0


def order(version: str) -> tuple[int, ...] | None:
    """What sorts the versions this project releases (PEP 440, no post); ``None`` for another."""
    match = _VERSION.fullmatch(version)
    if match is None:
        return None
    major, minor, patch, pre, pre_n, dev, dev_n = match.groups()
    return int(major), int(minor), int(patch), _STAGES[pre or dev], int(pre_n or dev_n or 0)


def failed(message: str, hint: str) -> TctError:
    return TctError(ErrorCode.update_failed, message, hint)


def how_installed() -> How:
    """Tests replace this one function."""
    if getattr(sys, "frozen", False):
        local = os.environ.get("LOCALAPPDATA") or str(user_home() / "AppData" / "Local")
        msi = Path(local) / "Programs" / "Telcontar"  # INSTALLFOLDER of telcontar.wxs
        return "msi" if Path(sys.executable).parent == msi else "other"
    return "uv" if (Path(sys.prefix) / "uv-receipt.toml").is_file() else "other"


def open_url(url: str) -> Any:
    """Every network call of this module. Tests replace this one function."""
    request = urllib.request.Request(url, headers={"User-Agent": "telcontar"})
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def newest(current: str = __version__) -> Release | None:
    """The newest published release above ``current``, or ``None``. A pre-release counts only for
    a user who runs one. ``policy_locked`` when the machine policy forbids it."""
    machinepolicy.check_updates()
    try:
        with open_url(RELEASES) as response:
            listed = json.loads(response.read())
        found = [_release(row) for row in listed if not row["draft"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise failed(
            f"could not read the list of releases: {exc}", f"Check the network, or open {PAGES}."
        ) from exc
    mine = order(current) or (0,)
    final = len(mine) < 4 or mine[3] == _STAGES[None]
    above = [
        (key, release)
        for release in found
        if (key := order(release.version)) and key > mine and (key[3] == 9 or not final)
    ]
    return max(above, key=lambda pair: pair[0])[1] if above else None


def _release(row: dict[str, Any]) -> Release:
    version = str(row["tag_name"]).removeprefix("v")
    page = f"{PAGES}/tag/v{version}"
    arch = "arm64" if sysconfig.get_platform() == "win-arm64" else "x64"
    name = f"telcontar-{version}-windows-{arch}.msi"
    for asset in row["assets"]:
        digest = str(asset.get("digest") or "")
        if asset["name"] == name and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            url = f"{PAGES}/download/v{version}/{name}"  # ours, not one the answer gives
            return Release(version, page, url, digest.removeprefix("sha256:"), int(asset["size"]))
    return Release(version, page)


def download(home: TctHome, release: Release, progress: Callable[[int, int], None]) -> Path:
    """The MSI in ``TCT_HOME/updates``, its hash checked. ``progress`` hears (done, total) in MB,
    and may raise to stop. One file, that the next update replaces."""
    assert release.msi_url is not None
    folder = home.root / "updates"
    ensure_private_dir(folder)
    part, target = folder / "telcontar.msi.part", folder / "telcontar.msi"
    seen, done = hashlib.sha256(), 0
    try:
        with open_url(release.msi_url) as response, part.open("wb") as out:
            while (block := response.read(CHUNK)) and done <= release.size:
                out.write(block)
                seen.update(block)
                done += len(block)
                progress(done // 10**6, release.size // 10**6)
    except OSError as exc:
        raise failed(
            f"could not download the MSI: {exc}", f"Try again, or open {release.url}."
        ) from exc
    if seen.hexdigest() != release.sha256:
        part.write_bytes(b"")  # no deletion API: an empty file runs nothing
        raise failed(
            "the downloaded MSI does not have the published SHA-256: it was not run",
            f"Try again, or open {release.url}.",
        )
    os.replace(part, target)
    return target


def start(home: TctHome, msi: Path) -> subprocess.Popen[bytes] | None:
    """Run the MSI, detached: it stops this very program. ``None`` when it was started another way
    and cannot be watched. Tests replace this one function."""
    if sys.platform != "win32":
        raise TctError(ErrorCode.not_supported, "an MSI installs on Windows only")
    from telcontar.daemon import _win32

    root = os.environ.get("SystemRoot", r"C:\Windows")
    command = [str(Path(root) / "System32" / "msiexec.exe"), "/i", str(msi), "/passive"]
    command += ["/norestart", "/l*v", str(log_file(home)), "RELAUNCH=1"]
    quiet = {name: subprocess.DEVNULL for name in ("stdin", "stdout", "stderr")}
    process, _how = _win32.launch(command, str(home.root), {**quiet, "close_fds": True})
    return process


def log_file(home: TctHome) -> Path:
    return home.root / "updates" / "install.log"
