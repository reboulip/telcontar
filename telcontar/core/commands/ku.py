"""``ku.upsert``, ``contradiction.list`` and ``contradiction.resolve``.

A model proposes knowledge units (a statement, the fragment it comes from, its source, producer and
confidence) and may declare that two units contradict each other. It never validates a unit and it
never resolves a contradiction: only the user resolves one, with a justification
(``contradiction.resolve``, a terminal command; there is no MCP tool for it yet).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import bundles
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.graph import EvidenceItem, _without_at
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.fold import fold
from telcontar.core.graph.ku import contradiction_id, ku_types, validity_of
from telcontar.core.graph.lifecycle import PERSON
from telcontar.core.ids import new_ulid
from telcontar.core.profiles import load_profile
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line

MAX_UNITS = 50
MAX_CONTRADICTIONS = 20
_DATE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")

KuSource = Literal["excerpt", "fulltext", "local_llm"]


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


# -- ku.upsert -------------------------------------------------------------------------------------


class KuItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(
        default=None,
        max_length=200,
        description="Update this unit. Without it, the unit with the same fragment, type and "
        "statement is updated, or a new one is made.",
    )
    type: str = Field(
        max_length=60,
        description="A unit type: the common ones or those of the profile (`kb.profile`, `ku_types`).",
    )
    statement: str = Field(min_length=1, max_length=2000, description="One atomic statement.")
    rationale: str | None = Field(default=None, max_length=2000)
    date: str | None = Field(default=None, description="YYYY, YYYY-MM or YYYY-MM-DD.")
    fragment: str = Field(max_length=200, description="The fragment you read: `sha256:...#page=1`.")
    quote: str | None = Field(default=None, max_length=1000, description="The words that back it.")
    source: KuSource = Field(description="How you read it. Never `human`.")
    producer: str = Field(min_length=1, max_length=200, description="The model and skill.")
    confidence: float = Field(ge=0, le=1)
    about: list[str] = Field(default_factory=list, max_length=10, description="Concept ids.")
    replaces: str | None = Field(
        default=None,
        max_length=200,
        description="Id of the unit this one replaces. Refused when that unit is in an open "
        "contradiction: declare the contradiction instead.",
    )
    status: Literal["proposed", "rejected"] = "proposed"


class ContradictionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ku_a: str = Field(max_length=200)
    ku_b: str = Field(max_length=200)
    why: str = Field(min_length=1, max_length=1000, description="How the two statements clash.")
    evidence: list[EvidenceItem] = Field(default_factory=list, max_length=10)
    proposed_rule: Literal["most_recent", "most_official", "arbitrate"] = "arbitrate"
    proposed_winner: str | None = Field(default=None, max_length=200)
    confidence: float = Field(ge=0, le=1)
    producer: str = Field(min_length=1, max_length=200)


class KuUpsertParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    units: list[KuItem] = Field(default_factory=list, max_length=MAX_UNITS)
    contradictions: list[ContradictionItem] = Field(
        default_factory=list, max_length=MAX_CONTRADICTIONS
    )
    reason: str = Field(default="", max_length=500)


class KuOutcome(BaseModel):
    id: str
    created: bool
    changed: bool
    validity: str


class ContradictionOutcome(BaseModel):
    id: str
    status: str
    created: bool
    changed: bool


class KuUpsertResult(BaseModel):
    units: list[KuOutcome]
    contradictions: list[ContradictionOutcome]


def _open_contradicted(kb: KnowledgeBase) -> set[str]:
    out: set[str] = set()
    for _, data in kb.records.live("contradiction"):
        if data.get("status") != "resolved":
            out.update(k for k in data.get("kus") or [] if isinstance(k, str))
    return out


def _settle(kb: KnowledgeBase, ids: set[str], now: str, changes: set[tuple[str, str]]) -> None:
    """Recompute the validity of the given units from the records, and write what moved."""
    contradicted = _open_contradicted(kb)
    for ku_id in sorted(ids):
        data = kb.records.get("ku", ku_id)
        if data is None:
            continue
        validity = validity_of(data, contradicted, ku_id)
        if data.get("validity") != validity:
            kb.records.upsert("ku", ku_id, {**data, "validity": validity, "at": now})
            changes.add(("ku", ku_id))


def _problems(kb: KnowledgeBase, params: KuUpsertParams) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    profile = load_profile(kb.settings.profile, root=kb.root)
    allowed_types = ku_types(profile.doc.ku_types)
    contradicted = _open_contradicted(kb)
    for number, unit in enumerate(params.units):
        where = f"units[{number}]"

        def bad(message: str, where: str = where) -> None:
            problems.append({"item": where, "message": message})

        if unit.type not in allowed_types:
            bad(f"unknown type {unit.type!r}; use one of {', '.join(allowed_types)}")
        if unit.date and not _DATE.match(unit.date):
            bad("date must be YYYY, YYYY-MM or YYYY-MM-DD")
        if kb.records.get("fragment", unit.fragment) is None:
            bad(f"unknown fragment {unit.fragment}: read it with doc_text first")
        if unit.id is not None and kb.records.get("ku", unit.id) is None:
            bad(f"no unit has the id {unit.id}")
        for concept in unit.about:
            found = kb.records.get("concept", concept)
            if found is None or found.get("status") == "rejected":
                bad(f"no live concept has the id {concept}")
            elif found.get("merged_into"):
                bad(f"{concept} is merged into {found['merged_into']}: use that id")
        if unit.replaces:
            target = kb.records.get("ku", unit.replaces)
            if target is None or unit.replaces == unit.id:
                bad(f"no other unit has the id {unit.replaces}")
            elif unit.replaces in contradicted:
                bad(f"{unit.replaces} is in an open contradiction: declare a contradiction instead")
            elif target.get("status_by") in PERSON:
                bad(f"{unit.replaces} was set by the user: declare a contradiction instead")
    for number, item in enumerate(params.contradictions):
        where = f"contradictions[{number}]"
        if item.ku_a == item.ku_b:
            problems.append({"item": where, "message": "a unit cannot contradict itself"})
        for ku_id in (item.ku_a, item.ku_b):
            if kb.records.get("ku", ku_id) is None:
                problems.append({"item": where, "message": f"no unit has the id {ku_id}"})
        if item.proposed_winner not in (None, item.ku_a, item.ku_b):
            problems.append({"item": where, "message": "proposed_winner must be ku_a or ku_b"})
        for evidence in item.evidence:
            if kb.records.get("fragment", evidence.fragment) is None:
                problems.append({"item": where, "message": f"unknown fragment {evidence.fragment}"})
    return problems


@command("ku.upsert", params=KuUpsertParams, result=KuUpsertResult, read_only=False)
def ku_upsert(ctx: CallContext, params: KuUpsertParams) -> KuUpsertResult:
    """Record knowledge units with their source, and declare contradictions between units."""
    kb = _kb(ctx)
    if not params.units and not params.contradictions:
        raise TctError(
            ErrorCode.invalid_argument, "send at least one unit or contradiction", "Fill units."
        )
    errors = _problems(kb, params)
    if errors:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{len(errors)} problem(s) found; nothing was written",
            "Fix the items listed in data.errors and send them again.",
            {"errors": errors[:20]},
        )
    now = to_iso(ctx.now())
    changes: set[tuple[str, str]] = set()
    touched: set[str] = set()
    unit_ids: list[str] = []
    contradictions_out: list[ContradictionOutcome] = []
    with ctx.write_lock():
        with kb.records.batch():
            by_key: dict[tuple[str, str, str], str] = {}
            for ku_id, data in kb.records.live("ku"):
                key = (data["provenance"]["fragment"], data["type"], fold(data["statement"]))
                by_key.setdefault(key, ku_id)
            created: dict[str, bool] = {}
            for unit in params.units:
                key = (unit.fragment, unit.type, fold(unit.statement))
                ku_id = unit.id or by_key.get(key) or new_ulid()
                by_key.setdefault(key, ku_id)
                existing = kb.records.get("ku", ku_id)
                data = dict(existing or {})
                data["type"] = unit.type
                if (
                    unit.id is not None or existing is None
                ):  # found by its statement: keep its spelling
                    data["statement"] = unit.statement
                for name, value in (("rationale", unit.rationale), ("date", unit.date)):
                    if value is not None:
                        data[name] = value
                data["provenance"] = {
                    "fragment": unit.fragment,
                    **({"quote": unit.quote} if unit.quote else {}),
                    "source": unit.source,
                    "producer": unit.producer,
                    "confidence": unit.confidence,
                }
                if unit.about or existing is None:
                    data["about"] = list(dict.fromkeys(unit.about))
                if unit.replaces:
                    data["replaces"] = unit.replaces
                data.setdefault("validity", "in_force")
                protected = existing is not None and existing.get("status_by") in PERSON
                if not protected:
                    data.update(status=unit.status, status_by=ctx.actor)
                    data["at"] = now
                    if _without_at(data) != _without_at(existing):
                        kb.records.upsert("ku", ku_id, data)
                        changes.add(("ku", ku_id))
                touched.add(ku_id)
                unit_ids.append(ku_id)
                created.setdefault(ku_id, existing is None)
                if unit.replaces and not protected:
                    target = kb.records.get("ku", unit.replaces) or {}
                    if target.get("replaced_by") != ku_id:
                        kb.records.upsert(
                            "ku",
                            unit.replaces,
                            {**target, "replaced_by": ku_id, "at": now},
                        )
                        changes.add(("ku", unit.replaces))
                    touched.add(unit.replaces)
            for item in params.contradictions:
                cid = contradiction_id(item.ku_a, item.ku_b)
                existing = kb.records.get("contradiction", cid)
                touched.update((item.ku_a, item.ku_b))
                changed = False
                if existing is None or existing.get("status") != "resolved":
                    about: list[str] = []
                    for ku_id in (item.ku_a, item.ku_b):
                        about += (kb.records.get("ku", ku_id) or {}).get("about") or []
                    data = {
                        "kus": sorted((item.ku_a, item.ku_b)),
                        "about": list(dict.fromkeys(about))[:10],
                        "why": item.why,
                        "evidence": [e.model_dump() for e in item.evidence],
                        "proposed": {
                            "rule": item.proposed_rule,
                            **({"winner": item.proposed_winner} if item.proposed_winner else {}),
                        },
                        "source": "local_llm",
                        "producer": item.producer,
                        "confidence": item.confidence,
                        "status": "open",
                        "at": now,
                    }
                    if _without_at(data) != _without_at(existing):
                        kb.records.upsert("contradiction", cid, data)
                        changes.add(("contradiction", cid))
                        changed = True
                contradictions_out.append(
                    ContradictionOutcome(
                        id=cid,
                        status="resolved"
                        if existing and existing.get("status") == "resolved"
                        else "open",
                        created=existing is None,
                        changed=changed,
                    )
                )
            _settle(kb, touched, now, changes)
        units_out = [
            KuOutcome(
                id=ku_id,
                created=created[ku_id],
                changed=("ku", ku_id) in changes,
                validity=str((kb.records.get("ku", ku_id) or {}).get("validity")),
            )
            for ku_id in dict.fromkeys(unit_ids)
        ]
        if changes:
            kb.records.flush()
            kb.graph.apply(sorted(changes))
            kb.history.append(
                "ku.upsert",
                actor=ctx.actor,
                summary=f"{sum(k == 'ku' for k, _ in changes)} unit(s) and "
                f"{sum(k == 'contradiction' for k, _ in changes)} contradiction(s) written",
                data={
                    "units": sorted(i for k, i in changes if k == "ku"),
                    "contradictions": sorted(i for k, i in changes if k == "contradiction"),
                    "reason": params.reason,
                },
            )
    return KuUpsertResult(units=units_out, contradictions=contradictions_out)


# -- contradiction.list / contradiction.resolve ---------------------------------------------------


class ContradictionListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["open", "resolved", "all"] = "open"
    id: str | None = Field(default=None, max_length=500, description="Only this contradiction.")
    limit: int = Field(default=50, ge=1, le=200)


class KuView(BaseModel):
    id: str
    type: str
    statement: str
    validity: str
    fragment: str | None


class ContradictionView(BaseModel):
    id: str
    status: str
    why: str
    kus: list[KuView]
    proposed: dict[str, str]
    resolution: dict[str, Any] | None
    matters: bool = False
    """Whether it changes which document to read: open, and between two texts a reader would
    both open. The bundle view, the bundle resource and the health check show only these."""


class ContradictionListResult(BaseModel):
    items: list[ContradictionView]
    count: int
    truncated: bool


def _line(value: Any, limit: int) -> str:
    return one_line(neutralise_markers(str(value or "")), limit)


@command(
    "contradiction.list",
    params=ContradictionListParams,
    result=ContradictionListResult,
    read_only=True,
)
def contradiction_list(
    ctx: CallContext, params: ContradictionListParams
) -> ContradictionListResult:
    """The contradictions between knowledge units, with both statements."""
    kb = _kb(ctx)
    rows = [
        (cid, data)
        for cid, data in kb.records.live("contradiction")
        if params.id in (None, cid)
        and (
            params.status == "all"
            or (data.get("status") == "resolved") == (params.status == "resolved")
        )
    ]
    items = []
    readable = bundles.to_read(kb) if rows else set()
    for cid, data in rows[: params.limit]:
        kus = []
        for ku_id in data.get("kus") or []:
            ku = kb.records.get("ku", ku_id) or {}
            kus.append(
                KuView(
                    id=ku_id,
                    type=_line(ku.get("type"), 60),
                    statement=_line(ku.get("statement"), 300),
                    validity=str(ku.get("validity") or "in_force"),
                    fragment=(ku.get("provenance") or {}).get("fragment"),
                )
            )
        proposed = data.get("proposed") or {}
        resolution = data.get("resolution")
        items.append(
            ContradictionView(
                id=cid,
                status=str(data.get("status") or "open"),
                why=_line(data.get("why"), 300),
                kus=kus,
                proposed={str(k): str(v) for k, v in proposed.items()},
                resolution=(
                    {**resolution, "justification": _line(resolution.get("justification"), 2000)}
                    if isinstance(resolution, dict)
                    else None
                ),
                matters=bundles.matters(kb, data, readable),
            )
        )
    return ContradictionListResult(items=items, count=len(rows), truncated=len(rows) > params.limit)


class ContradictionResolveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(max_length=500)
    outcome: Literal["winner", "both_valid"]
    winner: str | None = Field(default=None, max_length=200, description="The unit that stays.")
    justification: str = Field(min_length=1, max_length=2000)
    bundle_id: str | None = Field(
        default=None, description="The bundle view acting: the contradiction must be one of it."
    )
    via: Literal["elicitation", "view"] | None = Field(
        default=None, description="Set by the MCP facade or a view. It is not a tool argument."
    )


class ContradictionResolveResult(BaseModel):
    id: str
    outcome: str
    winner: str | None
    changed: bool


@command(
    "contradiction.resolve",
    params=ContradictionResolveParams,
    result=ContradictionResolveResult,
    read_only=False,
)
def contradiction_resolve(
    ctx: CallContext, params: ContradictionResolveParams
) -> ContradictionResolveResult:
    """Resolve a contradiction. Only the user does: the losing unit becomes `replaced`."""
    ctx.require_user_or_form("resolving a contradiction", params.via)
    kb = _kb(ctx)
    record = kb.records.get("contradiction", params.id)
    if record is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"no contradiction has the id {params.id}",
            "List them with `tct contradictions`.",
        )
    kus: list[str] = list(record.get("kus") or [])
    if params.bundle_id is not None:
        bundle = bundles.get(kb, params.bundle_id)
        if params.id not in {cid for cid, _ in bundles.contradictions_of(kb, bundle)}:
            raise TctError(
                ErrorCode.invalid_argument, f"{params.id} is not a contradiction of this bundle"
            )
    if params.outcome == "winner" and params.winner not in kus:
        raise TctError(
            ErrorCode.invalid_argument,
            "outcome `winner` needs `winner` to be one of the two units",
            "Pass one of: " + ", ".join(kus),
        )
    if params.outcome == "both_valid" and params.winner is not None:
        raise TctError(ErrorCode.invalid_argument, "outcome `both_valid` has no winner")
    now = to_iso(ctx.now())
    resolution = {
        "outcome": params.outcome,
        **({"winner": params.winner} if params.winner else {}),
        "by": "user",
        "via": ctx.actor if ctx.human else params.via,
        "at": now,
        "justification": params.justification,
    }
    already = record.get("status") == "resolved"
    if already and {k: v for k, v in record["resolution"].items() if k not in ("at", "via")} == {
        k: v for k, v in resolution.items() if k not in ("at", "via")
    }:
        return ContradictionResolveResult(
            id=params.id, outcome=params.outcome, winner=params.winner, changed=False
        )
    changes: set[tuple[str, str]] = {("contradiction", params.id)}
    with ctx.write_lock():
        with kb.records.batch():
            kb.records.upsert(
                "contradiction",
                params.id,
                {**record, "status": "resolved", "resolution": resolution},
            )
            for ku_id in kus:
                ku = kb.records.get("ku", ku_id) or {}
                loser = params.outcome == "winner" and ku_id != params.winner
                if loser and ku.get("replaced_by") != params.winner:
                    kb.records.upsert("ku", ku_id, {**ku, "replaced_by": params.winner, "at": now})
                    changes.add(("ku", ku_id))
                elif not loser and ku.get("replaced_by") in kus:
                    # a winner that an earlier resolution had replaced is back in force
                    kb.records.upsert(
                        "ku",
                        ku_id,
                        {k: v for k, v in ku.items() if k != "replaced_by"} | {"at": now},
                    )
                    changes.add(("ku", ku_id))
            _settle(kb, set(kus), now, changes)
        kb.records.flush()
        kb.graph.apply(sorted(changes))
        kb.history.append(
            "contradiction.resolved",
            actor=ctx.actor,
            summary=f"{params.id}: {params.outcome}",
            data={"id": params.id, "outcome": params.outcome, "winner": params.winner,
                  "justification": params.justification},
        )  # fmt: skip
    return ContradictionResolveResult(
        id=params.id, outcome=params.outcome, winner=params.winner, changed=True
    )
