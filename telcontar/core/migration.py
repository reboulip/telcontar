"""Reading a 1.x ``.organizer/`` folder (``specs/migration-1x.md``): pure, no writes, no ``server``.

``read_organizer`` parses what 1.x left and reports what it could not read (it never stops at the
first bad file). The importer (``telcontar.core.commands.migrate``) turns the result into 2.x
records. 1.x stored absolute paths; ``rebase`` turns one into a base-relative POSIX path.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

WINDOWS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


@dataclass(frozen=True)
class LegacyDoc:
    """One entry of 1.x ``registry.json`` (the registry is keyed by checksum)."""

    checksum: str
    path: str
    title: str
    type: str
    summary: str
    provenance: str
    date: str
    entities: tuple[tuple[str, str, str], ...]  # (name, role, kind)
    attributes: Mapping[str, Any]
    status: str
    first_seen: str
    last_analyzed: str


@dataclass
class Legacy:
    """Everything read from a ``.organizer/`` folder."""

    documents: list[LegacyDoc] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    archive: list[dict[str, Any]] = field(default_factory=list)
    journal: list[dict[str, Any]] = field(default_factory=list)
    memory: str | None = None
    target: str | None = None  # the folder 1.x organised, from the root manifest.json
    problems: list[str] = field(default_factory=list)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _json_lines(path: Path, problems: list[str]) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    found = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{path.name}: unreadable ({exc.__class__.__name__})")
        return []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            problems.append(f"{path.name}: line {number} is not JSON")
            continue
        if isinstance(item, dict):
            found.append(item)
        else:
            problems.append(f"{path.name}: line {number} is not an object")
    return found


def _document(key: str, raw: Any) -> LegacyDoc | None:
    if not isinstance(raw, dict) or not _text(raw.get("path")):
        return None
    entities = []
    for entity in raw.get("entities") or []:
        if isinstance(entity, dict) and _text(entity.get("name")).strip():
            entities.append(
                (
                    _text(entity["name"]).strip(),
                    _text(entity.get("role")) or "mentioned",
                    _text(entity.get("kind")) or "person",
                )
            )
    attributes = raw.get("attributes")
    return LegacyDoc(
        checksum=(_text(raw.get("checksum")) or key).lower(),
        path=_text(raw["path"]),
        title=_text(raw.get("title")),
        type=_text(raw.get("type")),
        summary=_text(raw.get("summary")),
        provenance=_text(raw.get("provenance")),
        date=_text(raw.get("date")),
        entities=tuple(entities),
        attributes=attributes if isinstance(attributes, dict) else {},
        status=_text(raw.get("status")) or "active",
        first_seen=_text(raw.get("first_seen")),
        last_analyzed=_text(raw.get("last_analyzed")),
    )


def read_organizer(organizer: Path) -> Legacy:
    """Parse ``organizer`` (a ``.organizer`` folder). A file that cannot be read is reported in
    ``problems`` and the rest is still read."""
    legacy = Legacy()
    registry = organizer / "registry.json"
    if registry.is_file():
        try:
            data = json.loads(registry.read_text(encoding="utf-8"))
            entries = data["documents"]
            if not isinstance(entries, dict):
                raise TypeError
        except (OSError, ValueError, KeyError, TypeError):
            legacy.problems.append("registry.json: unreadable or without a documents table")
            entries = {}
        for key, raw in entries.items():
            document = _document(str(key), raw)
            if document is None:
                legacy.problems.append(f"registry.json: entry {str(key)[:12]} has no path")
            elif not re.fullmatch(r"[0-9a-f]{64}", document.checksum):
                legacy.problems.append(f"registry.json: entry {str(key)[:12]} has a bad checksum")
            else:
                legacy.documents.append(document)
    else:
        legacy.problems.append("registry.json is missing")
    legacy.events = _json_lines(organizer / "events.jsonl", legacy.problems)
    legacy.archive = _json_lines(organizer / "archive.jsonl", legacy.problems)
    legacy.journal = _json_lines(organizer / "journal.jsonl", legacy.problems)
    memory = organizer / "memory.md"
    if memory.is_file():
        try:
            legacy.memory = memory.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            legacy.problems.append("memory.md: unreadable")
    manifest = organizer.parent / "manifest.json"
    if manifest.is_file():
        try:
            target = json.loads(manifest.read_text(encoding="utf-8")).get("target")
            legacy.target = target if isinstance(target, str) and target else None
        except (OSError, ValueError, AttributeError):
            pass  # only a hint for the old root: the common-prefix rule takes over
    return legacy


# -- paths ---------------------------------------------------------------------------------------


def split_path(path: str) -> tuple[bool, tuple[str, ...]]:
    """``(windows_style, parts)``: ``/`` and ``\\`` both separate a Windows path, whose parts are
    compared without case. A POSIX path keeps its case."""
    windows = bool(WINDOWS_PATH.match(path))
    parts = re.split(r"[\\/]+", path) if windows else path.split("/")
    return windows, tuple(part for part in parts if part)


def _same(left: str, right: str, windows: bool) -> bool:
    return left.casefold() == right.casefold() if windows else left == right


def old_root(paths: Iterable[str], target: str | None, base_name: str) -> tuple[str, ...] | None:
    """The folder 1.x organised, as path parts: the manifest ``target`` when at least half of the
    paths are under it, else the longest folder prefix shared by all the paths (cut after the last part that
    carries the base's own folder name, as the folder may have been renamed since).

    *Shortcut:* if every document sits below one sub-folder and nothing carries the base name,
    the prefix is too deep and those paths cannot be rebased: they are reported as problems.
    """
    parsed = [split_path(path) for path in paths]
    if not parsed:
        return None
    if target is not None:
        windows, parts = split_path(target)
        below = sum(
            1
            for w, p in parsed
            if w == windows
            and len(p) > len(parts)
            and all(_same(a, b, w) for a, b in zip(p, parts))
        )
        if below * 2 >= len(parsed):  # a few strangers are reported later, not a reason to guess
            return parts
    common = list(parsed[0][1][:-1])
    for _, parts in parsed[1:]:
        shared = 0
        while shared < min(len(common), len(parts) - 1) and common[shared] == parts[shared]:
            shared += 1
        common = common[:shared]
    for index in range(len(common) - 1, -1, -1):
        if _same(common[index], base_name, parsed[0][0]):
            return tuple(common[: index + 1])
    return tuple(common) or None


def rebase(path: str, root: tuple[str, ...]) -> str | None:
    """``path`` relative to ``root`` (POSIX), or ``None`` if it is not below it."""
    windows, parts = split_path(path)
    if len(parts) <= len(root) or not all(_same(a, b, windows) for a, b in zip(parts, root)):
        return None
    return "/".join(parts[len(root) :])
