"""``kb.search``: find documents, fragments, notes, concepts, entities and knowledge units by words
(BM25 over the local index).

A hit says where the words are and shows the passage around them on one line. The passage of a
fragment follows the egress policy and is logged like ``doc.text``: where the policy refuses or
masks the fragment, the hit has no passage. Local-only mode keeps every snippet from a runtime.

Known limit: the number and order of hits tell a runtime which fragments match, even where
``doc.text`` would refuse it the text (a membership oracle, ``security-model.md``).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph import current
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import one_line
from telcontar.core.safety.egress import passage_allowed, text_withheld
from telcontar.core.state import search as index

PASSAGE_CHARS = 400


class SearchParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500, description="Words.")
    mode: Literal["all", "any"] = Field(
        default="all", description="all: every word must match; any: at least one (best first)."
    )
    limit: int = Field(default=20, ge=1, le=100)


class SearchHit(BaseModel):
    kind: Literal["content", "fragment", "note", "ku", "concept", "entity"]
    doc_id: str | None = None
    node_id: str | None = None
    """The id of the concept, entity or knowledge unit (kinds ``concept``, ``entity``, ``ku``)."""
    validity: str | None = None
    """Knowledge unit only: in_force, replaced or contradicted. Cite only ``in_force`` as current."""
    superseded_by: str | None = None
    """Set when a newer document replaces this one (the id of the newest), or, for a knowledge unit,
    the unit that replaced it. A hit with this set is history: never cite it as current."""
    path: str | None = None
    content_id: str | None = None
    locator: str
    """The field name (content), the fragment locator (fragment) or the note's stamp."""
    fragment_id: str | None = None
    snippet: str | None = None
    """The passage around the words. Null when the egress policy keeps it back."""
    score: float


class SearchResult(BaseModel):
    query: str
    hits: list[SearchHit]


@command("kb.search", params=SearchParams, result=SearchResult, read_only=True)
def search(ctx: CallContext, params: SearchParams) -> SearchResult:
    """Words in field values, fragments and notes, best first. Read a fragment with doc.text."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    if not kb.read_only:
        index.ensure_filled(kb, ctx.write_lock())
        if index.notes_changed(kb.state, kb.layout.tct):  # no lock when nothing changed
            with ctx.write_lock(), kb.state.transaction() as conn:
                index.sync_notes(conn, kb.layout.tct)
        if index.nodes_changed(kb):
            with ctx.write_lock(), kb.state.transaction() as conn:
                index.sync_nodes(kb, conn)
    rows = index.search(kb.state, params.query, params.limit, params.mode)
    withheld = text_withheld(ctx, kb)
    newer = current.superseded_by(kb.records)
    hits = []
    for row in rows:
        kind = row["kind"]
        long = PASSAGE_CHARS if kind == "fragment" else 200
        snippet = None if withheld else one_line(row["snippet"], long)
        if kind == "note":
            hits.append(
                SearchHit(
                    kind="note",
                    path=row["ref"],
                    locator=row["locator"],
                    snippet=snippet,
                    score=row["score"],
                )
            )
            continue
        if kind in ("concept", "entity"):
            hits.append(
                SearchHit(
                    kind=kind, node_id=row["ref"], locator="", snippet=snippet, score=row["score"]
                )
            )
            continue
        found = kb.state.query(
            "SELECT doc_id, path, content_id FROM documents WHERE content_id = ? AND missing_since IS NULL "
            "AND trashed = 0 ORDER BY doc_id LIMIT 1",
            (row["ref"],),
        )
        if not found:
            continue  # the document went between the query and the lookup
        doc = found[0]
        extra: dict[str, Any] = {"superseded_by": newer.get(doc["doc_id"])}
        locator, fragment_id = row["locator"], None
        if kind == "fragment":
            fragment_id = f"{row['ref']}#{locator}"
            if snippet and not passage_allowed(ctx, kb, doc, fragment_id, len(snippet)):
                snippet = None
        elif kind == "ku":
            unit = kb.records.get("ku", row["locator"]) or {}
            validity, replacer = current.ku_state(unit)
            fragment = (unit.get("provenance") or {}).get("fragment")
            fragment_id = fragment if isinstance(fragment, str) else None
            locator = fragment_id.split("#", 1)[1] if fragment_id and "#" in fragment_id else ""
            extra = {
                "node_id": row["locator"],
                "validity": validity,
                "superseded_by": replacer or newer.get(doc["doc_id"]),
            }
        hits.append(
            SearchHit(
                kind=kind,
                doc_id=doc["doc_id"],
                path=doc["path"],
                content_id=row["ref"],
                locator=locator,
                fragment_id=fragment_id,
                snippet=snippet,
                score=row["score"],
                **extra,
            )
        )
    return SearchResult(query=params.query, hits=hits)
