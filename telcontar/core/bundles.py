"""Bundles (UC-BUN): the documents about one subject, and what each one is to the others.

A record holds the subject, the synthesis and the members with their role. The relations, the
contradictions and the actions are read from the other records, never copied into the bundle.
"""

from __future__ import annotations

from typing import Any

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.current import superseded_by
from telcontar.core.placements import archived, in_archive, live_paths
from telcontar.core.repository.base import KnowledgeBase

RELATIONS = ("DUPLICATE_OF", "VERSION_OF", "SUPERSEDES", "COMPLEMENTS", "CONTRADICTS")


def get(kb: KnowledgeBase, bundle_id: str) -> dict[str, Any]:
    data = kb.records.get("bundle", bundle_id)
    if data is None:
        raise TctError(ErrorCode.invalid_argument, f"there is no bundle {bundle_id}")
    return data


def members(data: dict[str, Any]) -> list[dict[str, Any]]:
    return list(data.get("members") or [])


def relations_among(kb: KnowledgeBase, docs: set[str]) -> list[tuple[str, dict[str, Any]]]:
    """The document relations with both ends among ``docs``, the rejected ones left out."""
    return sorted(
        (rid, data)
        for rid, data in kb.records.live("relation")
        if data.get("type") in RELATIONS
        and data.get("status") != "rejected"
        and data.get("from") in docs
        and data.get("to") in docs
    )


def contents_of(kb: KnowledgeBase, docs: list[str]) -> dict[str, str]:
    """``{content_id: doc_id}`` of these documents (the first document of each content)."""
    out: dict[str, str] = {}
    for doc_id in docs:
        rows = kb.state.query("SELECT content_id FROM documents WHERE doc_id = ?", (doc_id,))
        if rows:
            out.setdefault(rows[0]["content_id"], doc_id)
    return out


def content_of_unit(kb: KnowledgeBase, ku_id: str) -> str:
    """The content a unit was taken from (its fragment is ``<content_id>#<n>``)."""
    unit = kb.records.get("ku", ku_id) or {}
    return str((unit.get("provenance") or {}).get("fragment") or "").split("#")[0]


def to_read(kb: KnowledgeBase) -> set[str]:
    """The contents a reader would open: those of a document on disk, outside the archives, that
    nothing supersedes and that no standing bundle calls a duplicate or a superseded version."""
    newer = superseded_by(kb.records)
    set_aside = {
        str(m.get("doc"))
        for _, data in kb.records.live("bundle")
        if data.get("status") != "rejected"
        for m in members(data)
        if m.get("role") in ("duplicate", "superseded")
    }
    docs = {
        doc_id
        for doc_id, path in live_paths(kb).items()
        if not in_archive(path) and doc_id not in newer and doc_id not in set_aside
    }
    rows = kb.state.query("SELECT doc_id, content_id FROM documents")
    return {row["content_id"] for row in rows if row["doc_id"] in docs}


def matters(kb: KnowledgeBase, clash: dict[str, Any], readable: set[str]) -> bool:
    """Whether a contradiction changes which document to read: it is open, no unit of it has
    been replaced, and it sets two texts against each other that a reader would both open
    (``readable``, from :func:`to_read`)."""
    if clash.get("status") == "resolved":
        return False
    sources = set()
    for ku_id in clash.get("kus") or []:
        if (kb.records.get("ku", ku_id) or {}).get("replaced_by"):
            return False
        sources.add(content_of_unit(kb, ku_id))
    return len(sources) >= 2 and sources <= readable


def contradictions_of(kb: KnowledgeBase, data: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """The contradictions between units taken from two texts of the bundle, or one of them and
    another: what its reader must settle."""
    contents = contents_of(kb, [str(m.get("doc")) for m in members(data)])

    return sorted(
        (cid, record)
        for cid, record in kb.records.live("contradiction")
        if any(content_of_unit(kb, ku) in contents for ku in record.get("kus") or [])
    )


def actions(data: dict[str, Any], paths: dict[str, str]) -> list[tuple[str, str]]:
    """``(doc_id, trash | archive | keep)`` from the roles."""
    out = []
    for member in members(data):
        doc_id, role = str(member.get("doc")), member.get("role")
        action = {"duplicate": "trash", "superseded": "archive"}.get(str(role), "keep")
        if action == "archive" and archived(paths.get(doc_id, "")):
            action = "keep"  # already there
        out.append((doc_id, action))
    return out
