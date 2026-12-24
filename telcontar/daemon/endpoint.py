"""Where the daemon of one ``TctHome`` listens and keeps its files.

Each home has its own daemon: the socket (or pipe) name derives from the home, so tests and
portable installs never meet a daemon of the real user. The core never reads ``TCT_HOME`` here:
the endpoint is built from a ``TctHome`` value.
"""

from __future__ import annotations

import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from telcontar.core.home import TctHome

# sun_path holds 108 bytes on Linux and 104 on macOS, including the final NUL.
MAX_SOCKET_PATH = 100


@dataclass(frozen=True)
class Endpoint:
    home: TctHome
    address: str  # socket path, or pipe name on Windows

    @property
    def daemon_dir(self) -> Path:
        return self.home.daemon_dir

    @property
    def start_lock(self) -> Path:
        return self.daemon_dir / "start.lock"

    @property
    def daemon_lock(self) -> Path:
        return self.daemon_dir / "daemon.lock"

    @property
    def pid_file(self) -> Path:
        return self.daemon_dir / "daemon.pid"

    @property
    def links_file(self) -> Path:
        """The port of the view server and the key of its links, kept across restarts."""
        return self.daemon_dir / "links.json"

    @property
    def log_file(self) -> Path:
        return self.daemon_dir / "daemon.log"

    @property
    def err_file(self) -> Path:
        return self.daemon_dir / "daemon.err"


def _digest(text: str, length: int) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:length]


def resolve(home: TctHome) -> Endpoint:
    """The endpoint of ``home``. Never ``$XDG_RUNTIME_DIR``: it is not set in every session."""
    root = home.root
    if sys.platform == "win32":
        from telcontar.daemon import _win32

        name = f"telcontar-{_digest(_win32.current_user_sid(), 16)}-{_digest(str(root).lower(), 8)}"
        return Endpoint(home, rf"\\.\pipe\{name}")
    path = home.daemon_dir / "daemon.sock"
    if len(os.fsencode(path)) > MAX_SOCKET_PATH:
        path = Path(f"/tmp/telcontar-{os.getuid()}") / f"{_digest(str(root), 16)}.sock"
    return Endpoint(home, str(path))
