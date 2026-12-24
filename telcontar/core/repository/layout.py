"""The on-disk layout of a base: where each kind of record lives under ``.tct/``.

``Layout.file_for`` is the one place that maps a record kind (and its shard) to a file, so no
other module builds a records path by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import shard_of

TCT_DIR = ".tct"
LEGACY_DIR = ".organizer"  # the 1.x state folder (tct migrate)
KB_TOML = "kb.toml"
PROFILE_MD = "profile.md"
IGNORE_FILE = ".tctignore"

# Kinds stored in 256 shards: ``records/<dir>/<xx>.jsonl``.
SHARDED_DIRS: dict[str, str] = {
    "doc": "docs",
    "content": "contents",
    "fragment": "fragments",
    "ku": "ku",
}
# Kinds stored in one file each, relative to ``records/``.
SINGLE_FILES: dict[str, str] = {
    "concept": "graph/concepts.jsonl",
    "entity": "graph/entities.jsonl",
    "relation": "graph/relations.jsonl",
    "event": "graph/events.jsonl",
    "contradiction": "graph/contradictions.jsonl",
    "bundle": "bundles.jsonl",
    "capitalisation": "capitalisation.jsonl",
    "placement": "placements.jsonl",
    "sheet": "sheet.jsonl",
    "discovery": "discovery.jsonl",
}
KINDS = frozenset(SHARDED_DIRS) | frozenset(SINGLE_FILES)


def check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise TctError(
            ErrorCode.invalid_argument,
            f"unknown record kind {kind!r}",
            "Known kinds: " + ", ".join(sorted(KINDS)) + ".",
        )
    return kind


def shard_key(kind: str, record_id: str) -> str | None:
    """What a record is sharded by: its id, except a fragment, which follows its content id.

    ``None`` for the kinds that live in a single file.
    """
    check_kind(kind)
    if kind not in SHARDED_DIRS:
        return None
    return record_id.split("#", 1)[0] if kind == "fragment" else record_id


@dataclass(frozen=True)
class Layout:
    """Paths of one base."""

    root: Path

    @property
    def tct(self) -> Path:
        return self.root / TCT_DIR

    @property
    def taxonomy(self) -> Path:
        return self.tct / "taxonomy"

    @property
    def policy(self) -> Path:
        return self.tct / "policy"

    @property
    def kb_toml(self) -> Path:
        return self.tct / KB_TOML

    @property
    def profile_md(self) -> Path:
        return self.tct / PROFILE_MD

    @property
    def records(self) -> Path:
        return self.tct / "records"

    @property
    def journal(self) -> Path:
        return self.tct / "journal"

    @property
    def bin(self) -> Path:
        return self.tct / "bin"

    @property
    def ignore_file(self) -> Path:
        return self.root / IGNORE_FILE

    def file_for(self, kind: str, shard: str | None = None) -> Path:
        """The record file of a kind. A sharded kind needs its two-digit ``shard``."""
        check_kind(kind)
        if kind in SINGLE_FILES:
            return self.records / SINGLE_FILES[kind]
        if shard is None:
            raise TctError(ErrorCode.invalid_argument, f"kind {kind!r} needs a shard")
        return self.records / SHARDED_DIRS[kind] / f"{shard}.jsonl"

    def file_for_id(self, kind: str, record_id: str) -> Path:
        """The record file that holds (or will hold) ``record_id``."""
        key = shard_key(kind, record_id)
        return self.file_for(kind, None if key is None else shard_of(key))

    def relative(self, path: Path) -> str:
        """``docs/3f.jsonl``-style name of a record file, relative to ``records/``."""
        return path.relative_to(self.records).as_posix()
