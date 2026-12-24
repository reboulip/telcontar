"""Concepts and entities over the records: who may merge what, effective aliases, the glossary.

Reads records only, so it works on a read-only base and without a graph engine.
"""

from __future__ import annotations

from typing import Any

from telcontar.core.graph.fold import fold
from telcontar.core.repository.store import RecordStore

MERGE_MIN_CONFIDENCE = 0.8
# The user's word, relayed from the chat (AL10), counts too: a headless run cannot undo it.
PERSON = ("user", "elicitation", "chat")
_MAX_HOPS = 16


def set_by_person(data: dict[str, Any] | None) -> bool:
    return (
        data is not None and data.get("status") == "validated" and data.get("status_by") in PERSON
    )


def merge_needs_person(loser: dict[str, Any], target: dict[str, Any], confidence: float) -> bool:
    """A model merges alone only when sure, and never over what a person validated."""
    return confidence < MERGE_MIN_CONFIDENCE or set_by_person(loser) or set_by_person(target)


def unmerge_needs_person(loser: dict[str, Any]) -> bool:
    return loser.get("merged_by") in PERSON


def root_id(records: RecordStore, kind: str, record_id: str) -> str:
    for _ in range(_MAX_HOPS):
        data = records.get(kind, record_id)
        target = data.get("merged_into") if data else None
        if not isinstance(target, str) or target == record_id:
            break
        record_id = target
    return record_id


def _names(kind: str, data: dict[str, Any]) -> list[str]:
    own = data.get("pref_label" if kind == "concept" else "name")
    extra = data.get("alt_labels" if kind == "concept" else "aliases") or []
    return [n for n in (own, *extra) if isinstance(n, str) and n]


def merged_into_root(records: RecordStore, kind: str) -> dict[str, list[str]]:
    """Root id -> ids merged into it, directly or through other merges."""
    children: dict[str, list[str]] = {}
    for record_id, data in records.live(kind):
        if data.get("merged_into"):
            children.setdefault(root_id(records, kind, record_id), []).append(record_id)
    return children


def effective_aliases(
    records: RecordStore, kind: str, root: str, children: dict[str, list[str]]
) -> list[str]:
    """The root's own aliases, then the names of what was merged into it. Folded duplicates and the
    preferred label itself are left out."""
    own = _names(kind, records.get(kind, root) or {})
    seen = {fold(own[0])} if own else set()
    names = own[1:]
    for child in sorted(children.get(root, [])):
        names += _names(kind, records.get(kind, child) or {})
    out: list[str] = []
    for name in names:
        if (key := fold(name)) not in seen:
            seen.add(key)
            out.append(name)
    return out


def glossary(records: RecordStore) -> list[dict[str, Any]]:
    """Validated root concepts, sorted by folded label, with their effective aliases."""
    children = merged_into_root(records, "concept")
    rows: list[dict[str, Any]] = []
    for record_id, data in records.live("concept"):
        if data.get("status") != "validated" or data.get("merged_into"):
            continue
        rows.append(
            {
                "id": record_id,
                "pref_label": data.get("pref_label") or "",
                "alt_labels": effective_aliases(records, "concept", record_id, children),
                "definition": data.get("definition"),
                "concept_type": data.get("concept_type"),
            }
        )
    rows.sort(key=lambda r: (fold(r["pref_label"]), r["id"]))
    return rows
