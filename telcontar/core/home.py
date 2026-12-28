"""Local state root (ADR-26): ``TCT_HOME`` or the platform user-data directory.

This is the only module that reads ``TCT_HOME`` or calls ``platformdirs``. Everything else
receives a ``TctHome`` value. Nothing here creates a directory at import time or in
``from_env``: a caller creates directories only when it writes.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import platformdirs

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid

ENV_VAR = "TCT_HOME"


@dataclass(frozen=True)
class TctHome:
    """The root of the user's local 2.x state."""

    root: Path

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> TctHome:
        """Resolve the root now. An empty ``TCT_HOME`` counts as unset."""
        env = os.environ if environ is None else environ
        override = env.get(ENV_VAR, "").strip()
        if override:
            return cls(Path(override).expanduser().resolve())
        return cls(Path(platformdirs.user_data_path("telcontar", appauthor=False, roaming=False)))

    @property
    def config_file(self) -> Path:
        return self.root / "config.toml"

    @property
    def kbs_dir(self) -> Path:
        return self.root / "kbs"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"

    @property
    def daemon_dir(self) -> Path:
        return self.root / "daemon"

    @property
    def log_file(self) -> Path:
        return self.daemon_dir / "daemon.log"

    def kb_dir(self, kb_id: str) -> Path:
        """The local state directory of one base.

        A ``kb_id`` comes from ``.tct/kb.toml``, which a colleague can edit or sync, so it is
        untrusted: only a canonical ULID may reach a path.
        """
        if not is_ulid(kb_id):
            raise TctError(
                ErrorCode.kb_invalid,
                "the base identifier is not a valid ULID",
                "Check the id in .tct/kb.toml.",
            )
        return self.kbs_dir / kb_id


def ensure_private_dir(path: Path) -> Path:
    """Create ``path`` as a 0700 directory. Refuse one that another user owns (POSIX)."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform != "win32":
        info = os.lstat(path)
        if info.st_uid != os.getuid() or not path.is_dir() or path.is_symlink():
            raise PermissionError(f"{path} is not a directory owned by this user")
        os.chmod(path, 0o700)
    return path


def legacy_1x_config_dir() -> Path:
    """Where telcontar 1.x kept its user settings (``~/.telcontar``). Read only: the migration
    copies from it and never writes there."""
    return user_home() / ".telcontar"


def user_home() -> Path:
    """The user's home folder. A facade passes it to ``Engine(user_home=...)`` so that ``kb.init``
    refuses to make a base of it. This is the only place the core asks the OS for it."""
    return Path.home()
