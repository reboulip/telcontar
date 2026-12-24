"""Isolation for the journeys: a journey must never touch the real user directories.

The root conftest already points ``TCT_HOME`` at a temporary folder. This one goes further, for
this directory only: it also moves the home directory and the XDG / Windows data folders into a
fake home, so a path that ignores ``TCT_HOME`` (a ``Path.home()`` call, a ``platformdirs`` call)
lands in the fake home, where the check after each journey finds it. It also remembers what the
real ``~/.telcontar`` and the real platform data folder looked like before the journey, to prove
that they are unchanged afterwards.

There is deliberately no session-wide guard: a person running the 1.x app at the same time would
make such a guard fail for a reason that has nothing to do with the tests.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import platformdirs
import pytest

# What a named entry of the fake home must never be called.
FORBIDDEN_NAMES = frozenset({".telcontar", "telcontar"})
HOME_VARIABLES = ("HOME", "USERPROFILE")
UNSET_VARIABLES = ("HOMEDRIVE", "HOMEPATH")

TreeState = dict[str, tuple[int, int]] | None


def tree_state(path: Path) -> TreeState:
    """``{relative path: (size, mtime_ns)}`` of every entry below ``path``; ``None`` when ``path``
    does not exist. A single file gives ``{".": ...}``."""
    if not os.path.lexists(path):
        return None
    info = os.lstat(path)
    state: dict[str, tuple[int, int]] = {".": (info.st_size, info.st_mtime_ns)}
    if path.is_dir() and not path.is_symlink():
        for folder, dirs, files in os.walk(path):
            for name in (*dirs, *files):
                entry = Path(folder) / name
                stat = os.lstat(entry)
                state[entry.relative_to(path).as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return state


@dataclass(frozen=True)
class UserEnvironment:
    """The fake home of one journey and the real places it must leave alone."""

    home: Path
    real_paths: tuple[Path, ...]
    real_before: dict[Path, TreeState]

    def real_changes(self) -> dict[str, tuple[TreeState, TreeState]]:
        """``{path: (before, now)}`` for every real user directory that changed."""
        now = {path: tree_state(path) for path in self.real_paths}
        return {
            str(path): (self.real_before[path], now[path])
            for path in self.real_paths
            if now[path] != self.real_before[path]
        }

    def telcontar_entries(self) -> list[str]:
        """Every entry of the fake home named like telcontar state (any depth, any case)."""
        if not self.home.exists():
            return []
        found = []
        for folder, dirs, files in os.walk(self.home):
            for name in (*dirs, *files):
                if name.casefold() in FORBIDDEN_NAMES or "telcontar" in name.casefold():
                    found.append((Path(folder) / name).relative_to(self.home).as_posix())
        return sorted(found)


def _real_user_paths() -> tuple[Path, ...]:
    """The places 2.x (and 1.x) user state would reach if isolation failed. Computed before the
    environment is redirected: ``expanduser`` reads ``HOME`` / ``USERPROFILE`` when it is called."""
    candidates = [
        Path(os.path.expanduser("~/.telcontar")),
        Path(os.path.expanduser("~/.local/share/telcontar")),
        Path(platformdirs.user_data_path("telcontar", appauthor=False, roaming=False)),
    ]
    unique: list[Path] = []
    for path in candidates:
        if path not in unique:
            unique.append(path)
    return tuple(unique)


@pytest.fixture(autouse=True)
def user_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[UserEnvironment]:
    """Redirect the home directory and the data / config / cache folders of this journey to a
    fake home, then check afterwards that nothing of telcontar reached it or the real home.
    ``TCT_HOME`` stays what the root conftest set."""
    real_paths = _real_user_paths()
    real_before = {path: tree_state(path) for path in real_paths}
    home = tmp_path / "fake-home"
    home.mkdir()
    for name in HOME_VARIABLES:
        monkeypatch.setenv(name, str(home))
    for name in UNSET_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local" / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    environment = UserEnvironment(home, real_paths, real_before)
    yield environment
    assert environment.telcontar_entries() == [], "a journey wrote telcontar state in the home"
    assert environment.real_changes() == {}, "a journey changed a real user directory"


class PlatformdirsReached(AssertionError):
    """Raised when code asks ``platformdirs`` for a directory while a test forbids it."""


@pytest.fixture
def no_platformdirs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make every ``platformdirs.user_*`` / ``site_*`` function raise. Returns the list of the
    names that were called, so a test can check it is empty even if something swallowed the error."""
    reached: list[str] = []

    def trap_for(name: str) -> Callable[..., None]:
        def trap(*args: object, **kwargs: object) -> None:
            reached.append(name)
            raise PlatformdirsReached(f"platformdirs.{name} was called")

        return trap

    for name in dir(platformdirs):
        if name.startswith(("user_", "site_")) and callable(getattr(platformdirs, name)):
            monkeypatch.setattr(platformdirs, name, trap_for(name))
    return reached
