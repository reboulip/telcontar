"""``bundle.upsert`` and ``bundle.get``: record a bundle and read it with what the records know."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import bundles, bundling, placements
from telcontar.core.clock import to_iso
from telcontar.core.commands import command, review
from telcontar.core.commands.capitalise import DecideParams, Decision, ReviewParams
from telcontar.core.commands.graph import (
    EvidenceItem,
    RelationItem,
    RelationOutcome,
    Source,
    write_relation,
)
from telcontar.core.commands.plan import _kb
from telcontar.core.commands.plan_apply import start
from telcontar.core.context import CallContext
from telcontar.core.decided import KEPT, PERSON, archive_dest
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import new_ulid
from telcontar.core.plans.model import MAX_OPS_PER_PLAN, Archive, Plan, PlanState, Trash
from telcontar.core.policy import approved_policy
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line
from telcontar.core.safety.egress import text_withheld
from telcontar.core.state.knowledge import merged_field_rows

Role = Literal["canonical", "complementary", "superseded", "duplicate"]
BundleStatus = Literal["proposed", "validated", "rejected"]


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str = Field(description="Document id or path.")
    role: Role = Field(description="Exactly one member is `canonical`: the one to read.")
    why: str = Field(default="", max_length=300)
    content_id: str | None = Field(
        default=None,
        description="The `content_id` the member had when you read it (`bundle_get` shows it)."
        " When validating, a text that changed since is refused. Omitted: the current text counts.",
    )


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: Literal["DUPLICATE_OF", "VERSION_OF", "SUPERSEDES", "COMPLEMENTS", "CONTRADICTS"]
    from_: str = Field(alias="from", description="Document id or path; for versions, the newer.")
    to: str = Field(description="Document id or path; for versions, the older.")
    evidence: list[EvidenceItem] = Field(default_factory=list, max_length=10)


class UpsertParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bundle_id: str | None = Field(
        default=None, description="Without it: the bundle of the canonical document, or a new one."
    )
    subject: str | None = Field(default=None, min_length=1, max_length=300)
    synthesis: str | None = Field(default=None, max_length=4000)
    members: list[Member] | None = Field(
        default=None, min_length=2, max_length=100, description="Replaces the whole list."
    )
    relations: list[Link] = Field(default_factory=list, max_length=200)
    status: BundleStatus = "proposed"
    source: Source = "fulltext"
    producer: str | None = Field(default=None, max_length=200)
    confidence: float | None = Field(default=None, ge=0, le=1)
    reason: str = Field(default="", max_length=500)
    via: Literal["elicitation", "view"] | None = Field(
        default=None, description="Set by the MCP facade or a view. It is not a tool argument."
    )


class UpsertResult(BaseModel):
    bundle_id: str
    created: bool
    changed: bool
    status: str
    relations: list[RelationOutcome] = Field(default_factory=list)


class GetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bundle_id: str


class MemberView(BaseModel):
    doc_id: str
    path: str
    title: str | None = None
    date: str | None = None
    type: str = ""
    version: str = ""
    role: str
    why: str | None = None
    action: str
    """What the roles ask for: trash, archive or keep; ``gone``: the file left its place."""
    content_id: str | None = None
    """The text this row shows; send it back with `bundle_upsert` to vouch for exactly it."""


class Quote(BaseModel):
    fragment: str
    quote: str | None = None


class LinkView(BaseModel):
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    id: str
    type: str
    from_: str = Field(alias="from")
    to: str
    status: str
    evidence: list[Quote] = Field(default_factory=list)


class Statement(BaseModel):
    id: str
    type: str
    statement: str | None = None


class ClashView(BaseModel):
    id: str
    status: str
    why: str | None = None
    kus: list[Statement]
    proposed_winner: str | None = None
    winner: str | None = None


class BundleView(BaseModel):
    bundle_id: str
    subject: str | None = None
    synthesis: str | None = None
    status: str
    members: list[MemberView]
    relations: list[LinkView]
    contradictions: list[ClashView]
    """Only those that change which document to read (:func:`bundles.matters`)."""
    others: int = 0
    """The bundle's other contradictions: settled, or between texts nobody needs to open."""
    text_withheld: bool = False


def _bad(errors: list[str]) -> TctError:
    return TctError(
        ErrorCode.invalid_argument,
        f"{len(errors)} problem(s) found; nothing was written",
        "Fix the items listed in data.errors and send them again.",
        {"errors": errors[:20]},
    )


@command("bundle.upsert", params=UpsertParams, result=UpsertResult, read_only=False)
def bundle_upsert(ctx: CallContext, params: UpsertParams) -> UpsertResult:
    """Record a bundle: its subject, its synthesis, each member's role and the relations between
    them. A bundle the user validated or rejected is theirs."""
    kb = _kb(ctx)
    paths = placements.live_paths(kb)
    by_path = {path: doc_id for doc_id, path in paths.items()}
    errors: list[str] = []
    live = dict(kb.records.live("bundle"))
    # a member trashed since stays one: the bundle can still be saved or rejected
    held = {str(m.get("doc")) for m in bundles.members(live.get(params.bundle_id or "") or {})}

    def resolve(ref: str) -> str:
        doc_id = ref.upper() if ref.upper() in paths or ref.upper() in held else by_path.get(ref)
        if doc_id is None:
            errors.append(f"no document {ref} in this base")
        return doc_id or ref

    given = None
    if params.members is not None:
        given = [
            {
                "doc": resolve(m.doc),
                "role": m.role,
                "why": m.why,
                "rank": rank,
                "read": m.content_id,
            }
            for rank, m in enumerate(params.members)
        ]
        if len({m["doc"] for m in given}) != len(given):
            errors.append("a document is listed twice")
        if sum(m["role"] == "canonical" for m in given) != 1:
            errors.append("exactly one member has the role canonical")

    bundle_id = params.bundle_id
    if bundle_id is not None and bundle_id not in live:
        errors.append(f"there is no bundle {bundle_id}")
    elif bundle_id is None and given is not None:
        lead = next((m["doc"] for m in given if m["role"] == "canonical"), None)
        bundle_id = next(
            (
                bid
                for bid, data in sorted(live.items())
                if data.get("status") != "rejected"
                and any(m["doc"] == lead and m["role"] == "canonical" for m in data["members"])
            ),
            None,
        )
    existing = live.get(bundle_id or "")
    if existing is None and (params.subject is None or given is None):
        errors.append("a new bundle needs a subject and its members")
    if errors:
        raise _bad(errors)

    members = given if given is not None else bundles.members(existing or {})
    # a reason is never erased by an empty one (a view that may not read it sends none)
    whys = {m["doc"]: m.get("why") for m in bundles.members(existing or {})}
    members = [{**m, "why": m.get("why") or whys.get(m["doc"]) or ""} for m in members]
    if params.status == "validated":  # the texts the person saw: an edit since asks again (RV6)
        for m in members:
            rows = kb.state.query("SELECT content_id FROM documents WHERE doc_id = ?", (m["doc"],))
            m["content_id"] = rows[0]["content_id"] if rows else None
            if m.get("read") and m["read"] != m["content_id"]:
                errors.append(f"{m['doc']} changed since you read it: open the bundle again")
        if errors:
            raise _bad(errors)
    for m in members:
        m.pop("read", None)  # asked, not stored
    inside = {str(m["doc"]) for m in members}
    links = []
    for number, link in enumerate(params.relations):
        a, b = resolve(link.from_), resolve(link.to)
        if a == b or a not in inside or b not in inside:
            errors.append(f"relations[{number}]: both ends are two members of the bundle")
        errors += [
            f"relations[{number}]: unknown fragment {e.fragment}: read it with doc_text first"
            for e in link.evidence
            if kb.records.get("fragment", e.fragment) is None
        ]
        links.append((link, a, b))
    lead = next((str(m["doc"]) for m in members if m["role"] == "canonical"), "")
    if any(link.type == "SUPERSEDES" and b == lead for link, _, b in links):
        errors.append(
            "the canonical member is the one to read: nothing in the bundle supersedes it"
        )
    superseded = {b for link, _, b in links if link.type == "SUPERSEDES"}
    superseded |= {
        d["to"] for _, d in bundles.relations_among(kb, inside) if d["type"] == "SUPERSEDES"
    }
    for member in members:
        if member["role"] == "superseded" and member["doc"] not in superseded:
            errors.append(
                f"{member['doc']} is superseded: add the SUPERSEDES relation that says by what"
            )
    person = (
        ctx.human
        or params.status != "proposed"
        or params.via == "view"
        or params.source == "human"
        or (existing is not None and existing.get("status_by") in PERSON)
    )
    if not person and any(
        d["type"] == "SUPERSEDES" and d["to"] == lead and d.get("status") == "validated"
        for _, d in bundles.relations_among(kb, inside)
    ):
        errors.append("the user validated that another member supersedes the canonical one")
    if errors:
        raise _bad(errors)
    who = ctx.require_user_or_form("changing a bundle", params.via) if person else ctx.actor
    now = to_iso(ctx.now())
    data: dict[str, Any] = dict(existing or {})
    data.update(
        members=members,
        status=params.status,
        status_by=who,
        source=data.get("source")
        if "source" not in params.model_fields_set and existing
        else params.source,
        producer=params.producer or data.get("producer") or ctx.actor,
        confidence=params.confidence
        if params.confidence is not None
        else data.get("confidence", 1.0 if params.source == "human" else 0.6),
    )
    for key in ("subject", "synthesis"):
        if (value := getattr(params, key)) is not None:
            data[key] = value
    changed = {k: v for k, v in data.items() if k != "at"} != {
        k: v for k, v in (existing or {}).items() if k != "at"
    }
    created = bundle_id is None
    bundle_id = bundle_id or new_ulid()
    changes: list[tuple[str, str]] = []
    outcomes = []
    with ctx.write_lock():
        with kb.records.batch():
            if changed:
                kb.records.upsert("bundle", bundle_id, {**data, "at": now})
                changes.append(("bundle", bundle_id))
            for link, a, b in links:
                item = RelationItem.model_validate(
                    {
                        "type": link.type,
                        "from": a,
                        "to": b,
                        "status": params.status,
                        "source": params.source,
                        "producer": params.producer,
                        "confidence": params.confidence,
                        "evidence": [e.model_dump() for e in link.evidence],
                    }
                )
                outcomes.append(write_relation(kb, ctx, item, who, now, changes))
            roles = {m["doc"]: m["role"] for m in members}
            for rid, record in bundles.relations_among(kb, inside):
                if params.status == "rejected":  # the user's no; what they validated stays
                    end = record.get("status") == "proposed"
                elif record["type"] != "SUPERSEDES":
                    end = False
                else:  # the document to read, or one that only completes it, replaces nothing
                    end = record["to"] == lead or (
                        person and roles.get(record["to"]) == "complementary"
                    )
                if end:
                    ended = {**record, "status": "rejected", "status_by": who, "at": now}
                    kb.records.upsert("relation", rid, ended)
                    changes.append(("relation", rid))
        if changes:
            kb.records.flush()
            kb.graph.apply(changes)
            kb.history.append(
                "bundle.upsert",
                actor=ctx.actor,
                summary=f"bundle {bundle_id}: {len(members)} members, {params.status}",
                data={"bundle_id": bundle_id, "reason": params.reason, "status": params.status},
            )
    return UpsertResult(
        bundle_id=bundle_id,
        created=created,
        changed=bool(changes),
        status=params.status,
        relations=outcomes,
    )


def _kept(kb: KnowledgeBase, but: str = "") -> set[str]:
    """The documents that a bundle nobody rejected keeps in place."""
    return {
        str(member["doc"])
        for bundle_id, data in kb.records.live("bundle")
        if bundle_id != but and data.get("status") != "rejected"
        for member in bundles.members(data)
        if member["role"] in KEPT
    }


def _seen(data: dict[str, Any]) -> str:
    """What a person agrees to in the list: which documents, and the role of each."""
    shown = sorted((str(m["doc"]), str(m["role"])) for m in bundles.members(data))
    return hashlib.sha256(json.dumps(shown).encode()).hexdigest()[:16]


def _leads(kb: KnowledgeBase, data: dict[str, Any], paths: dict[str, str]) -> bool:
    """The file to read is on the disk now: without it, a copy can be the last one."""
    lead = next((str(m["doc"]) for m in bundles.members(data) if m["role"] == "canonical"), "")
    return lead in paths and (kb.root / paths[lead]).is_file()


@command("bundle.get", params=GetParams, result=BundleView, read_only=True)
def bundle_get(ctx: CallContext, params: GetParams) -> BundleView:
    """A bundle with its members, relations, contradictions and what the roles ask for."""
    kb = _kb(ctx)
    data = bundles.get(kb, params.bundle_id)
    withheld = text_withheld(ctx, kb)

    def said(value: object, limit: int = 300) -> str | None:
        if withheld or not value:
            return None
        return one_line(neutralise_markers(str(value)), limit)

    paths = placements.live_paths(kb)
    fields = kb.state.field_rows()
    actions = dict(bundles.actions(data, paths))
    elsewhere = _kept(kb, but=params.bundle_id)
    leads = _leads(kb, data, paths)
    members = []
    for member in bundles.members(data):
        doc_id = str(member["doc"])
        rows = kb.state.query("SELECT content_id, path FROM documents WHERE doc_id = ?", (doc_id,))
        merged = merged_field_rows(
            fields.get(("doc", doc_id), {}),
            fields.get(("content", rows[0]["content_id"] if rows else ""), {}),
        )
        values = {
            name: str(json.loads(merged[name]["value_json"])) if name in merged else ""
            for name in ("title", "date", "type")
        }
        here = doc_id in paths
        path = paths.get(doc_id) or (rows[0]["path"] if rows else "")  # the last one known
        members.append(
            MemberView(
                doc_id=doc_id,
                path=path,
                title=said(values["title"], 200),
                date=values["date"][:10] or None,
                type=values["type"],
                version=bundling.version_hint(path) if path else "",
                role=member["role"],
                why=said(member.get("why")),
                action="gone"
                if not here
                else "keep"
                if doc_id in elsewhere or not leads
                else actions[doc_id],
                content_id=rows[0]["content_id"] if rows else None,
            )
        )
    links = [
        LinkView.model_validate(
            {
                "id": rid,
                "type": record["type"],
                "from": record["from"],
                "to": record["to"],
                "status": record.get("status") or "proposed",
                "evidence": [
                    {"fragment": str(e.get("fragment")), "quote": said(e.get("quote"), 500)}
                    for e in record.get("evidence") or []
                ],
            }
        )
        for rid, record in bundles.relations_among(kb, {m.doc_id for m in members})
    ]
    clashes = []
    found = bundles.contradictions_of(kb, data)
    readable = bundles.to_read(kb) if found else set()
    for cid, record in found:
        if not bundles.matters(kb, record, readable):
            continue
        units = [(ku, kb.records.get("ku", ku) or {}) for ku in record.get("kus") or []]
        clashes.append(
            ClashView(
                id=cid,
                status=record.get("status") or "open",
                why=said(record.get("why")),
                kus=[
                    Statement(
                        id=ku, type=str(u.get("type") or ""), statement=said(u.get("statement"))
                    )
                    for ku, u in units
                ],
                proposed_winner=(record.get("proposed") or {}).get("winner"),
                winner=(record.get("resolution") or {}).get("winner"),
            )
        )
    return BundleView(
        bundle_id=params.bundle_id,
        subject=said(data.get("subject")),
        synthesis=None
        if withheld
        else neutralise_markers(str(data.get("synthesis") or "")) or None,
        status=data.get("status") or "proposed",
        members=members,
        relations=links,
        contradictions=clashes,
        others=len(found) - len(clashes),
        text_withheld=withheld,
    )


SURE = 0.9
"""The bundle confidence that makes a bundle sure when no policy is in force."""


def _sure(data: dict[str, Any], contents: dict[str, str], floor: float) -> bool:
    """Every other member is a byte copy of the canonical one, or the bundle is confident."""
    lead = next((m for m in bundles.members(data) if m.get("role") == "canonical"), {})
    others = [m for m in bundles.members(data) if m is not lead]
    if others and all(
        contents.get(str(m.get("doc"))) == contents.get(str(lead.get("doc"))) for m in others
    ):
        return True
    return float(data.get("confidence") or 0) >= floor


@command("bundle.review", params=ReviewParams, result=review.Review, read_only=True)
def bundle_review(ctx: CallContext, params: ReviewParams) -> review.Review:
    """The proposed bundles as one list, the surest first and marked `sure`: every other member
    is a byte copy of the canonical one, or the bundle is at least as confident as the policy's
    placement threshold (0.9 without a policy)."""
    kb = _kb(ctx)
    withheld = text_withheld(ctx, kb)
    in_force = approved_policy(kb)
    floor = in_force.thresholds.placement_min_confidence if in_force else SURE
    paths = placements.live_paths(kb)
    contents = {
        row["doc_id"]: row["content_id"]
        for row in kb.state.query("SELECT doc_id, content_id FROM documents")
    }
    found = []
    for bundle_id, data in kb.records.live("bundle"):
        status = data.get("status")  # a person who saved a bundle as proposed did not decide it
        decided = status if status != "proposed" and data.get("status_by") in PERSON else None
        if data.get("status") != "proposed" and decided is None:
            continue
        sure = decided is None and _sure(data, contents, floor)
        found.append((bundle_id, data, decided, sure))
    found.sort(  # what the user already decided goes last, so the rest is reachable
        key=lambda f: (f[2] is not None, not f[3], -float(f[1].get("confidence") or 0), f[0])
    )
    rows = []
    for bundle_id, data, decided, sure in found[params.offset : params.offset + params.limit]:
        lead = next((m for m in bundles.members(data) if m.get("role") == "canonical"), {})
        rows.append(
            review.ReviewRow(
                doc_id=bundle_id,
                path=paths.get(str(lead.get("doc")), str(lead.get("doc") or "")),
                title=""
                if withheld
                else one_line(neutralise_markers(str(data.get("subject") or "")), 200),
                proposal=review.Proposal(
                    value="validated",
                    label="validated",
                    confidence=float(data.get("confidence") or 0),
                    stage="sure" if sure else None,
                ),
                alternatives=[  # the other members: value is the role, label the path
                    review.Choice(
                        value=str(m.get("role")),
                        label=paths.get(str(m.get("doc")), str(m.get("doc"))),
                    )
                    for m in bundles.members(data)
                    if m is not lead
                ],
                decided=decided,
                seen=_seen(data),
            )
        )
    return review.Review(
        batch_id="current",
        kind="bundles",
        total=len(found),
        rows=rows,
        options=[review.Choice(value=s, label=s) for s in ("validated", "rejected")],
    )


@command("bundle.decide", params=DecideParams, result=placements.Saved, read_only=False)
def bundle_decide(ctx: CallContext, params: DecideParams) -> placements.Saved:
    """The user's answers on the proposed bundles: accept (validate), choose `validated` or
    `rejected`, or skip. Each one is a ``bundle.upsert`` by the user."""
    ctx.require_user_or_form("bundle review", params.via)
    kb = _kb(ctx)
    saved = placements.Saved()
    live = dict(kb.records.live("bundle"))
    for decision in params.decisions:
        if decision.action == "skip":
            continue
        data = live.get(decision.doc_id)
        status = "validated" if decision.action == "accept" else decision.value
        if data is None or status not in ("validated", "rejected"):
            saved.dropped.append(placements.Dropped(doc=decision.doc_id, reason="unknown_value"))
            continue
        # validating moves files: never one that the person did not see in the list
        other = decision.seen is not None and decision.seen != _seen(data)
        if (status == "validated" and other) or (
            decision.action == "accept" and data.get("status") != "proposed"
        ):
            saved.dropped.append(placements.Dropped(doc=decision.doc_id, reason="changed"))
            continue
        try:
            done = bundle_upsert(
                ctx,
                UpsertParams.model_validate(
                    {
                        "bundle_id": decision.doc_id,
                        "status": status,
                        "via": params.via,
                        "reason": "decided in the bundle review",
                    }
                ),
            )
        except TctError as error:  # the bundle no longer holds (a member gone, a rule broken)
            if error.code != ErrorCode.invalid_argument:
                raise
            saved.dropped.append(placements.Dropped(doc=decision.doc_id, reason="changed"))
            continue
        if done.changed:
            saved.written += 1
        else:
            saved.unchanged += 1
    return saved


class ApplyParams(BaseModel):
    """The bundles that the user just decided on, as ``bundle.upsert`` or ``bundle.decide`` got
    them."""

    model_config = ConfigDict(extra="forbid")

    bundle_id: str | None = None
    decisions: list[Decision] = Field(default_factory=list, max_length=2000)
    via: Literal["elicitation", "view"] | None = Field(
        default=None, description="Set by the MCP facade or a view. It is not a tool argument."
    )


class ApplyResult(BaseModel):
    trashed: int = 0
    """Copies the plan sends to the trash."""
    archived: int = 0
    """Old versions the plan sends to the archive."""
    kept_elsewhere: int = 0
    """Files left where they are: another bundle keeps them."""
    lead_gone: int = 0
    """Files left where they are: the one to read is not there."""
    plan_id: str | None = None
    """``None``: nothing to move."""
    approval_required: bool = False
    """The plan waits for the user."""
    state: PlanState | None = None
    job_id: str | None = None


@command("bundle.apply", params=ApplyParams, result=ApplyResult, read_only=False)
def bundle_apply(ctx: CallContext, params: ApplyParams) -> ApplyResult:
    """Move the files of the bundles the user just validated (ADR-46): the copies to the trash, the
    old versions to the archive. It runs at once when the approval mode allows it, else the plan
    waits."""
    ctx.require_user_or_form("moving the files of a bundle", params.via)
    kb = _kb(ctx)
    asked = {d.doc_id for d in params.decisions if d.action != "skip"} | {params.bundle_id}
    paths = placements.live_paths(kb)
    acts: dict[str, str] = {}
    kept = _kept(kb)
    alone = 0
    for bundle_id, data in kb.records.live("bundle"):
        if bundle_id not in asked or data["status"] != "validated":
            continue
        if data.get("status_by") not in PERSON:
            continue
        if not _leads(kb, data, paths):
            alone += sum(d in paths and a != "keep" for d, a in bundles.actions(data, paths))
            continue
        for doc_id, action in bundles.actions(data, paths):
            # a copy here, an old version there: the archive, the lesser of the two
            if doc_id in paths and action != "keep" and acts.get(doc_id) != "archive":
                acts[doc_id] = action
    result = ApplyResult(kept_elsewhere=len(kept & acts.keys()), lead_gone=alone)
    # shortcut: one plan; the files over its size wait for a second validation
    todo = sorted((paths[d], d, a) for d, a in acts.items() if d not in kept)[:MAX_OPS_PER_PLAN]
    if not todo:
        return result
    result.trashed = sum(action == "trash" for *_, action in todo)
    result.archived = len(todo) - result.trashed
    now = to_iso(ctx.now())
    plan = Plan(
        plan_id=kb.new_id(),
        title=f"Bundles: archive {result.archived}, trash {result.trashed}",
        rationale="The user validated these bundles.",
        created_at=now,
        created_by=ctx.actor,
        updated_at=now,
        ops=[
            Trash(doc=doc_id, reason="bundle_duplicate")
            if action == "trash"
            else Archive(doc=doc_id, dest=archive_dest(path))
            for path, doc_id, action in todo
        ],
    )
    result.plan_id = plan.plan_id
    result.state, result.job_id = start(ctx, plan)
    result.approval_required = result.job_id is None
    return result
