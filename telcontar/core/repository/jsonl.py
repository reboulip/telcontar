"""JSONL record files: the line codec, a tolerant reader, and the only ways to write them.

A record line is ``{"v":1,"op":...,"kind":...,"id":...,"at":...,"by":...,"data":{...}}``: fixed key
order, compact separators, UTF-8, ``\\n``. The id lives in the envelope only; a tombstone has no
``data``.

Writes are limited to two shapes, both safe against a crash:

- ``append_lines``: one ``write()`` of complete lines, then a flush. If the file does not end with a
  newline (a torn last line), a leading newline keeps the new data off that fragment.
- ``write_atomic`` / ``atomic_replace``: a temporary file, ``fsync``, ``os.replace``. On Windows an
  antivirus or a sync client can hold a file for a moment, so both retry on ``PermissionError``.

Nothing here deletes a file (see ``tests/core/test_no_delete.py``).
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeVar

SUPPORTED_VERSION = 1
Op = Literal["upsert", "tombstone"]
_OPS: tuple[Op, ...] = ("upsert", "tombstone")
_T = TypeVar("_T")

# Seconds to wait between attempts when Windows reports a sharing violation. Tests set it to ().
RETRY_DELAYS: tuple[float, ...] = (0.01, 0.02, 0.05, 0.1, 0.2)

# A conflict copy is the canonical stem followed by one of these, and ends in ``.jsonl``.
_COPY_SEPARATORS = " -._("


@dataclass(frozen=True)
class Record:
    """One line of a record file."""

    v: int
    op: Op
    kind: str
    id: str
    at: str
    by: str
    data: dict[str, Any] | None = None


@dataclass
class ShardRead:
    """What a tolerant read of one record file found. Reading never writes."""

    path: Path
    records: list[Record] = field(default_factory=list)
    lines: int = 0
    truncated_tail: bool = False
    corrupt_lines: list[int] = field(default_factory=list)
    newer_version: bool = False


def encode_line(record: Record) -> str:
    """The text of a record line, without its newline."""
    envelope: dict[str, Any] = {
        "v": record.v,
        "op": record.op,
        "kind": record.kind,
        "id": record.id,
        "at": record.at,
        "by": record.by,
    }
    if record.op == "upsert":
        envelope["data"] = record.data if record.data is not None else {}
    return json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def decode_line(text: str) -> Record:
    """Parse one line. Raise ``ValueError`` if it is not a well-formed record of this version."""
    raw = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("a record line is a JSON object")
    version, op = raw.get("v"), raw.get("op")
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError("missing version")
    if op not in _OPS:
        raise ValueError(f"unknown op {op!r}")
    for key in ("kind", "id", "at", "by"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise ValueError(f"missing {key}")
    data = raw.get("data")
    if op == "upsert" and not isinstance(data, dict):
        raise ValueError("an upsert needs data")
    return Record(version, op, raw["kind"], raw["id"], raw["at"], raw["by"], data)


def read_shard(path: Path) -> ShardRead:
    """Read a record file. A torn last line, bad middle lines and newer-version lines are reported."""
    result = ShardRead(path)
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return result
    pieces = content.split(b"\n")
    ends_with_newline = content.endswith(b"\n")
    if ends_with_newline or not content:
        pieces.pop()
    for number, piece in enumerate(pieces, start=1):
        if not piece.strip():
            continue
        is_last = number == len(pieces)
        try:
            text = piece.decode("utf-8")
            parsed = json.loads(text)
            if _is_newer(parsed):
                result.newer_version = True
                continue
            record = decode_line(text)
        except (ValueError, UnicodeDecodeError):
            if is_last and not ends_with_newline:
                result.truncated_tail = True
            else:
                result.corrupt_lines.append(number)
            continue
        result.records.append(record)
        result.lines += 1
    return result


def _is_newer(parsed: object) -> bool:
    if not isinstance(parsed, dict):
        return False
    version = parsed.get("v")
    return (
        isinstance(version, int) and not isinstance(version, bool) and version > SUPPORTED_VERSION
    )


def _retry(action: Callable[[], _T]) -> _T:
    for delay in RETRY_DELAYS:
        try:
            return action()
        except PermissionError:
            time.sleep(delay)
    return action()


def append_lines(path: Path, lines: Sequence[str]) -> None:
    """Append complete lines in one ``write()`` and flush. No fsync: ``fsync_file`` does that."""
    if not lines:
        return
    payload = "".join(f"{line}\n" for line in lines).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if _lacks_final_newline(path):
        payload = b"\n" + payload

    def write() -> None:
        with path.open("ab") as handle:
            handle.write(payload)
            handle.flush()

    _retry(write)


def _lacks_final_newline(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                return False
            handle.seek(-1, os.SEEK_END)
            return handle.read(1) != b"\n"
    except FileNotFoundError:
        return False


def fsync_file(path: Path) -> None:
    """Flush a file's data to disk (opens it for append, which Windows needs for ``fsync``)."""
    with path.open("ab") as handle:
        os.fsync(handle.fileno())


def atomic_replace(source: Path, target: Path) -> None:
    """``os.replace`` that retries on a Windows sharing violation."""
    _retry(lambda: os.replace(source, target))


def write_atomic(path: Path, payload: bytes) -> None:
    """Write ``payload`` to ``path`` through ``<name>.tmp``, ``fsync`` and an atomic replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    atomic_replace(temporary, path)


def find_conflict_copies(canonical: Path) -> list[Path]:
    """Sibling files that a sync client made from ``canonical``, sorted by name.

    The name is the canonical stem, then one of `` -._(``, then anything, ending in ``.jsonl``:
    ``3f (conflicted copy).jsonl``, ``3f-PC-NAME.jsonl``, ``3f.sync-conflict-....jsonl``,
    ``3f (1).jsonl``. ``3f2.jsonl`` and ``notes.jsonl`` are different files.
    """
    stem = canonical.stem
    copies = []
    try:
        names = os.listdir(canonical.parent)
    except OSError:
        return []
    for name in names:
        if name == canonical.name or not name.endswith(".jsonl"):
            continue
        rest = name[: -len(".jsonl")]
        if rest.startswith(stem) and len(rest) > len(stem) and rest[len(stem)] in _COPY_SEPARATORS:
            candidate = canonical.parent / name
            if candidate.is_file():
                copies.append(candidate)
    return sorted(copies, key=lambda path: path.name)


_ID_FORBIDDEN = re.compile(r"[\x00-\x1f\x7f]")


def valid_record_id(record_id: object) -> bool:
    """A record id is a non-empty string with no control character (so it fits on one line)."""
    return isinstance(record_id, str) and bool(record_id) and not _ID_FORBIDDEN.search(record_id)
