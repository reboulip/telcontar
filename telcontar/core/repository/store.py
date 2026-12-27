"""``RecordStore``: the records of a base, as sharded JSONL files with last-write-wins.

Reads give the current state of each ``(kind, id)``: the last line in file order wins, and a
tombstone hides a record without ever removing a line. Writes append one line per change;
``upsert`` writes nothing when the data is identical to the current state (so a rescan of an
unchanged corpus writes no line). A ``batch()`` buffers the lines and writes each touched file once.

Durability: an append is flushed, not fsynced; ``sync()`` fsyncs the touched files (call it at a
job checkpoint and at the end), and compaction fsyncs before its atomic replace.

Compaction rewrites a file with one line per ``(kind, id)`` (tombstones kept, so an old copy from
a sync client cannot bring a record back). It never rewrites a file that holds lines of a newer
format: they would be dropped.

``repair()`` runs when a base is opened for writing: it merges sync-conflict copies (highest ``at``
wins; a tie keeps the canonical file, then the earlier copy name) and moves each copy to
``.tct/bin/``; it also copies a file with a torn or corrupt line to ``.tct/bin/`` before rewriting
it. A read-only open reports the same findings and changes nothing. The store never deletes.
"""

from __future__ import annotations

import copy
import os
import re
import threading
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from telcontar.core.clock import Clock, now_iso, parse_iso
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository import bin as trash
from telcontar.core.repository.jsonl import (
    SUPPORTED_VERSION,
    Record,
    ShardRead,
    append_lines,
    encode_line,
    find_conflict_copies,
    fsync_file,
    read_shard,
    valid_record_id,
    write_atomic,
)
from telcontar.core.repository.layout import (
    KINDS,
    SHARDED_DIRS,
    SINGLE_FILES,
    Layout,
    check_kind,
)

COMPACT_MIN_LINES = 64
_SHARD_FILE = re.compile(r"^[0-9a-f]{2}\.jsonl$")
_COPY_SEPARATORS = " -._("
_EARLIEST = datetime.min.replace(tzinfo=UTC)


class RecordKind(StrEnum):
    doc = "doc"
    content = "content"
    fragment = "fragment"
    ku = "ku"
    concept = "concept"
    entity = "entity"
    relation = "relation"
    event = "event"
    contradiction = "contradiction"
    bundle = "bundle"
    capitalisation = "capitalisation"
    placement = "placement"
    sheet = "sheet"
    discovery = "discovery"


assert {kind.value for kind in RecordKind} == KINDS


@dataclass(frozen=True)
class RepairReport:
    """What an open found in the record files. Paths are relative to ``.tct/records/``."""

    truncated: tuple[str, ...] = ()
    corrupt: tuple[str, ...] = ()
    merged: tuple[str, ...] = ()
    unmerged: tuple[str, ...] = ()
    newer: tuple[str, ...] = ()

    def is_empty(self) -> bool:
        return not (self.truncated or self.corrupt or self.merged or self.unmerged or self.newer)

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "truncated": list(self.truncated),
            "corrupt": list(self.corrupt),
            "merged": list(self.merged),
            "unmerged": list(self.unmerged),
            "newer": list(self.newer),
        }


# -- finding the files ------------------------------------------------------------------------------


def record_files(layout: Layout) -> list[Path]:
    """Every canonical record file that exists, sorted."""
    found = []
    for directory in SHARDED_DIRS.values():
        folder = layout.records / directory
        if folder.is_dir():
            found += [folder / n for n in os.listdir(folder) if _SHARD_FILE.fullmatch(n)]
    found += [
        layout.records / rel for rel in SINGLE_FILES.values() if (layout.records / rel).is_file()
    ]
    return sorted(found)


def conflict_groups(layout: Layout) -> dict[Path, list[Path]]:
    """Canonical file -> sync-conflict copies of it (the canonical file may not exist)."""
    groups: dict[Path, list[Path]] = {}
    for directory in SHARDED_DIRS.values():
        folder = layout.records / directory
        if not folder.is_dir():
            continue
        for name in sorted(os.listdir(folder)):
            stem = name[: -len(".jsonl")]
            if not name.endswith(".jsonl") or _SHARD_FILE.fullmatch(name):
                continue
            head = stem[:2]
            if len(stem) > 2 and re.fullmatch(r"[0-9a-f]{2}", head) and stem[2] in _COPY_SEPARATORS:
                if (folder / name).is_file():
                    groups.setdefault(folder / f"{head}.jsonl", []).append(folder / name)
    for rel in SINGLE_FILES.values():
        canonical = layout.records / rel
        if copies := find_conflict_copies(canonical):
            groups.setdefault(canonical, []).extend(copies)
    return groups


def inspect(layout: Layout) -> RepairReport:
    """Look for torn lines, bad lines, newer-format lines and conflict copies. Changes nothing."""
    truncated, corrupt, newer, unmerged = [], [], [], []
    for path in record_files(layout):
        read = read_shard(path)
        rel = layout.relative(path)
        if read.truncated_tail:
            truncated.append(rel)
        if read.corrupt_lines:
            corrupt.append(rel)
        if read.newer_version:
            newer.append(rel)
    for canonical, copies in conflict_groups(layout).items():
        unmerged += [layout.relative(copy_path) for copy_path in copies]
        for copy_path in copies:
            if read_shard(copy_path).newer_version:
                newer.append(layout.relative(copy_path))
    return RepairReport(
        tuple(truncated), tuple(corrupt), (), tuple(unmerged), tuple(dict.fromkeys(newer))
    )


def _at_key(at: str) -> datetime:
    try:
        return parse_iso(at)
    except TctError:
        return _EARLIEST


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return None
    return (info.st_size, info.st_mtime_ns)


@dataclass
class _Shard:
    """The in-memory state of one record file."""

    stamp: tuple[int, int] | None
    records: dict[tuple[str, str], Record] = field(default_factory=dict)
    lines: int = 0
    newer: bool = False


class RecordStore:
    """Current state of every record of a base, with append-only writes."""

    def __init__(
        self,
        layout: Layout,
        *,
        clock: Clock,
        writer: str,
        read_only: bool,
        new_id: Callable[[], str],
        auto_compact: bool = True,
    ) -> None:
        self._layout = layout
        self._clock = clock
        self._writer = writer
        self._read_only = read_only
        self._new_id = new_id
        self._auto_compact = auto_compact
        self._lock = threading.RLock()
        self._cache: dict[Path, _Shard] = {}
        self._pending: dict[Path, list[str]] = {}
        self._touched: set[Path] = set()
        self._depth = 0
        self._report = RepairReport()

    @property
    def repair_report(self) -> RepairReport:
        return self._report

    @property
    def read_only(self) -> bool:
        return self._read_only

    # -- reading ------------------------------------------------------------------------------

    def get(self, kind: str, record_id: str) -> dict[str, Any] | None:
        """The current data of a record, or ``None`` if it does not exist or was tombstoned."""
        path = self._layout.file_for_id(kind, record_id)
        with self._lock:
            record = self._shard(path).records.get((kind, record_id))
            if record is None or record.op != "upsert" or record.data is None:
                return None
            return copy.deepcopy(record.data)

    def live(self, kind: str) -> Iterator[tuple[str, dict[str, Any]]]:
        """Every live record of a kind as ``(id, data)``, sorted by id."""
        check_kind(kind)
        rows: list[tuple[str, dict[str, Any]]] = []
        with self._lock:
            for path in self._files_for(kind):
                for (record_kind, record_id), record in self._shard(path).records.items():
                    if record_kind == kind and record.op == "upsert" and record.data is not None:
                        rows.append((record_id, copy.deepcopy(record.data)))
        rows.sort(key=lambda row: row[0])
        return iter(rows)

    def shard_stamps(self) -> dict[str, tuple[int, int]]:
        """``{"docs/3f.jsonl": (size, mtime_ns), ...}`` for every record file (for the state db)."""
        with self._lock:
            self.flush()
            stamps = {}
            for path in record_files(self._layout):
                stamp = _stamp(path)
                if stamp is not None:
                    stamps[self._layout.relative(path)] = stamp
            return stamps

    def shard_stamp(self, rel: str) -> tuple[int, int]:
        """``(size, mtime_ns)`` of one record file that exists, after a flush."""
        with self._lock:
            self.flush()
            info = os.stat(self._layout.records / rel)
            return (info.st_size, info.st_mtime_ns)

    def read_records(self, rel: str) -> list[Record]:
        """Every valid line of one record file, in file order (a full replay)."""
        with self._lock:
            self.flush()
            path = (self._layout.records / rel).resolve()
            if not path.is_relative_to(self._layout.records.resolve()):
                raise TctError(ErrorCode.invalid_argument, f"not a record file: {rel!r}")
            return read_shard(path).records

    # -- writing ------------------------------------------------------------------------------

    def upsert(self, kind: str, record_id: str, data: dict[str, Any]) -> bool:
        """Set a record. Return False, writing nothing, if the data is the current state."""
        path = self._prepare_write(kind, record_id)
        with self._lock:
            shard = self._shard(path)
            current = shard.records.get((kind, record_id))
            if current is not None and current.op == "upsert" and current.data == data:
                return False
            record = Record(
                SUPPORTED_VERSION,
                "upsert",
                kind,
                record_id,
                now_iso(self._clock),
                self._writer,
                copy.deepcopy(data),
            )
            self._apply(path, shard, record)
            return True

    def tombstone(self, kind: str, record_id: str) -> bool:
        """Hide a record. Return False if it was not live."""
        path = self._prepare_write(kind, record_id)
        with self._lock:
            shard = self._shard(path)
            current = shard.records.get((kind, record_id))
            if current is None or current.op != "upsert":
                return False
            record = Record(
                SUPPORTED_VERSION, "tombstone", kind, record_id, now_iso(self._clock), self._writer
            )
            self._apply(path, shard, record)
            return True

    @contextmanager
    def batch(self) -> Generator[None]:
        """Buffer writes and append each touched file once on exit. Not a transaction: whatever
        was applied before an error is still written, so memory and disk stay in step."""
        with self._lock:
            self._depth += 1
        try:
            yield
        finally:
            with self._lock:
                self._depth -= 1
                if self._depth == 0:
                    self.flush()

    def flush(self) -> None:
        """Append buffered lines to their files (one write per file)."""
        with self._lock:
            pending, self._pending = self._pending, {}
            for path, lines in pending.items():
                shard = self._cache.get(path)
                stale = shard is not None and shard.stamp != _stamp(path)
                append_lines(path, lines)
                if stale:  # a sync client changed the file: re-read it, never compact from memory
                    self._cache.pop(path, None)
                elif shard is not None:
                    shard.stamp = _stamp(path)
            if self._auto_compact and not self._read_only:
                for path in pending:
                    self._compact_if_due(path)

    def sync(self) -> None:
        """Flush, then fsync every file touched since the last sync (a job checkpoint)."""
        with self._lock:
            self.flush()
            for path in sorted(self._touched):
                if path.exists():
                    fsync_file(path)
            _fsync_dirs({path.parent for path in self._touched})
            self._touched.clear()

    def close(self) -> None:
        """Flush and fsync. The store may still be read afterwards."""
        self.sync()

    def compact(self, kind: str | None = None, *, force: bool = False) -> int:
        """Rewrite files that carry superseded lines. Return how many were rewritten.

        Without ``force`` only files over the threshold (more than twice as many lines as ids,
        and at least 64 lines) are rewritten.
        """
        self._require_writable()
        with self._lock:
            self.flush()
            count = 0
            paths = self._files_for(kind) if kind else record_files(self._layout)
            for path in paths:
                shard = self._shard(path)
                due = shard.lines > len(shard.records) if force else self._due(shard)
                if due and self._rewrite(path, shard):
                    count += 1
            return count

    # -- repair at open -------------------------------------------------------------------------

    def repair(self) -> RepairReport:
        """Merge conflict copies and repair torn or corrupt files (writable store); report only
        for a read-only store."""
        with self._lock:
            found = inspect(self._layout)
            if self._read_only:
                self._report = found
                return found
            self.flush()
            batch: Path | None = None
            entries: list[dict[str, Any]] = []

            def aside(source: Path, why: str, *, move: bool) -> None:
                nonlocal batch
                if batch is None:
                    batch = trash.new_batch(self._layout, self._new_id)
                rel = source.relative_to(self._layout.root).as_posix()
                stored = trash.set_aside(batch, source, rel, move=move)
                entries.append(
                    {
                        "original": rel,
                        "content_id": None,
                        "stored": stored.relative_to(batch).as_posix(),
                        "why": why,
                    }
                )

            merged: list[str] = []
            left_alone: list[str] = []
            merged_canonicals: set[str] = set()
            for canonical, copies in conflict_groups(self._layout).items():
                names = [self._layout.relative(copy_path) for copy_path in copies]
                if self._merge_group(canonical, copies, aside):
                    merged += names
                    merged_canonicals.add(self._layout.relative(canonical))
                else:
                    left_alone += names
            damaged = [
                rel
                for rel in dict.fromkeys(found.truncated + found.corrupt)
                if rel not in merged_canonicals and rel not in found.newer
            ]
            for rel in damaged:
                path = self._layout.records / rel
                aside(path, "repair", move=False)
                self._cache.pop(path, None)
                self._rewrite(path, self._shard(path))
            if batch is not None:
                trash.write_manifest(
                    batch, reason="repair", at=now_iso(self._clock), entries=entries
                )
            self._report = RepairReport(
                truncated=found.truncated,
                corrupt=found.corrupt,
                merged=tuple(merged),
                unmerged=tuple(left_alone),
                newer=found.newer,
            )
            return self._report

    def _merge_group(
        self,
        canonical: Path,
        copies: list[Path],
        aside: Callable[..., None],
    ) -> bool:
        files = ([canonical] if canonical.is_file() else []) + copies
        reads = [read_shard(path) for path in files]
        if any(read.newer_version for read in reads):
            return False  # never merge what this version cannot fully read
        if canonical.is_file() and (reads[0].truncated_tail or reads[0].corrupt_lines):
            # Keep the damaged original, as the repair of a lone file does.
            aside(canonical, "repair", move=False)
        winners: dict[tuple[str, str], Record] = {}
        for read in reads:  # canonical first: it wins a tie
            last_in_file: dict[tuple[str, str], Record] = {}
            for record in read.records:
                last_in_file[(record.kind, record.id)] = record
            for key, record in last_in_file.items():
                current = winners.get(key)
                if current is None or _at_key(record.at) > _at_key(current.at):
                    winners[key] = record
        lines = [encode_line(winners[key]) for key in sorted(winners)]
        write_atomic(canonical, ("\n".join(lines) + "\n").encode("utf-8") if lines else b"")
        self._cache.pop(canonical, None)
        for copy_path in copies:
            aside(copy_path, "sync-conflict", move=True)
        return True

    # -- internals ------------------------------------------------------------------------------

    def _require_writable(self) -> None:
        if self._read_only:
            raise TctError(
                ErrorCode.kb_read_only,
                "the base is open read-only",
                "Another process may hold it, or its files come from a newer version.",
            )

    def _prepare_write(self, kind: str, record_id: str) -> Path:
        self._require_writable()
        check_kind(kind)
        if not valid_record_id(record_id):
            raise TctError(ErrorCode.invalid_argument, f"not a valid record id: {record_id!r}")
        return self._layout.file_for_id(kind, record_id)

    def _files_for(self, kind: str | None) -> list[Path]:
        if kind is None:
            return record_files(self._layout)
        check_kind(kind)
        if kind in SINGLE_FILES:
            path = self._layout.records / SINGLE_FILES[kind]
            return [path] if path.is_file() or path in self._pending else []
        folder = self._layout.records / SHARDED_DIRS[kind]
        names = os.listdir(folder) if folder.is_dir() else []
        paths = {folder / n for n in names if _SHARD_FILE.fullmatch(n)}
        paths |= {path for path in self._pending if path.parent == folder}
        return sorted(paths)

    def _shard(self, path: Path) -> _Shard:
        cached = self._cache.get(path)
        if cached is not None and (path in self._pending or cached.stamp == _stamp(path)):
            return cached
        read = read_shard(path)
        shard = _Shard(_stamp(path), lines=read.lines, newer=read.newer_version)
        for record in read.records:
            shard.records[(record.kind, record.id)] = record
        self._cache[path] = shard
        return shard

    def _apply(self, path: Path, shard: _Shard, record: Record) -> None:
        try:
            line = encode_line(record)
        except (TypeError, ValueError) as exc:
            raise TctError(
                ErrorCode.invalid_argument, f"record data is not JSON-serialisable: {exc}"
            ) from exc
        shard.records[(record.kind, record.id)] = record
        shard.lines += 1
        self._pending.setdefault(path, []).append(line)
        self._touched.add(path)
        if self._depth == 0:
            self.flush()

    def _due(self, shard: _Shard) -> bool:
        return (
            not shard.newer
            and shard.lines >= COMPACT_MIN_LINES
            and shard.lines > 2 * len(shard.records)
        )

    def _compact_if_due(self, path: Path) -> None:
        shard = self._cache.get(path)
        if shard is not None and self._due(shard):
            self._rewrite(path, shard)

    def _rewrite(self, path: Path, shard: _Shard) -> bool:
        """Write one line per record, atomically. Never touch a file with newer-format lines."""
        if shard.newer:
            return False
        ordered = sorted(shard.records.values(), key=lambda r: (r.kind, r.id))
        lines = [encode_line(record) for record in ordered]
        write_atomic(path, ("\n".join(lines) + "\n").encode("utf-8") if lines else b"")
        shard.lines = len(lines)
        shard.stamp = _stamp(path)
        self._touched.add(path)
        return True


def _fsync_dirs(directories: set[Path]) -> None:
    """Best effort: make new files durable on POSIX (a directory cannot be fsynced on Windows)."""
    if os.name == "nt":
        return
    for directory in directories:
        try:
            fd = os.open(directory, os.O_RDONLY)
        except OSError:
            continue
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)


__all__ = [
    "COMPACT_MIN_LINES",
    "Record",
    "RecordKind",
    "RecordStore",
    "RepairReport",
    "ShardRead",
    "conflict_groups",
    "inspect",
    "record_files",
]
