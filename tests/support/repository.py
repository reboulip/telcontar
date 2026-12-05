"""Helpers for repository tests: record lines, a ready store, and a snapshot of a folder tree."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from telcontar.core.ids import UlidFactory
from telcontar.core.repository.jsonl import Record, encode_line
from telcontar.core.repository.layout import Layout
from telcontar.core.repository.store import RecordStore
from tests.support.clock import FakeClock

WRITER = "tct/test"


def counter_ids() -> UlidFactory:
    """A ULID factory that gives the same ids in every run."""
    return UlidFactory(now_ms=lambda: 1_700_000_000_000, entropy=lambda size: b"\x00" * size)


def make_store(
    root: Path,
    *,
    clock: FakeClock | None = None,
    read_only: bool = False,
    auto_compact: bool = True,
) -> tuple[RecordStore, Layout, FakeClock]:
    """A store over ``root/.tct/records`` (nothing is created until the first write)."""
    layout = Layout(root)
    fake = clock or FakeClock()
    store = RecordStore(
        layout,
        clock=fake,
        writer=WRITER,
        read_only=read_only,
        new_id=counter_ids().new,
        auto_compact=auto_compact,
    )
    return store, layout, fake


def line(
    kind: str,
    record_id: str,
    at: str = "2026-12-05T09:00:00.000Z",
    data: dict[str, Any] | None = None,
    *,
    op: str = "upsert",
    v: int = 1,
) -> str:
    """The text of one record line (without its newline)."""
    record = Record(
        v, "tombstone" if op == "tombstone" else "upsert", kind, record_id, at, WRITER, data
    )
    return encode_line(record)


def write_lines(path: Path, lines: Sequence[str], *, trailing_newline: bool = True) -> Path:
    """Write record lines to a file (tests build torn or corrupt files themselves: a committed
    one would be "fixed" by the pre-commit end-of-file hook)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + ("\n" if trailing_newline and lines else "")
    path.write_bytes(text.encode("utf-8"))
    return path


def read_text_lines(path: Path) -> list[str]:
    return [piece for piece in path.read_text(encoding="utf-8").split("\n") if piece]


def tree_snapshot(root: Path) -> dict[str, tuple[int, str]]:
    """``{relative path: (size, sha256)}`` of every file below ``root``."""
    snapshot = {}
    for folder, _dirs, files in os.walk(root):
        for name in files:
            path = Path(folder) / name
            rel = path.relative_to(root).as_posix()
            snapshot[rel] = (path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
    return snapshot


def lock_is_free(path: Path) -> bool:
    """True if nobody holds the file lock. The probe takes the lock and gives it back."""
    from telcontar.core.locks import FileLock

    probe = FileLock(path)
    if not probe.try_acquire():
        return False
    probe.release()
    return True
