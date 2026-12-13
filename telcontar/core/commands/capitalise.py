"""``capitalise.*``: what each document is still worth (UC-CAP).

The model reads the documents and states a value with one reason. The server turns the value into
one of four dispositions with the profile's thresholds, never lets a document that holds a decision
in force be proposed for the trash, keeps the user's choices, and builds the plan from those
choices only.
"""

from __future__ import annotations

import json
from collections import Counter
from posixpath import dirname
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import placements
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.placement import FORM_LIMIT, PlacementSelection, documents
from telcontar.core.commands.plan import PlanInfo, _info, _kb
from telcontar.core.commands.review import Choice, Decision, Proposal, Review, ReviewRow
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.current import ku_state, superseded_by
from telcontar.core.safety.egress import text_withheld
from telcontar.core.plans.model import (
    ARCHIVE_DIR,
    MAX_OPS_PER_PLAN,
    Archive,
    Op,
    Plan,
    PlanStore,
    Trash,
)
from telcontar.core.profiles.loader import load_profile
from telcontar.core.profiles.model import THRESHOLDS
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line
from telcontar.core.state.knowledge import merged_field_rows

KIND = "capitalisation"
Disposition = Literal["reference", "useful", "contextual", "no_value"]
DISPOSITIONS: tuple[str, ...] = ("reference", "useful", "contextual", "no_value")
_DURABLE = ("decision", "definition", "requirement", "principle", "lesson", "commitment")
_GUARD = "in_force_decision"


class PageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selection: PlacementSelection = Field(default_factory=PlacementSelection)
    pending_only: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class Features(BaseModel):
    durable_kus: int
    in_force_decisions: int
    copies: int
    superseded_by: str | None = None


class Stated(BaseModel):
    value: float
    disposition: Disposition
    justification: str
    guard: str | None = None


class Row(BaseModel):
    doc_id: str
    path: str
    type: str
    date: str
    features: Features
    proposal: Stated | None
    decided: Disposition | None = None


class Page(BaseModel):
    total: int
    rows: list[Row]


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str = Field(description="Document id or path.")
    value: float = Field(ge=0, le=1, description="1: a reference to keep; 0: nothing left in it.")
    justification: str = Field(min_length=1, max_length=300, description="One sentence, why.")


class SetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Item] = Field(min_length=1, max_length=200)
    model: str | None = None


class Saved(BaseModel):
    written: int = 0
    unchanged: int = 0
    guarded: int = 0
    """Proposals for the trash raised to contextual: the document holds a decision in force."""
    dropped: list[placements.Dropped] = Field(default_factory=list)


class ReviewParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=2000)


class DecideParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[Decision] = Field(min_length=1, max_length=2000)
    via: Literal["elicitation", "view"] | None = Field(
        default=None, description="Set by the MCP facade or a view. It is not a tool argument."
    )


class CapitalisePlanParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rationale: str = Field(min_length=1, max_length=500, description="Why these moves.")


class CapitalisePlan(PlanInfo):
    remaining: int = 0
    """Documents left for the next plan, made after this one is applied."""
    guarded: int = 0
    """Documents not trashed because they hold a decision in force."""


def _units(kb: KnowledgeBase) -> tuple[Counter[str], Counter[str]]:
    """Per content: durable units, and decisions in force (the holders)."""
    profile = load_profile(kb.settings.profile, root=kb.root).doc.capitalisation
    durable = set(profile.durable if profile and profile.durable else _DURABLE)
    kept: Counter[str] = Counter()
    holders: Counter[str] = Counter()
    for _, data in kb.records.live("ku"):
        if data.get("status") == "rejected":
            continue
        content = str((data.get("provenance") or {}).get("fragment") or "").split("#")[0]
        kept[content] += data.get("type") in durable
        holders[content] += data.get("type") == "decision" and ku_state(data)[0] == "in_force"
    # an edited file keeps the guard of what was read in its earlier texts
    found = dict(holders)
    for row in kb.state.query(
        "SELECT DISTINCT d.content_id AS now, v.content_id AS old FROM doc_versions v "
        "JOIN documents d ON d.doc_id = v.doc_id WHERE v.content_id != d.content_id"
    ):
        holders[row["now"]] += found.get(row["old"], 0)
    return kept, holders


def _disposition(kb: KnowledgeBase, value: float) -> str:
    profile = load_profile(kb.settings.profile, root=kb.root).doc.capitalisation
    floors = {**THRESHOLDS, **(profile.dispositions if profile else {})}
    return next((name for name in DISPOSITIONS[:3] if value >= floors[name]), "no_value")


def _current(records: dict[str, Any], doc: Any) -> dict[str, Any] | None:
    """What was said of this document, if it still says what it said: a choice about a text that
    changed is not a choice about the new one."""
    record = records.get(doc.doc_id)
    return record if record and record.get("content_id") == doc.content_id else None


def _merged(fields: Any, doc: Any) -> dict[str, str]:
    merged = merged_field_rows(
        fields.get(("doc", doc.doc_id), {}), fields.get(("content", doc.content_id), {})
    )
    return {k: str(json.loads(merged[k]["value_json"])) for k in ("title", "date") if k in merged}


def _text(value: object) -> str:
    return one_line(neutralise_markers(str(value or "")), 300)


@command("capitalise.page", params=PageParams, result=Page, read_only=True)
def capitalise_page(ctx: CallContext, params: PageParams) -> Page:
    """The documents to value, with what the records already say about each. No title, no
    summary: read a document with doc_get."""
    kb = _kb(ctx)
    wanted = set(params.selection.docs or ())
    prefix = params.selection.path_prefix
    docs = documents(kb)
    records = dict(kb.records.live(KIND))
    chosen = [
        d
        for d in docs
        if (not wanted or d.doc_id in wanted or d.path in wanted)
        and (prefix is None or d.path.startswith(prefix))
        and not (params.pending_only and _current(records, d))
    ]
    kept, holders = _units(kb)
    copies = Counter(d.content_id for d in docs)
    newer = superseded_by(kb.records)
    fields = kb.state.field_rows()
    withheld = text_withheld(ctx, kb)
    rows = []
    for doc in chosen[params.offset : params.offset + params.limit]:
        record = _current(records, doc)
        proposal = None
        if record:
            proposal = Stated(
                value=record["value"],
                disposition=record["disposition"],
                justification="" if withheld else _text(record.get("justification")),
                guard=record.get("guard"),
            )
        rows.append(
            Row(
                doc_id=doc.doc_id,
                path=doc.path,
                type=doc.type,
                date=_merged(fields, doc).get("date", "")[:10],
                features=Features(
                    durable_kus=kept[doc.content_id],
                    in_force_decisions=holders[doc.content_id],
                    copies=copies[doc.content_id] - 1,
                    superseded_by=newer.get(doc.doc_id),
                ),
                proposal=proposal,
                decided=record["disposition"]
                if record and record.get("status") == "validated"
                else None,
            )
        )
    return Page(total=len(chosen), rows=rows)


@command("capitalise.set", params=SetParams, result=Saved, read_only=False)
def capitalise_set(ctx: CallContext, params: SetParams) -> Saved:
    """State what documents are still worth. A choice the user made is never replaced."""
    kb = _kb(ctx)
    docs = {d.doc_id: d for d in documents(kb)}
    by_path = {d.path: d for d in docs.values()}
    _, holders = _units(kb)
    saved = Saved()
    now = to_iso(ctx.now())
    with ctx.write_lock():
        with kb.records.batch():
            for item in params.items:
                doc = docs.get(item.doc.upper()) or by_path.get(item.doc)
                if doc is None:
                    saved.dropped.append(placements.Dropped(doc=item.doc, reason="unknown_doc"))
                    continue
                before = kb.records.get(KIND, doc.doc_id)
                if before is not None and before.get("content_id") != doc.content_id:
                    before = None
                if before is not None and before.get("status") == "validated":
                    saved.dropped.append(placements.Dropped(doc=doc.doc_id, reason="confirmed"))
                    continue
                disposition, guard = _disposition(kb, item.value), None
                if disposition == "no_value" and holders[doc.content_id]:
                    disposition, guard = "contextual", _GUARD
                    saved.guarded += 1
                data = {
                    "value": item.value,
                    "disposition": disposition,
                    "justification": item.justification,
                    "guard": guard,
                    "model": params.model,
                    "content_id": doc.content_id,
                    "status": "proposed",
                }
                if before is not None and all(before.get(k) == v for k, v in data.items()):
                    saved.unchanged += 1
                    continue
                kb.records.upsert(KIND, doc.doc_id, {**data, "by": ctx.actor, "at": now})
                saved.written += 1
    return saved


@command("capitalise.review", params=ReviewParams, result=Review, read_only=True)
def capitalise_review(ctx: CallContext, params: ReviewParams) -> Review:
    """What is proposed, what would move or go first."""
    kb = _kb(ctx)
    records = dict(kb.records.live(KIND))
    fields = kb.state.field_rows()
    order = {name: rank for rank, name in enumerate(("no_value", "contextual"))}
    items = sorted(
        ((doc, found) for doc in documents(kb) if (found := _current(records, doc))),
        key=lambda pair: (  # what the user already chose goes last
            pair[1].get("status") == "validated",
            order.get(pair[1]["disposition"], 2),
            pair[1]["value"],
            pair[0].path,
        ),
    )
    withheld = text_withheld(ctx, kb)
    rows = [
        ReviewRow(
            doc_id=doc.doc_id,
            path=doc.path,
            title="" if withheld else _merged(fields, doc).get("title", ""),
            proposal=Proposal(
                value=record["disposition"],
                label=record["disposition"],
                confidence=record["value"],
                stage=record.get("guard"),
            ),
            alternatives=[],
            decided=record["disposition"] if record.get("status") == "validated" else None,
            note="" if withheld else _text(record.get("justification")),
        )
        for doc, record in items[params.offset : params.offset + params.limit]
    ]
    return Review(
        batch_id="current",
        kind="capitalisation",
        total=len(items),
        rows=rows,
        options=[Choice(value=name, label=name) for name in DISPOSITIONS],
    )


@command("capitalise.decide", params=DecideParams, result=Saved, read_only=False)
def capitalise_decide(ctx: CallContext, params: DecideParams) -> Saved:
    """The user's answers: accept the proposal, choose another disposition, or skip."""
    if params.via == "elicitation" and len(params.decisions) > FORM_LIMIT:
        raise TctError(ErrorCode.invalid_argument, f"a form confirms at most {FORM_LIMIT}")
    ctx.require_user_or_form("capitalisation", params.via)
    kb = _kb(ctx)
    saved = Saved()
    now = to_iso(ctx.now())
    docs = {d.doc_id: d for d in documents(kb)}
    with ctx.write_lock():
        records = dict(kb.records.live(KIND))
        with kb.records.batch():
            for decision in params.decisions:
                if decision.action == "skip":
                    continue
                doc = docs.get(decision.doc_id)
                before = _current(records, doc) if doc else None
                reason: Literal["unknown_value", "changed"] | None = None
                if before is None or decision.value not in DISPOSITIONS:
                    reason = "unknown_value"
                elif decision.action == "accept" and decision.value != before["disposition"]:
                    reason = "changed"  # the proposal is no longer the one the user saw
                if before is None or reason:
                    dropped = placements.Dropped(doc=decision.doc_id, reason=reason or "changed")
                    saved.dropped.append(dropped)
                    continue
                data = {
                    **before,
                    "disposition": decision.value,
                    "status": "validated",
                    "by": ctx.actor,
                    "at": now,
                }
                kb.records.upsert(KIND, decision.doc_id, data)
                saved.written += 1
    return saved


@command("capitalise.plan", params=CapitalisePlanParams, result=CapitalisePlan, read_only=False)
def capitalise_plan(ctx: CallContext, params: CapitalisePlanParams) -> CapitalisePlan:
    """Draft the plan of the user's choices: archive what is only context, trash what has no
    value. Preview it to simulate."""
    kb = _kb(ctx)
    _, holders = _units(kb)
    records = dict(kb.records.live(KIND))
    ops: list[Op] = []
    remaining = guarded = 0
    for doc in documents(kb):
        record = _current(records, doc) or {}
        if record.get("status") != "validated":
            continue
        op: Op
        if record["disposition"] == "contextual":
            parent = dirname(doc.path)
            op = Archive(doc=doc.doc_id, dest=f"{ARCHIVE_DIR}/{parent}" if parent else ARCHIVE_DIR)
        elif record["disposition"] == "no_value":
            if holders[doc.content_id]:
                guarded += 1
                continue
            op = Trash(doc=doc.doc_id, reason="no_capitalisation_value")
        else:
            continue
        if len(ops) == MAX_OPS_PER_PLAN:
            remaining += 1
        else:
            ops.append(op)
    if not ops:
        raise TctError(
            ErrorCode.invalid_argument,
            "nothing to do: no choice of the user asks to archive or trash a document",
            "Value the documents (capitalise.set), then let the user decide in the view.",
            {"reason": "nothing_to_do", "guarded": guarded},
        )
    archived = sum(isinstance(op, Archive) for op in ops)
    now = to_iso(ctx.now())
    plan = Plan(
        plan_id=kb.new_id(),
        title=f"Capitalisation: archive {archived}, trash {len(ops) - archived}",
        rationale=params.rationale,
        created_at=now,
        created_by=ctx.actor,
        updated_at=now,
        ops=ops,
    )
    PlanStore(kb.layout).save(plan)
    return CapitalisePlan(**_info(plan).model_dump(), remaining=remaining, guarded=guarded)
