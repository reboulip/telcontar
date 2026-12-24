"""Helpers for document tests: content ids, field values, and repositories over a real store."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from telcontar.core.documents import ContentRepository, DocumentRepository
from telcontar.core.provenance import Basis, Evidence, FieldSource, FieldValue
from telcontar.core.repository.layout import Layout
from telcontar.core.repository.store import RecordStore
from tests.support.clock import FakeClock
from tests.support.repository import counter_ids, make_store

SCAN_1 = "01JSCAN000000000000000001A"
SCAN_2 = "01JSCAN000000000000000002B"
SCAN_3 = "01JSCAN000000000000000003C"


def content_id(seed: int | str) -> str:
    """A valid content id for a test: the SHA-256 of the seed."""
    return "sha256:" + hashlib.sha256(str(seed).encode()).hexdigest()


def field(
    value: Any = "x",
    source: FieldSource | str = FieldSource.fulltext,
    *,
    content: str | None = None,
    confidence: float | None = None,
    producer: str = "test@1",
    at: str = "2026-12-05T09:00:00.000Z",
    evidence: list[Evidence] | None = None,
    **basis: Any,
) -> FieldValue:
    """A field value. A human value gets confidence 1.0; any other defaults to 0.9."""
    kind = FieldSource(source)
    if confidence is None:
        confidence = 1.0 if kind is FieldSource.human else 0.9
    return FieldValue(
        value=value,
        source=kind,
        confidence=confidence,
        evidence=evidence or [],
        basis=Basis(content_id=content or content_id("default"), **basis),
        producer=producer,
        at=at,
    )


@dataclass
class Repos:
    store: RecordStore
    layout: Layout
    clock: FakeClock
    docs: DocumentRepository
    contents: ContentRepository

    def lines(self, kind: str, record_id: str) -> list[str]:
        """The lines of the file that holds a record (empty if it does not exist yet)."""
        path = self.layout.file_for_id(kind, record_id)
        if not path.exists():
            return []
        return [piece for piece in path.read_text(encoding="utf-8").split("\n") if piece]


def make_repos(root: Path, *, clock: FakeClock | None = None) -> Repos:
    """Repositories over a real ``RecordStore`` in ``root/.tct`` (``root`` is the base root)."""
    store, layout, fake = make_store(root, clock=clock)
    return Repos(
        store,
        layout,
        fake,
        DocumentRepository(store, clock=fake, new_id=counter_ids().new),
        ContentRepository(store, clock=fake),
    )
