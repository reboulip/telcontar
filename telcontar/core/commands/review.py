"""``review.get`` and ``review.decide``: the placements of a run, as a list a person goes
through (the review view, AJ6). The batch id is the run id."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import placements, taxonomy
from telcontar.core.commands import command
from telcontar.core.commands.placement import _items, _run_row, documents, sure_filing
from telcontar.core.commands.plan import _kb
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.state.knowledge import merged_field_rows
from telcontar.core.clock import to_iso


class GetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=2000)


class Choice(BaseModel):
    value: str
    label: str
    """The category folder."""
    confidence: float | None = None


class Proposal(Choice):
    stage: str | None = None


class ReviewRow(BaseModel):
    doc_id: str
    path: str
    title: str
    proposal: Proposal | None
    alternatives: list[Choice]
    decided: str | None
    """The category or disposition the user already chose."""
    sure: bool = False
    """The run filed it without the user, who may still change it."""
    note: str | None = None
    """One reason, as the model wrote it."""
    seen: str | None = None
    """A bundle's members and roles, as shown: goes back with the decision."""


class Review(BaseModel):
    batch_id: str
    kind: Literal["ventilation", "capitalisation", "bundles"] = "ventilation"
    total: int
    rows: list[ReviewRow]
    options: list[Choice]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str
    action: Literal["accept", "change", "skip"]
    value: str | None = None
    seen: str | None = Field(
        default=None, description="The row's `seen`: a bundle that changed since is not validated."
    )


class DecideParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str
    decisions: list[Decision] = Field(min_length=1, max_length=2000)
    via: Literal["elicitation", "view"] | None = Field(
        default=None, description="Set by the MCP facade or a view. It is not a tool argument."
    )


@command("review.get", params=GetParams, result=Review, read_only=True)
def review_get(ctx: CallContext, params: GetParams) -> Review:
    """What a placement run proposes, the least sure first."""
    kb = _kb(ctx)
    run = _run_row(kb, params.batch_id)
    labels = taxonomy.get(kb.layout, run["taxonomy_version"]).paths()
    docs = {d.doc_id: d for d in documents(kb)}
    records = dict(kb.records.live("placement"))
    fields = kb.state.field_rows()
    items = [i for i in _items(kb, run["run_id"]) if i["doc_id"] in docs]
    runs_alone = sure_filing(ctx, kb, run["taxonomy_version"], run["run_id"])
    sure = {  # the same rule as the plan: what it leaves out waits for the user here
        i["doc_id"]
        for i in items
        if i["decided"]
        and i["category"] in labels
        and (runs_alone is None or runs_alone(i["doc_id"], i["category"]))
    }
    items.sort(
        key=lambda i: (  # what the user already chose goes last, so the rest is reachable
            (records.get(i["doc_id"]) or {}).get("status") == "validated",
            i["doc_id"] in sure,
            i["confidence"],
            docs[i["doc_id"]].path,
        )
    )
    rows = []
    for item in items[params.offset : params.offset + params.limit]:
        doc = docs[item["doc_id"]]
        merged = merged_field_rows(
            fields.get(("doc", doc.doc_id), {}), fields.get(("content", doc.content_id), {})
        )
        record = records.get(doc.doc_id) or {}
        proposal = None
        if item["category"] in labels:
            proposal = Proposal(
                value=item["category"],
                label=labels[item["category"]],
                confidence=item["confidence"],
                stage=item["stage"],
            )
        rows.append(
            ReviewRow(
                doc_id=doc.doc_id,
                path=doc.path,
                title=str(json.loads(merged["title"]["value_json"])) if "title" in merged else "",
                proposal=proposal,
                alternatives=[
                    Choice(value=c, label=labels[c], confidence=s)
                    for c, s in json.loads(item["candidates_json"])
                    if c in labels and c != item["category"]
                ],
                decided=record.get("category") if record.get("status") == "validated" else None,
                sure=doc.doc_id in sure,
            )
        )
    return Review(
        batch_id=run["run_id"],
        total=len(items),
        rows=rows,
        options=[Choice(value=c, label=path) for c, path in labels.items()],
    )


@command("review.decide", params=DecideParams, result=placements.Saved, read_only=False)
def review_decide(ctx: CallContext, params: DecideParams) -> placements.Saved:
    """The user's answers: accept the proposal, choose another category, or skip."""
    ctx.require_user_or_form("review", params.via)
    kb = _kb(ctx)
    run = _run_row(kb, params.batch_id)
    tax = taxonomy.get(kb.layout, run["taxonomy_version"])
    proposed = {i["doc_id"]: i["category"] for i in _items(kb, run["run_id"])}
    chosen = []
    for decision in params.decisions:
        if decision.action == "skip":
            continue
        # what was on screen, when the view says it: the run may have changed since
        category = decision.value
        if category is None and decision.action == "accept":
            category = proposed.get(decision.doc_id)
        if category is None:
            raise TctError(
                ErrorCode.invalid_argument,
                f"there is no category to record for {decision.doc_id}",
                "Choose one (`change` with a value).",
            )
        chosen.append(
            placements.Placement(
                doc=decision.doc_id,
                category=category,
                confidence=1.0,
                stage="human",
                producer="human",
                status="validated",
            )
        )
    return placements.save_placements(
        kb, tax, chosen, by=ctx.actor, at=to_iso(ctx.now()), person=True
    )
