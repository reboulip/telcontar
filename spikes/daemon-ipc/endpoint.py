"""Per-user endpoint and daemon files, all rooted at TCT_HOME.

The spike refuses to run without TCT_HOME so that it can never write to a real user folder.
"""

from __future__ import annotations

import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

# sun_path holds 108 bytes on Linux and 104 on macOS, including the final NUL.
MAX_SOCKET_PATH = 100


@dataclass(frozen=True)
class Endpoint:
    home: Path
    address: str  # socket path, or pipe name on Windows

    @property
    def daemon_dir(self) -> Path:
        return self.home / "daemon"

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
    def log_file(self) -> Path:
        return self.daemon_dir / "daemon.log"

    @property
    def db(self) -> Path:
        return self.home / "kb" / "state.db"


def current_user_sid() -> str:
    import win32api
    import win32security

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    return win32security.ConvertSidToStringSid(sid)


def _digest(text: str, length: int) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:length]


def resolve(home: str | Path | None = None) -> Endpoint:
    raw = home or os.environ.get("TCT_HOME")
    if not raw:
        raise SystemExit("TCT_HOME must be set: this spike never uses a real user folder")
    root = Path(raw).resolve()
    if sys.platform == "win32":
        name = f"telcontar-{_digest(current_user_sid(), 16)}-{_digest(str(root).lower(), 8)}"
        return Endpoint(root, rf"\\.\pipe\{name}")
    path = root / "daemon" / "daemon.sock"
    if len(os.fsencode(path)) > MAX_SOCKET_PATH:
        path = Path(f"/tmp/telcontar-{os.getuid()}") / f"{_digest(str(root), 16)}.sock"
    return Endpoint(root, str(path))


def private_dir(path: Path) -> Path:
    """Create ``path`` as a 0700 directory and refuse one that somebody else owns."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform != "win32":
        info = os.lstat(path)
        if info.st_uid != os.getuid() or not os.path.isdir(path) or os.path.islink(path):
            raise PermissionError(f"{path} is not a directory owned by this user")
        os.chmod(path, 0o700)
    return path
