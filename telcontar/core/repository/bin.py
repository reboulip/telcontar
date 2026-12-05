"""The trash folder ``.tct/bin/<batch>/``: where anything that must go aside is put.

Telcontar never deletes. A repair copies the damaged file here first; a merged sync-conflict
copy is moved here. Each batch has a ULID name, the original relative path below it, and a
``manifest.json`` (original paths, ``content_ids``, ``plan_id`` = null, ``at``, ``reason``).
A name that is already taken gets a numbered suffix: nothing here is ever overwritten.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from telcontar.core.repository.jsonl import atomic_replace, write_atomic
from telcontar.core.repository.layout import Layout
from telcontar.core.safety.collisions import free_path


def new_batch(layout: Layout, new_id: Callable[[], str]) -> Path:
    """Create a fresh batch folder ``.tct/bin/<id>/``."""
    batch = layout.bin / new_id()
    batch.mkdir(parents=True, exist_ok=False)
    return batch


def set_aside(batch: Path, source: Path, rel: str, *, move: bool) -> Path:
    """Put ``source`` into the batch under ``rel``: a copy for a repair, a move for a merged copy."""
    destination = free_path(batch / rel)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if move:
        atomic_replace(source, destination)
    else:
        shutil.copy2(source, destination)
    return destination


def write_manifest(
    batch: Path, *, reason: str, at: str, entries: list[dict[str, Any]], plan_id: str | None = None
) -> None:
    """Write ``manifest.json`` for a batch (atomically; one manifest per batch)."""
    manifest = {"plan_id": plan_id, "at": at, "reason": reason, "entries": entries}
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    write_atomic(batch / "manifest.json", text.encode("utf-8"))
