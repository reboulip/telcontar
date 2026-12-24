"""Test doubles for the engine: a fake open base and a way to register test-only commands."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from telcontar.core import commands
from telcontar.core.commands import Command


class FakeKb:
    """A minimal ``KbHandle``: enough for the engine, no repository behind it."""

    def __init__(self, kb_id: str, root: Path, *, read_only: bool = False) -> None:
        self._kb_id = kb_id
        self._root = root
        self._read_only = read_only
        self.closed = False

    @property
    def kb_id(self) -> str:
        return self._kb_id

    @property
    def root(self) -> Path:
        return self._root

    @property
    def read_only(self) -> bool:
        return self._read_only

    def close(self) -> None:
        self.closed = True


@contextmanager
def registered(*cmds: Command) -> Iterator[None]:
    """Register test-only commands for the duration of a ``with`` block."""
    for cmd in cmds:
        commands.register(cmd)
    try:
        yield
    finally:
        for cmd in cmds:
            commands.unregister(cmd.name)
