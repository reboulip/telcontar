"""``Source``: how the core reaches files (ADR-19).

The core never touches the file system directly: it lists, reads and stats through a ``Source``
whose paths are **relative to the base root, POSIX, exactly as the OS returns them** (no
Unicode normalisation on the way in; ``open`` tries the NFC and NFD spellings on the way out).
``FileSystemSource`` is the only implementation in 2.0.

``walk`` never hashes and never follows a link. Directories that are ignored, and ``.tct``, are
pruned: nothing below them is visited. A directory with its own ``.tct/kb.toml`` is a nested base:
the walk stops there and reports it. What cannot be read is reported and the walk goes on.

Paths in ``walk`` come from ``os.scandir`` and are never resolved, so they are inside the base by
construction. ``open`` and ``stat`` take a path from a record, which is untrusted: they confine it.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from telcontar.core.repository.layout import KB_TOML, TCT_DIR
from telcontar.core.safety.confinement import confine

# ``st_file_attributes`` bits (Windows) that mean "the content is in the cloud, not on disk".
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
_OFFLINE_MASK = (
    FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)

Ignored = Callable[[str, bool], bool]


@dataclass(frozen=True)
class SourceItem:
    """A file seen by a walk. ``offline`` is True for a cloud-only file (always False on POSIX)."""

    rel: str
    size: int
    mtime_ns: int
    offline: bool = False


@dataclass(frozen=True)
class SkippedPath:
    """Something a walk did not visit: ``link``, ``sub_base``, ``unreadable``, ``undecodable``
    (a name the JSONL files cannot hold) or ``special`` (a socket, a device)."""

    rel: str
    reason: str


@dataclass(frozen=True)
class WalkReport:
    items: tuple[SourceItem, ...]
    skipped: tuple[SkippedPath, ...]
    sub_bases: tuple[str, ...]
    dirs: tuple[str, ...]


class Source(Protocol):
    root: Path

    def walk(self, ignored: Ignored) -> WalkReport: ...

    def open(self, rel: str) -> BinaryIO: ...

    def stat(self, rel: str) -> SourceItem: ...


def is_offline(file_attributes: int) -> bool:
    """True if Windows file attributes say the file is a cloud placeholder."""
    return bool(file_attributes & _OFFLINE_MASK)


class FileSystemSource:
    """The local disk."""

    def __init__(self, root: Path) -> None:
        self.root = Path(os.path.abspath(root))

    def walk(self, ignored: Ignored) -> WalkReport:
        items: list[SourceItem] = []
        skipped: list[SkippedPath] = []
        sub_bases: list[str] = []
        dirs: list[str] = []
        pending: list[tuple[str, str]] = [("", os.fspath(self.root))]
        while pending:
            rel_dir, directory = pending.pop()
            try:
                with os.scandir(directory) as scanner:
                    entries = sorted(scanner, key=lambda entry: entry.name)
            except OSError:
                skipped.append(SkippedPath(rel_dir, "unreadable"))
                continue
            for entry in entries:
                self._visit(entry, rel_dir, ignored, items, skipped, sub_bases, dirs, pending)
        return WalkReport(
            tuple(sorted(items, key=lambda item: item.rel)),
            tuple(sorted(skipped, key=lambda skip: (skip.rel, skip.reason))),
            tuple(sorted(sub_bases)),
            tuple(sorted(dirs)),
        )

    def _visit(
        self,
        entry: os.DirEntry[str],
        rel_dir: str,
        ignored: Ignored,
        items: list[SourceItem],
        skipped: list[SkippedPath],
        sub_bases: list[str],
        dirs: list[str],
        pending: list[tuple[str, str]],
    ) -> None:
        name = entry.name
        rel = f"{rel_dir}/{name}" if rel_dir else name
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            skipped.append(
                SkippedPath(rel.encode("utf-8", "replace").decode("utf-8"), "undecodable")
            )
            return
        if name.casefold() == TCT_DIR:
            return
        try:
            if entry.is_symlink() or entry.is_junction():
                skipped.append(SkippedPath(rel, "link"))
                return
            is_dir = entry.is_dir(follow_symlinks=False)
            is_file = entry.is_file(follow_symlinks=False)
        except OSError:
            skipped.append(SkippedPath(rel, "unreadable"))
            return
        if is_dir:
            if ignored(rel, True):
                return
            if os.path.isfile(os.path.join(entry.path, TCT_DIR, KB_TOML)):
                sub_bases.append(rel)
                skipped.append(SkippedPath(rel, "sub_base"))
                return
            dirs.append(rel)
            pending.append((rel, entry.path))
        elif is_file:
            if ignored(rel, False):
                return
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                skipped.append(SkippedPath(rel, "unreadable"))
                return
            offline = is_offline(getattr(info, "st_file_attributes", 0))
            items.append(SourceItem(rel, info.st_size, info.st_mtime_ns, offline))
        else:
            skipped.append(SkippedPath(rel, "special"))

    def _spellings(self, rel: str) -> list[str]:
        forms = [rel, unicodedata.normalize("NFC", rel), unicodedata.normalize("NFD", rel)]
        return list(dict.fromkeys(forms))

    def open(self, rel: str) -> BinaryIO:
        """Open a file for reading. Tries ``rel`` as given, then its NFC and NFD spellings."""
        last: FileNotFoundError | None = None
        for form in self._spellings(rel):
            try:
                return confine(self.root, form).abs.open("rb")
            except FileNotFoundError as exc:
                last = exc
        assert last is not None
        raise last

    def stat(self, rel: str) -> SourceItem:
        """Size and mtime of a file, without following a link."""
        last: FileNotFoundError | None = None
        for form in self._spellings(rel):
            try:
                path = confine(self.root, form).abs
                info = os.lstat(path)
            except FileNotFoundError as exc:
                last = exc
                continue
            offline = is_offline(getattr(info, "st_file_attributes", 0))
            return SourceItem(form, info.st_size, info.st_mtime_ns, offline)
        assert last is not None
        raise last
