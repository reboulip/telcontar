"""What is still current: documents and knowledge units that nothing replaced.

Read from the records, not from the graph engine, so a question never waits for a graph rebuild and a
read-only base answers the same way. The rule is the one of the graph (``projection.py``):

* a document is superseded when a ``SUPERSEDES`` relation points from a newer document to it, still
  open (no ``valid_to``) and not rejected. ``superseded_by`` is the newest document of the chain;
* a unit is not current when its validity is not ``in_force`` (it was replaced, or it is in an open
  contradiction). ``replaced_by`` names what replaced it.

shortcut: a relation whose end is a content id (migrated 1.x relations) is ignored here; the
documents of the 2.x scan name their versions by document id.
"""

from __future__ import annotations

from typing import Any

from telcontar.core.repository.store import RecordStore


def _open(data: dict[str, Any]) -> bool:
    return not data.get("valid_to") and data.get("status") != "rejected"


def superseded_by(records: RecordStore) -> dict[str, str]:
    """``{doc_id: newest successor}`` for every superseded document."""
    newer_of: dict[str, list[str]] = {}
    for _, data in records.live("relation"):
        if data.get("type") != "SUPERSEDES" or not _open(data):
            continue
        old, new = data.get("to"), data.get("from")
        if isinstance(old, str) and isinstance(new, str):
            newer_of.setdefault(old, []).append(new)
    out = {}
    for doc_id in newer_of:
        current, seen = doc_id, {doc_id}
        while newer_of.get(current):
            current = sorted(newer_of[current])[-1]  # several successors: the last id, stable
            if current in seen:
                break  # a cycle in the records: stop where we are
            seen.add(current)
        if current != doc_id:
            out[doc_id] = current
    return out


def ku_state(data: dict[str, Any]) -> tuple[str, str | None]:
    """``(validity, replaced_by)`` of a unit record."""
    replacer = data.get("replaced_by")
    validity = data.get("validity") or ("replaced" if replacer else "in_force")
    return str(validity), replacer if isinstance(replacer, str) else None
