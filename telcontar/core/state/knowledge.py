"""Knowledge level, reliability and staleness of documents (MEC-05, ADR-33).

Pure functions over the rows of the ``fields`` table (``StateDB.field_rows``), so a status over
thousands of documents is one query. A *row* is a mapping with ``source``, ``confidence``, ``at``,
``value_json`` and ``basis_json``. Nothing here is stored: levels, scores and stale flags are derived
on every read from the rows and the profile.

This module is not imported by ``telcontar.core.state`` (it needs the profile package).
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import BaseModel

from telcontar.core.clock import parse_iso
from telcontar.core.profiles import Profile
from telcontar.core.provenance import DEFAULT_WEIGHTS, Basis, FieldSource
from telcontar.core.state.status import LEVELS, Level

Row = Mapping[str, Any]

SOURCE_LEVEL: Mapping[FieldSource, Level] = {
    FieldSource.filename: "L1",
    FieldSource.path: "L1",
    FieldSource.embedded: "L1",
    FieldSource.excerpt: "L2",
    FieldSource.local_classifier: "L2",
    FieldSource.fulltext: "L3",
    FieldSource.local_llm: "L3",
    FieldSource.human: "L4",
    FieldSource.migrated_1x: "L2",
}
"""The level a source gives to a document (a migrated 1.x value is a model's reading of an excerpt)."""

STALE_REASONS = ("content", "profile", "taxonomy", "prompt", "profile_mismatch")


def merged_field_rows(
    doc_rows: Mapping[str, Row], content_rows: Mapping[str, Row]
) -> dict[str, Row]:
    """The row a reader sees for each field. Same rule as ``documents.merged_fields``: the
    strongest source wins, a tie goes to the newest ``at``, then to the content record."""
    merged: dict[str, Row] = {}
    for rows in (doc_rows, content_rows):
        for name, candidate in rows.items():
            best = merged.get(name)
            if best is None or _ranks_at_least(candidate, best):
                merged[name] = candidate
    return merged


def _ranks_at_least(candidate: Row, best: Row) -> bool:
    mine, theirs = _weight(candidate), _weight(best)
    if mine != theirs:
        return mine > theirs
    return parse_iso(candidate["at"]) >= parse_iso(best["at"])


def _weight(row: Row, weights: Mapping[FieldSource, float] = DEFAULT_WEIGHTS) -> float:
    return weights[FieldSource(row["source"])]


DEPTH_SOURCE: Mapping[Level, FieldSource] = {
    "L2": FieldSource.excerpt,
    "L3": FieldSource.fulltext,
}
"""The source an analysis at each depth writes (``excerpt`` at ``L2``, ``fulltext`` at ``L3``)."""


def row_level(row: Row) -> Level:
    """The level a value stands for: its source's level, raised to each analysis depth whose
    reading could not replace it (MEC-05: an embedded title, 0.8, outranks an excerpt reading, 0.7,
    so it counts as ``L2``). The worklist asks again for a field only below this level."""
    source = FieldSource(row["source"])
    level = SOURCE_LEVEL[source]
    for depth, written in DEPTH_SOURCE.items():
        if DEFAULT_WEIGHTS[source] >= DEFAULT_WEIGHTS[written]:
            level = max(level, depth, key=LEVELS.index)
    return level


def doc_level(floor: Level, required: Iterable[str], merged: Mapping[str, Row]) -> Level:
    """The level of a document: its ``floor`` (the pre-qualification level), raised to the weakest
    ``row_level`` among the required fields once every one of them has a value. A missing required
    field, or a profile with none, leaves the floor. A stale value still counts."""
    sources = []
    for name in required:
        row = merged.get(name)
        if row is None:
            return floor
        sources.append(row_level(row))
    if not sources:
        return floor
    return max(floor, min(sources, key=LEVELS.index), key=LEVELS.index)


# -- staleness -----------------------------------------------------------------------------------


def current_basis(profile: Profile, name: str, content_id: str) -> Basis:
    """The basis a value of field ``name`` would get now. Taxonomy and prompt versions do not exist
    yet (Phases 34 and 36), so they are ``None``."""
    return Basis(content_id=content_id, profile_version=profile.field_version(name))


def stale_reasons(profile: Profile, name: str, row: Row, content_id: str) -> list[str]:
    """Why a stored value is out of date, in ``STALE_REASONS`` order (empty: it is current).

    A value whose ``profile_version`` is ``None`` came from a producer that does not use the
    profile (the pre-qualification): it is never stale for the profile. Besides the basis, a
    ``type`` value that the profile does not list is a ``profile_mismatch``.
    """
    old = Basis.model_validate_json(row["basis_json"])
    now = current_basis(profile, name, content_id)
    reasons = []
    if old.content_id != now.content_id:
        reasons.append("content")
    if old.profile_version is not None and old.profile_version != now.profile_version:
        reasons.append("profile")
    if old.taxonomy_version != now.taxonomy_version:
        reasons.append("taxonomy")
    if old.prompt_version != now.prompt_version:
        reasons.append("prompt")
    if name == "type" and json.loads(row["value_json"]) not in profile.document_type_ids():
        reasons.append("profile_mismatch")
    return reasons


# -- reliability ---------------------------------------------------------------------------------


def field_score(row: Row, weights: Mapping[FieldSource, float]) -> float:
    """``r(d, f)``: the weight of the value's source times its confidence."""
    return weights[FieldSource(row["source"])] * float(row["confidence"])


def aggregate(items: Iterable[tuple[float, float]]) -> float | None:
    """Weighted mean of ``(importance, score)`` pairs; ``None`` when the importances sum to 0."""
    total = weight = 0.0
    for importance, score in items:
        total += importance * score
        weight += importance
    return round(total / weight, 4) if weight else None


class Bucket(BaseModel):
    """The reliability of one group of documents (a type, or a folder)."""

    key: str | None
    value: float | None
    documents: int
    units: int = 0
    """The knowledge units of these documents, the rejected ones left out (folders only)."""


class Reliability(BaseModel):
    """Reliability of a set of documents, each value a fraction in 0..1 (``None``: nothing to
    measure). ``by_type`` is sorted by type (no type last), ``by_folder`` by path; a folder counts
    every document below it. ``at_root`` is the documents in no folder (``None``: there are none)."""

    base: float | None
    by_field: dict[str, float | None]
    by_type: list[Bucket]
    by_folder: list[Bucket]
    at_root: Bucket | None = None


def reliability(
    profile: Profile,
    documents: Iterable[tuple[str, Mapping[str, Row]]],
    units: Mapping[str, int] | None = None,
) -> Reliability:
    """Score documents given as ``(path, merged rows)``; ``units`` counts the knowledge units of
    each path.

    Only the fields the profile declares count. A required field with no value scores 0 and still
    counts in the denominator; a missing optional field counts for nothing.
    """
    weights = profile.weights()
    declared = profile.doc.fields
    everything: list[tuple[float, float]] = []
    per_field: dict[str, list[tuple[float, float]]] = {name: [] for name in declared}
    per_type: dict[str | None, list[tuple[float, float]]] = defaultdict(list)
    per_type_docs: dict[str | None, int] = defaultdict(int)
    per_folder: dict[str, list[tuple[float, float]]] = defaultdict(list)
    per_folder_docs: dict[str, int] = defaultdict(int)
    per_folder_units: dict[str, int] = defaultdict(int)
    at_root: list[tuple[float, float]] = []
    at_root_docs = at_root_units = 0
    for path, merged in documents:
        scores = []
        for name, definition in declared.items():
            row = merged.get(name)
            if row is None and not definition.required:
                continue
            item = (
                float(profile.importance(name)),
                0.0 if row is None else field_score(row, weights),
            )
            scores.append(item)
            per_field[name].append(item)
        everything += scores
        kind = _text(merged.get("type"))
        per_type[kind] += scores
        per_type_docs[kind] += 1
        known = (units or {}).get(path, 0)
        parts = path.split("/")[:-1]
        if not parts:
            at_root += scores
            at_root_docs += 1
            at_root_units += known
        for end in range(1, len(parts) + 1):
            folder = "/".join(parts[:end])
            per_folder[folder] += scores
            per_folder_docs[folder] += 1
            per_folder_units[folder] += known
    return Reliability(
        base=aggregate(everything),
        by_field={name: aggregate(items) for name, items in per_field.items()},
        by_type=[
            Bucket(key=kind, value=aggregate(per_type[kind]), documents=per_type_docs[kind])
            for kind in sorted(per_type, key=lambda k: (k is None, k or ""))
        ],
        by_folder=[
            Bucket(
                key=folder,
                value=aggregate(per_folder[folder]),
                documents=per_folder_docs[folder],
                units=per_folder_units[folder],
            )
            for folder in sorted(per_folder)
        ],
        at_root=Bucket(
            key=".", value=aggregate(at_root), documents=at_root_docs, units=at_root_units
        )
        if at_root_docs
        else None,
    )


def _text(row: Row | None) -> str | None:
    value = None if row is None else json.loads(row["value_json"])
    return value if isinstance(value, str) else None
