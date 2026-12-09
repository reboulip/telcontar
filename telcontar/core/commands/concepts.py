"""``kb.glossary`` and ``concept.get``: the validated concepts of the base, and one concept.

Both read records only. Labels and definitions come from documents: they are cut, kept on one line
(glossary) and stripped of forged delimiters. A runtime that may not read text still gets them: a
documented known limit (the user validated them).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.lifecycle import (
    effective_aliases,
    glossary,
    merged_into_root,
    root_id,
)
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line
from telcontar.core.safety.egress import text_withheld

GLOSSARY_CAP = 500


class GlossaryConcept(BaseModel):
    id: str
    pref_label: str
    alt_labels: list[str]
    definition: str | None
    concept_type: str | None


class GlossaryResult(BaseModel):
    concepts: list[GlossaryConcept]
    count: int
    truncated: bool


class ConceptParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concept: str = Field(min_length=1, max_length=200, description="A concept id.")


class ConceptResult(BaseModel):
    id: str
    requested: str
    pref_label: str
    alt_labels: list[str]
    definition: str | None
    concept_type: str | None
    status: str
    merged: list[str]
    """Ids merged into this concept."""
    source: str | None
    confidence: float | None


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


def _text(value: Any, limit: int) -> str | None:
    return one_line(neutralise_markers(str(value)), limit) if value else None


@command("kb.glossary", params=NoParams, result=GlossaryResult, read_only=True)
def kb_glossary(ctx: CallContext, params: NoParams) -> GlossaryResult:
    """The validated concepts of the base with their aliases (acronyms, synonyms, code names)."""
    rows = glossary(_kb(ctx).records)
    return GlossaryResult(
        concepts=[
            GlossaryConcept(
                id=r["id"],
                pref_label=_text(r["pref_label"], 200) or "",
                alt_labels=[t for a in r["alt_labels"][:20] if (t := _text(a, 200))],
                definition=_text(r["definition"], 300),
                concept_type=_text(r["concept_type"], 100),
            )
            for r in rows[:GLOSSARY_CAP]
        ],
        count=len(rows),
        truncated=len(rows) > GLOSSARY_CAP,
    )


@command("concept.get", params=ConceptParams, result=ConceptResult, read_only=True)
def concept_get(ctx: CallContext, params: ConceptParams) -> ConceptResult:
    """One concept. A merged concept answers with the concept it was merged into."""
    kb = _kb(ctx)
    records = kb.records
    root = root_id(records, "concept", params.concept)
    data = records.get("concept", root)
    if data is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"no concept has the id {params.concept}",
            "Read the glossary, or query the graph for Concept nodes.",
        )
    children = merged_into_root(records, "concept")
    return ConceptResult(
        id=root,
        requested=params.concept,
        pref_label=_text(data.get("pref_label"), 300) or "",
        alt_labels=[
            t
            for a in effective_aliases(records, "concept", root, children)[:50]
            if (t := _text(a, 300))
        ],  # fmt: skip
        # A proposed concept was written by a model from document text: keep its definition from
        # a runtime that may not read documents. (Labels stay: a known limit, see security-model.)
        definition=None if text_withheld(ctx, kb) else _text(data.get("definition"), 2000),
        concept_type=_text(data.get("concept_type"), 100),
        status=str(data.get("status") or "proposed"),
        merged=sorted(children.get(root, [])),
        source=data.get("source"),
        confidence=data.get("confidence"),
    )
