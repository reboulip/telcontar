"""Records to graph rows. Pure: no engine, no file. The rebuild and the incremental path both call
the same functions, so a graph kept up to date by writes equals a rebuilt one (ADR-35).

Row shapes are dicts keyed by ``NODE_COLUMNS`` / ``EDGE_COLUMNS``; an empty value is ``None``,
never ``""``. Lists are canonical JSON text. Derived relations carry ``producer = tct-graph@N``,
confidence 1.0 and status ``validated``.
"""

from __future__ import annotations

import json
import posixpath
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from telcontar.core.documents import ContentRecord, DocumentRecord, merged_fields
from telcontar.core.graph.ontology import (
    DERIVED_PRODUCER,
    EDGE_COLUMNS,
    NODE_COLUMNS,
    REL_TYPES,
    allowed,
)
from telcontar.core.repository.store import RecordStore

NODE_KINDS = ("concept", "entity", "event", "ku")
"""Record kinds that give one node each and can change through ``graph_upsert``."""
RELATION_KINDS = ("relation", "contradiction")

RelKey = tuple[str, str, str]  # (relation type, source label, target label)
Row = dict[str, Any]
_MIGRATED = "migrated_1x"
_MAX_HOPS = 16


@dataclass
class Projection:
    nodes: dict[str, list[Row]] = field(default_factory=dict)
    rels: dict[RelKey, list[Row]] = field(default_factory=dict)
    skipped: int = 0
    """Records that gave no row: unknown type, dangling endpoint, a pair the ontology forbids."""

    def add_node(self, label: str, row: Row) -> None:
        self.nodes.setdefault(label, []).append(row)

    def add_rel(self, key: RelKey, row: Row) -> None:
        self.rels.setdefault(key, []).append(row)

    def counts(self) -> tuple[int, int]:
        return (
            sum(len(rows) for rows in self.nodes.values()),
            sum(len(rows) for rows in self.rels.values()),
        )


# -- small helpers -------------------------------------------------------------------------------


def _text(value: Any) -> str | None:
    """A non-empty string, else ``None``."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _json(value: Any) -> str | None:
    """Canonical JSON text of a non-empty list or object, else ``None``."""
    if not value:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _node(**values: Any) -> Row:
    row: Row = dict.fromkeys(NODE_COLUMNS)
    row.update(values)
    return row


def _field_text(fields: dict[str, Any], name: str) -> str | None:
    found = fields.get(name)
    return _text(found.value) if found is not None and isinstance(found.value, str) else None


# -- the records the graph does not own: documents, fragments, folders ---------------------------


def folder_of(path: str) -> str:
    """The base-relative POSIX folder of a path (``"."`` at the root)."""
    return posixpath.dirname(path.replace("\\", "/")) or "."


def _document_row(doc_id: str, doc: DocumentRecord, content: ContentRecord | None) -> Row:
    fields = merged_fields(doc, content)
    path = doc.path.replace("\\", "/")
    return _node(
        id=doc_id,
        name=_field_text(fields, "title") or posixpath.basename(path) or doc_id,
        kind=_field_text(fields, "type"),
        date=_field_text(fields, "date"),
        status="missing" if doc.missing is not None else "present",
        detail=path,
    )


def _derived(rel_type: str, rel_id: str, src: str, dst: str, **extra: Any) -> Row:
    row: Row = dict.fromkeys(EDGE_COLUMNS)
    row.update(
        id=rel_id,
        src=src,
        dst=dst,
        producer=DERIVED_PRODUCER,
        confidence=1.0,
        status="validated",
    )
    row.update(extra)
    return row


def _document_projection(records: RecordStore, out: Projection) -> None:
    contents: dict[str, ContentRecord] = {}
    for content_id, data in records.live("content"):
        try:
            contents[content_id] = ContentRecord.model_validate(data)
        except ValidationError:
            out.skipped += 1
    current: dict[str, list[str]] = {}  # content id -> documents that are present
    folders: set[str] = set()
    for doc_id, data in records.live("doc"):
        try:
            doc = DocumentRecord.model_validate(data)
        except ValidationError:
            out.skipped += 1
            continue
        out.add_node("Document", _document_row(doc_id, doc, contents.get(doc.content_id)))
        if doc.missing is None:
            current.setdefault(doc.content_id, []).append(doc_id)
        places = doc.locations or []
        for number, place in enumerate(places or [None]):
            folder = folder_of(place.path if place is not None else doc.path)
            folders.add(folder)
            out.add_rel(
                ("LOCATED_IN", "Document", "Folder"),
                _derived(
                    "LOCATED_IN",
                    f"LOCATED_IN:{doc_id}:{number}",
                    doc_id,
                    folder,
                    valid_to=place.until if place is not None else None,
                ),
            )
    for folder in sorted(folders):
        out.add_node("Folder", _node(id=folder, name=folder, status="present"))
    for fragment_id, data in records.live("fragment"):
        out.add_node(
            "Fragment",
            _node(id=fragment_id, name=_text(data.get("locator")) or fragment_id, status="present"),
        )
        for doc_id in current.get(fragment_id.split("#", 1)[0], []):
            out.add_rel(
                ("PART_OF", "Fragment", "Document"),
                _derived("PART_OF", f"PART_OF:{fragment_id}>{doc_id}", fragment_id, doc_id),
            )


# -- the records the graph owns: concepts, entities, events, KUs ---------------------------------


def node_of(kind: str, record_id: str, data: dict[str, Any]) -> tuple[str, Row] | None:
    """The ``(label, row)`` of a concept, entity, event or KU record; ``None`` for other kinds."""
    status = _text(data.get("status")) or "proposed"
    if kind == "concept":
        return "Concept", _node(
            id=record_id,
            name=_text(data.get("pref_label")) or _text(data.get("label")) or record_id,
            alt=_json(data.get("alt_labels")),
            kind=_text(data.get("concept_type")),
            status=status,
            detail=_text(data.get("definition")),
        )
    if kind == "entity":
        organisation = data.get("kind") == "organisation"
        return ("Organisation" if organisation else "Person"), _node(
            id=record_id,
            name=_text(data.get("name")) or record_id,
            alt=_json(data.get("aliases")),
            kind=_text(data.get("org_kind")) if organisation else None,
            status=status,
        )
    if kind == "event":
        return "Event", _node(
            id=record_id,
            name=_text(data.get("label")) or _text(data.get("sentence")) or record_id,
            kind=_text(data.get("kind")),
            date=_text(data.get("date")),
            status=status,
        )
    if kind == "ku":
        return "KnowledgeUnit", _node(
            id=record_id,
            name=_text(data.get("statement")) or record_id,
            kind=_text(data.get("type")),
            date=_text(data.get("date")),
            status=status,
            validity=_text(data.get("validity")) or "in_force",
            detail=_text(data.get("rationale")),
        )
    if kind == "bundle":
        return "Bundle", _node(
            id=record_id,
            name=_text(data.get("subject")) or record_id,
            status=status,
            detail=_text(data.get("synthesis")),
        )
    return None


_ENTITY_LABEL = {"person": "Person", "organisation": "Organisation"}


class Lookup:
    """What a relation needs to know about the base: the label of an id, the node a merged id
    now stands for, and the documents of a content. Reads the records, caches within one use."""

    def __init__(self, records: RecordStore) -> None:
        self._records = records
        self._labels: dict[str, str | None] = {}
        self._merged: dict[str, str | None] = {}
        self._by_content: dict[str, list[str]] | None = None

    def _data(self, record_id: str) -> tuple[str, dict[str, Any]] | None:
        if "#" in record_id:
            data = self._records.get("fragment", record_id)
            return ("fragment", data) if data is not None else None
        for kind in (*NODE_KINDS, "doc", "bundle"):
            data = self._records.get(kind, record_id)
            if data is not None:
                return kind, data
        return None

    def label(self, record_id: str) -> str | None:
        if record_id not in self._labels:
            found = self._data(record_id)
            label: str | None = None
            if found is not None:
                kind, data = found
                label = {
                    "fragment": "Fragment",
                    "doc": "Document",
                    "concept": "Concept",
                    "event": "Event",
                    "ku": "KnowledgeUnit",
                    "bundle": "Bundle",
                }.get(kind) or _ENTITY_LABEL.get(str(data.get("kind")), "Person")
                self._merged[record_id] = _text(data.get("merged_into"))
            self._labels[record_id] = label
        return self._labels[record_id]

    def root_of(self, record_id: str) -> str:
        """Follow ``merged_into`` to the node a merged concept or entity stands for."""
        for _ in range(_MAX_HOPS):
            self.label(record_id)
            target = self._merged.get(record_id)
            if not target or target == record_id:
                break
            record_id = target
        return record_id

    def documents_of(self, content_id: str) -> list[str]:
        if self._by_content is None:
            index: dict[str, list[str]] = {}
            for doc_id, data in self._records.live("doc"):
                if data.get("missing") is None and isinstance(data.get("content_id"), str):
                    index.setdefault(data["content_id"], []).append(doc_id)
            self._by_content = index
        return self._by_content.get(content_id, [])


def _relation_row(rel_id: str, data: dict[str, Any], src: str, dst: str) -> Row:
    migrated = data.get("source") == _MIGRATED
    confidence = data.get("confidence")
    ended = _text(data.get("valid_to"))
    return {
        "id": rel_id,
        "src": src,
        "dst": dst,
        "role": _text(data.get("role")),
        "source": _text(data.get("source")),
        "producer": _text(data.get("producer")) or ("telcontar-1.x" if migrated else "unknown"),
        "confidence": (
            float(confidence)
            if isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
            else (0.6 if migrated else 1.0)
        ),
        "evidence": _json(data.get("evidence")),
        "valid_from": _text(data.get("valid_from")),
        "valid_to": ended,
        "status": _text(data.get("status")) or "proposed",
    }


def relation_rows(
    kind: str, record_id: str, data: dict[str, Any], lookup: Lookup
) -> tuple[list[tuple[RelKey, Row]], int]:
    """The relations one record gives, and how many it could not give (dangling or forbidden).

    ``relation`` and ``contradiction`` records are relations; a KU also gives ``EXTRACTED_FROM``
    (its fragment) and ``ABOUT`` (its concepts). A relation whose ``to`` is a content id (the
    migrated 1.x shape) fans out to every present document of that content.
    """
    rows: list[tuple[RelKey, Row]] = []
    skipped = 0

    def add(rel_type: str, rel_id: str, src: str, dst: str, template: Row) -> None:
        nonlocal skipped
        src, dst = lookup.root_of(src), lookup.root_of(dst)
        src_label, dst_label = lookup.label(src), lookup.label(dst)
        if src_label is None or dst_label is None or not allowed(rel_type, src_label, dst_label):
            skipped += 1
            return
        rows.append(
            ((rel_type, src_label, dst_label), {**template, "id": rel_id, "src": src, "dst": dst})
        )

    if kind == "relation":
        rel_type, source, target = data.get("type"), data.get("from"), data.get("to")
        if rel_type not in REL_TYPES or not isinstance(source, str) or not isinstance(target, str):
            return rows, 1
        template = _relation_row(record_id, data, source, target)
        if target.startswith("sha256:"):
            documents = lookup.documents_of(target)
            skipped += 0 if documents else 1
            for doc_id in documents:
                add(rel_type, f"{record_id}>{doc_id}", source, doc_id, template)
        else:
            add(rel_type, record_id, source, target, template)
    elif kind == "bundle":
        for member in data.get("members") or []:
            doc_id, role = str(member.get("doc")), member.get("role")
            template = _relation_row("", {**data, "evidence": None, "role": role}, "", "")
            add("MEMBER_OF", f"MEMBER_OF:{record_id}>{doc_id}", doc_id, record_id, template)
    elif kind == "contradiction":
        kus = data.get("kus")
        if isinstance(kus, list) and len(kus) == 2 and all(isinstance(ku, str) for ku in kus):
            resolved = data.get("status") == "resolved"
            template = _relation_row(
                record_id, {**data, "status": "validated" if resolved else "proposed"}, "", ""
            )
            add("CONTRADICTS", record_id, kus[0], kus[1], template)
        else:
            skipped += 1
    elif kind == "ku":
        found = data.get("provenance")
        provenance: dict[str, Any] = found if isinstance(found, dict) else {}
        template = _relation_row(
            "", {**provenance, "status": data.get("status"), "evidence": None}, "", ""
        )
        fragment = provenance.get("fragment")
        if isinstance(fragment, str):
            add(
                "EXTRACTED_FROM",
                f"EXTRACTED_FROM:{record_id}>{fragment}",
                record_id,
                fragment,
                template,
            )
        for concept in dict.fromkeys(data.get("about") or []):
            if isinstance(concept, str):
                add("ABOUT", f"ABOUT:{record_id}>{concept}", record_id, concept, template)
        replacer = data.get("replaced_by")
        if isinstance(replacer, str):
            # The row belongs to the replaced unit (its id starts with it, so a rewrite of that
            # unit drops it), and points from the unit that replaces it.
            add("REPLACES", f"REPLACES:{record_id}>{replacer}", replacer, record_id, template)
    return rows, skipped


def project_all(records: RecordStore) -> Projection:
    """The whole graph of a base, from its records."""
    out = Projection()
    _document_projection(records, out)
    for kind in (*NODE_KINDS, "bundle"):
        for record_id, data in records.live(kind):
            found = node_of(kind, record_id, data)
            if found is not None:
                out.add_node(found[0], found[1])
    lookup = Lookup(records)
    for kind in (*RELATION_KINDS, "ku", "bundle"):
        for record_id, data in records.live(kind):
            rows, skipped = relation_rows(kind, record_id, data, lookup)
            out.skipped += skipped
            for key, row in rows:
                out.add_rel(key, row)
    return out
