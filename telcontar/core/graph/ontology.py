"""The core ontology (MEC-09): node labels, relation types and the label pairs they may join.

Pure data, shared by the projection and both engines. LadybugDB declares every ``(from, to)``
pair of a relation table up front, so a pair that is not listed here cannot be stored at all.
"""

from __future__ import annotations

GRAPH_SCHEMA = 1
"""Bump when the projection changes shape: a store with another value is rebuilt on the next read."""

DERIVED_PRODUCER = f"tct-graph@{GRAPH_SCHEMA}"

NODE_LABELS: tuple[str, ...] = (
    "Document",
    "Fragment",
    "Folder",
    "Category",
    "Concept",
    "Person",
    "Organisation",
    "Event",
    "KnowledgeUnit",
    "Bundle",
)
"""``Category`` and ``Bundle`` are declared but nothing projects them before Phase 35 / 36."""

# Every node has the same string columns. Lists are canonical JSON text; an empty value is NULL.
NODE_COLUMNS: tuple[str, ...] = (
    "id",
    "name",  # display text: title, prefLabel, person name, event label, KU statement, path
    "alt",  # JSON list: alternative labels or aliases
    "kind",  # Document type, concept type, organisation kind, event kind, KU type
    "date",
    "status",  # proposed | validated | rejected | merged ; Document: present | missing
    "validity",  # KnowledgeUnit only: in_force | replaced | contradicted
    "detail",  # definition, KU rationale, Document path
)

# Relation columns. ``confidence`` is a number, the others are strings; ``evidence`` is JSON text.
EDGE_COLUMNS: tuple[str, ...] = (
    "id",
    "src",
    "dst",
    "role",
    "source",
    "producer",
    "confidence",
    "evidence",
    "valid_from",
    "valid_to",
    "status",
)
EDGE_PROPS = EDGE_COLUMNS[3:]

_DOC_DOC = (("Document", "Document"),)
_ACTORS = ("Person", "Organisation")

REL_TYPES: dict[str, tuple[tuple[str, str], ...]] = {
    "PART_OF": (("Fragment", "Document"),),
    "LOCATED_IN": (("Document", "Folder"),),
    "SUPERSEDES": _DOC_DOC,
    "VERSION_OF": _DOC_DOC,
    "DUPLICATE_OF": _DOC_DOC,
    "COMPLEMENTS": _DOC_DOC,
    "CONTRADICTS": (("Document", "Document"), ("KnowledgeUnit", "KnowledgeUnit")),
    "CLASSIFIED_IN": (("Document", "Category"),),
    "BROADER": (("Category", "Category"), ("Concept", "Concept")),
    "RELATED": (("Concept", "Concept"),),
    "ABOUT": (
        ("Document", "Concept"),
        ("Fragment", "Concept"),
        ("KnowledgeUnit", "Concept"),
    ),
    "AUTHOR_OF": tuple((actor, "Document") for actor in _ACTORS),
    "MENTIONED_IN": tuple(
        (actor, target) for actor in (*_ACTORS, "Concept") for target in ("Document", "Fragment")
    ),
    "MEMBER_OF": (("Person", "Organisation"), ("Document", "Bundle")),
    "INVOLVES": tuple(("Event", actor) for actor in _ACTORS),
    "SOURCED_BY": (("Event", "Fragment"),),
    "EXTRACTED_FROM": (("KnowledgeUnit", "Fragment"),),
    "REPLACES": (("KnowledgeUnit", "KnowledgeUnit"),),
    "DECIDED_BY": tuple(("KnowledgeUnit", actor) for actor in _ACTORS),
    "LEADS": (("Person", "Concept"),),
    "SUPPLIES": (("Organisation", "Concept"),),
}


def allowed(rel_type: str, src: str, dst: str) -> bool:
    return (src, dst) in REL_TYPES.get(rel_type, ())
