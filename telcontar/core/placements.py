"""Placements: the category of each document, and the gaps between the plan and the disk.

One ``placement`` record per document (the id is the ``doc_id``); the last write wins. A model
never replaces a placement a person confirmed or a plan applied.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from posixpath import dirname
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.plans.model import ARCHIVE_DIR
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.collisions import collision_key
from telcontar.core.taxonomy import Taxonomy

Stage = Literal["rules", "neighbours", "classifier", "llm", "human"]
PlacementStatus = Literal["proposed", "validated", "applied"]
CONFIRMED = ("validated", "applied")


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fragment: str
    quote: str = Field(max_length=500)


class Placement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str
    category: str
    confidence: float = Field(ge=0, le=1)
    stage: Stage
    producer: str
    status: PlacementStatus = "proposed"
    evidence: list[Evidence] = Field(default_factory=list, max_length=5)


class Dropped(BaseModel):
    doc: str
    reason: Literal["unknown_doc", "unknown_category", "confirmed", "unknown_value", "changed"]


class Saved(BaseModel):
    written: int = 0
    unchanged: int = 0
    dropped: list[Dropped] = Field(default_factory=list)


class CategoryCount(BaseModel):
    id: str
    path: str
    placed: int = 0
    in_place: int = 0
    folder_exists: bool = False


class Summary(BaseModel):
    documents: int = 0
    placed: int = 0
    in_place: int = 0
    misplaced: int = 0
    unplaced: int = 0
    outside: int = 0
    by_category: list[CategoryCount] = Field(default_factory=list)


class Gap(BaseModel):
    doc_id: str
    path: str
    category: str | None
    """The category the document is recorded in."""
    expected: str | None
    """The folder that category asks for."""
    kind: Literal["misplaced", "unplaced", "outside", "unknown_category", "not_applied"]


def live_paths(kb: KnowledgeBase) -> dict[str, str]:
    """``{doc_id: path}`` of the documents on disk at the latest scan."""
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
    return {
        row["doc_id"]: row["path"]
        for row in rows
        if row["missing_since"] is None and not row["ignored"]
    }


def save_placements(
    kb: KnowledgeBase,
    taxonomy: Taxonomy,
    items: Sequence[Placement],
    *,
    by: str,
    at: str,
    person: bool,
) -> Saved:
    """Store placements. ``person``: a person answers for them (the caller checked it); without
    one, a confirmed placement stays and a ``human`` or confirmed status is refused."""
    saved = Saved()
    live = live_paths(kb)
    known = {c.id for c in taxonomy.categories}
    for item in items:
        doc_id = item.doc.upper()
        if doc_id not in live:
            saved.dropped.append(Dropped(doc=item.doc, reason="unknown_doc"))
            continue
        if item.category not in known:
            saved.dropped.append(Dropped(doc=doc_id, reason="unknown_category"))
            continue
        before = kb.records.get("placement", doc_id)
        raises = item.stage == "human" or item.status in CONFIRMED
        confirmed = before is not None and status_of(before) in CONFIRMED
        if not person and (raises or confirmed):
            saved.dropped.append(Dropped(doc=doc_id, reason="confirmed"))
            continue
        data = item.model_dump(mode="json", exclude={"doc"})
        data["taxonomy_version"] = taxonomy.version
        if before is not None and all(before.get(k) == v for k, v in data.items()):
            saved.unchanged += 1
            continue
        kb.records.upsert("placement", doc_id, {**data, "by": by, "at": at})
        saved.written += 1
    if saved.written:
        kb.records.flush()
    return saved


def status_of(data: dict[str, Any]) -> str:
    """A record of a plan made before the taxonomy (``category`` and ``by``) was applied."""
    return str(data.get("status") or "applied")


def location_of(path: str, folders: dict[str, str]) -> str | None:
    """The category of the deepest category folder that holds ``path``. ``folders`` maps the
    collision key of each category folder to its id."""
    folder = collision_key(dirname(path))
    while folder:
        if (found := folders.get(folder)) is not None:
            return found
        folder = dirname(folder)
    return None


def folders_on_disk(kb: KnowledgeBase, taxonomy: Taxonomy) -> dict[str, str]:
    """``{category id: folder}`` with the spelling of the directories already there: the category
    folder ``communication`` files into an existing ``Communication``, on every OS."""
    out = {}
    for cid, folder in taxonomy.paths().items():
        built = kb.root
        for part in folder.split("/"):
            key = collision_key(part)
            try:
                entries = list(os.scandir(built))
            except OSError:
                entries = []  # not made yet
            built /= next(
                (e.name for e in entries if e.is_dir() and collision_key(e.name) == key), part
            )
        out[cid] = built.relative_to(kb.root).as_posix()
    return out


def archived(path: str) -> bool:
    """In the archive folder: nothing left to file or value. Any casing: the disk may keep it."""
    return path.casefold().startswith(f"{ARCHIVE_DIR}/")


def in_archive(path: str) -> bool:
    """Whether a folder of the path is an archive (``_archive``, ``Archives``...): its old
    documents are where they belong."""
    return any(
        part.casefold() == "_archive" or part.casefold().startswith("archiv")
        for part in path.split("/")[:-1]
    )


def filed_paths(kb: KnowledgeBase) -> dict[str, str]:
    """:func:`live_paths` without the archived documents."""
    return {doc_id: path for doc_id, path in live_paths(kb).items() if not archived(path)}


def folder_keys(taxonomy: Taxonomy) -> dict[str, str]:
    return {collision_key(path): cid for cid, path in taxonomy.paths().items()}


def _rows(kb: KnowledgeBase, taxonomy: Taxonomy) -> list[tuple[str, str, str | None, str | None]]:
    """``(doc_id, path, recorded category, gap kind)`` of every live document."""
    paths = {cid: collision_key(path) for cid, path in taxonomy.paths().items()}
    by_folder = folder_keys(taxonomy)
    records = dict(kb.records.live("placement"))
    rows = []
    for doc_id, path in sorted(filed_paths(kb).items(), key=lambda item: item[1]):
        location = location_of(path, by_folder)
        record = records.get(doc_id)
        category = record.get("category") if record else None
        kind: str | None
        if category is None:
            kind = "outside" if location is None else "unplaced"
        elif category not in paths:
            kind = "unknown_category"
        elif taxonomy.physical:
            kind = None if location == category else "misplaced"
        else:
            kind = None if record and status_of(record) == "applied" else "not_applied"
        rows.append((doc_id, path, category, kind))
    return rows


def gaps(kb: KnowledgeBase, taxonomy: Taxonomy, limit: int) -> tuple[list[Gap], bool]:
    expected = taxonomy.paths()
    found = [
        Gap.model_validate(
            {
                "doc_id": doc_id,
                "path": path,
                "category": category,
                "expected": expected.get(category) if category else None,
                "kind": kind,
            }
        )
        for doc_id, path, category, kind in _rows(kb, taxonomy)
        if kind is not None
    ]
    return found[:limit], len(found) > limit


def summary(kb: KnowledgeBase, taxonomy: Taxonomy) -> Summary:
    on_disk = folders_on_disk(kb, taxonomy)
    counts = {
        cid: CategoryCount(id=cid, path=path, folder_exists=(kb.root / on_disk[cid]).is_dir())
        for cid, path in taxonomy.paths().items()
    }
    total = Summary(by_category=list(counts.values()))
    for _, _, category, kind in _rows(kb, taxonomy):
        total.documents += 1
        if kind == "misplaced":
            total.misplaced += 1
        elif kind == "unplaced":
            total.unplaced += 1
        elif kind == "outside":
            total.outside += 1
        if category in counts:
            total.placed += 1
            counts[category].placed += 1
            if kind is None:
                total.in_place += 1
                counts[category].in_place += 1
    return total
