"""``naming.apply``: rename the documents by the naming convention in force (ADR-44), and the survey
that says beforehand what a convention changes (``policy.propose`` shows examples from it)."""

from __future__ import annotations

from collections import Counter
from posixpath import basename, splitext
from typing import Literal, NamedTuple

from pathvalidate import ValidationError, validate_filename
from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import placements
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.placement import documents
from telcontar.core.commands.plan import PlanPreviewParams, _kb, plan_preview
from telcontar.core.commands.plan_apply import PlanApplyParams, plan_apply
from telcontar.core.conformance import name_sure
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.naming import field_values, follows, placeholders, render
from telcontar.core.plans.model import MAX_OPS_PER_PLAN, Plan, PlanState, PlanStore, Rename
from telcontar.core.policy import PolicyBody, approved_policy
from telcontar.core.profiles.loader import type_labels
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.egress import text_withheld
from telcontar.core.state.knowledge import merged_field_rows

Reason = Literal["missing_field", "not_sure", "invalid_name"]


class NewName(BaseModel):
    path: str
    name: str
    """Empty when the text of the documents may not leave the machine."""
    confidence: float
    """The least sure field of the name."""


class Renames(NamedTuple):
    doc_ids: list[str]
    names: list[NewName]
    """One per document of ``doc_ids``, in the order of the paths."""
    left_aside: dict[Reason, int]
    """Documents whose name does not follow the convention, and that keep it."""


def survey(kb: KnowledgeBase, body: PolicyBody) -> Renames:
    """What the convention of ``body`` renames: only what the approval policy then lets run."""
    naming = body.naming
    assert naming is not None
    types = type_labels(kb, naming.lang)
    fields = kb.state.field_rows()
    needed = placeholders(naming.pattern)
    ids: list[str] = []
    names: list[NewName] = []
    aside: Counter[Reason] = Counter()
    for doc in documents(kb):
        if placements.in_archive(doc.path):
            continue
        merged = merged_field_rows(
            fields.get(("doc", doc.doc_id), {}), fields.get(("content", doc.content_id), {})
        )
        name = basename(doc.path)
        values = field_values(naming.pattern, merged, types)
        wanted = render(naming.pattern, values, splitext(name)[1], naming.max_length)
        if wanted is None:
            aside["missing_field"] += 1
        elif follows(name, wanted):
            continue
        elif not name_sure(naming, merged, body.thresholds.rename_min_confidence):
            aside["not_sure"] += 1
        else:
            try:
                validate_filename(wanted, platform="universal")
            except ValidationError:
                aside["invalid_name"] += 1
                continue
            sure = min(float(merged[n]["confidence"]) for n in needed)
            ids.append(doc.doc_id)
            names.append(NewName(path=doc.path, name=wanted, confidence=sure))
    return Renames(ids, names, dict(aside))


def shown(ctx: CallContext, kb: KnowledgeBase, names: list[NewName]) -> list[NewName]:
    """A conventional name is built from the title and other fields: it goes out as they do."""
    if not text_withheld(ctx, kb):
        return names
    return [n.model_copy(update={"name": ""}) for n in names]


class SurveyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SurveyResult(BaseModel):
    to_rename: int = 0
    left_aside: dict[Reason, int] = {}


@command("naming.survey", params=SurveyParams, result=SurveyResult, read_only=True)
def naming_survey(ctx: CallContext, params: SurveyParams) -> SurveyResult:
    """How many documents the approved convention would rename: none when no convention is in force."""
    kb = _kb(ctx)
    policy = approved_policy(kb)
    if policy is None or policy.naming is None:
        return SurveyResult()
    found = survey(kb, policy)
    return SurveyResult(to_rename=len(found.doc_ids), left_aside=found.left_aside)


class ApplyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=10, ge=0, le=50, description="The least sure new names listed.")


class ApplyResult(BaseModel):
    pattern: str
    version: int
    """The policy that holds the convention."""
    renames: int
    """Documents this plan renames."""
    left_aside: dict[Reason, int]
    remaining: int = 0
    """Documents over the size of a plan: run it again after this one."""
    least_sure: list[NewName] = []
    plan_id: str | None = None
    """``None``: every name follows the convention already, or is left aside."""
    approval_required: bool = False
    """The plan waits for the user."""
    state: PlanState | None = None
    job_id: str | None = None


@command("naming.apply", params=ApplyParams, result=ApplyResult, read_only=False)
def naming_apply(ctx: CallContext, params: ApplyParams) -> ApplyResult:
    """Rename every document whose name does not follow the approved convention and whose fields
    are sure enough. It runs at once when the approval mode allows it, else the plan waits."""
    kb = _kb(ctx)
    policy = approved_policy(kb)
    if policy is None or policy.naming is None:
        raise TctError(
            ErrorCode.invalid_argument,
            "no naming convention is in force on this machine",
            "Propose one (policy_propose, `tct rename --pattern`): the user approves it.",
            {"reason": "no_naming_convention"},
        )
    found = survey(kb, policy)
    ids, names = found.doc_ids[:MAX_OPS_PER_PLAN], found.names[:MAX_OPS_PER_PLAN]
    result = ApplyResult(
        pattern=policy.naming.pattern,
        version=policy.version,
        renames=len(ids),
        left_aside=found.left_aside,
        remaining=len(found.doc_ids) - len(ids),
        least_sure=shown(ctx, kb, sorted(names, key=lambda n: n.confidence)[: params.limit]),
    )
    if not ids:
        return result
    now = to_iso(ctx.now())
    plan = Plan(
        plan_id=kb.new_id(),
        title="Rename documents by the naming convention",
        rationale=f"The names follow the approved convention: {policy.naming.pattern}",
        created_at=now,
        created_by=ctx.actor,
        updated_at=now,
        ops=[Rename(doc=doc_id, new_name=n.name) for doc_id, n in zip(ids, names, strict=True)],
    )
    PlanStore(kb.layout).save(plan)
    preview = plan_preview(ctx, PlanPreviewParams(plan_id=plan.plan_id, limit=1))
    result.plan_id, result.state = plan.plan_id, preview.state
    if preview.approval.required or not preview.ok:
        result.approval_required = True
        return result
    try:
        started = plan_apply(
            ctx, PlanApplyParams(plan_id=plan.plan_id, confirm_token=preview.confirm_token)
        )
    except TctError as exc:
        if exc.code != ErrorCode.job_running:
            raise
        result.approval_required = True  # a scan runs: say where the plan is, not "refused"
        return result
    result.state, result.job_id = started.state, started.job_id
    return result
