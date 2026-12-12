"""``plan.create``, ``plan.add_ops`` and ``plan.preview``: build a plan and see what it would do.

Nothing here touches a document. ``plan.preview`` stores the state ``previewed`` and the
``confirm_token`` of the plan revision it shows; that token proves which preview a caller saw.
It never approves a plan: approval is a separate step that a person takes (AG3).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import taxonomy
from telcontar.core.clock import to_iso
from telcontar.core.approval import effective_mode, needs_approval
from telcontar.core.commands import command
from telcontar.core.conformance import BELOW, CONFORMS, assess
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.placements import folders_on_disk
from telcontar.core.plans.model import (
    MAX_OPS_PER_CALL,
    NOTES_PREFIX,
    Mkdir,
    Op,
    Plan,
    PlanState,
    PlanStore,
    WriteFile,
)
from telcontar.core.plans.preview import Change, Check, Counts, simulate
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.confinement import confine


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


class PlanCreateParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200, description="What the plan is for.")
    rationale: str = Field(
        default="",
        max_length=500,
        description="The principle of the change in one or two sentences, for the user.",
    )
    taxonomy_version: int | None = Field(
        default=None, ge=1, description="The taxonomy version this plan applies, if any."
    )


class PlanAddParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    ops: list[Op] = Field(min_length=1, max_length=MAX_OPS_PER_CALL)


class PlanPreviewParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    limit: int = Field(default=200, ge=1, le=5000)


class PlanInfo(BaseModel):
    plan_id: str
    title: str
    state: PlanState
    revision: int
    op_count: int


class ApprovalInfo(BaseModel):
    """How this plan gets approved: ``required`` says whether a person must approve it (``mode``
    is the effective approval mode)."""

    mode: str
    required: bool


class PolicyCheck(BaseModel):
    """The plan against the approved policy. ``sample``: the operations to check by hand."""

    version: int
    conforming: bool
    below_threshold: int
    deviations: int
    sample: list[int]


class PreviewResult(BaseModel):
    """``changes`` and ``checks`` are capped at ``limit``; ``truncated`` says so."""

    model_config = ConfigDict(serialize_by_alias=True)

    plan_id: str
    revision: int
    state: PlanState
    confirm_token: str | None
    ok: bool
    counts: Counts
    changes: list[Change]
    checks: list[Check]
    truncated: bool
    approval: ApprovalInfo
    title: str = ""
    rationale: str = ""
    policy: PolicyCheck | None = None
    """Only when a policy is approved on this machine."""
    rejected: bool = False
    folders: list[str] = Field(default_factory=list)
    """The category folders a move may be sent to (plans that file under a taxonomy)."""


def _info(plan: Plan) -> PlanInfo:
    return PlanInfo(
        plan_id=plan.plan_id,
        title=plan.title,
        state=plan.state,
        revision=plan.revision,
        op_count=len(plan.ops),
    )


@command("plan.create", params=PlanCreateParams, result=PlanInfo, read_only=False)
def plan_create(ctx: CallContext, params: PlanCreateParams) -> PlanInfo:
    """Start an empty plan. Add operations with plan.add_ops, then preview it."""
    kb = _kb(ctx)
    now = to_iso(ctx.now())
    if params.taxonomy_version is not None:
        taxonomy.get(kb.layout, params.taxonomy_version)
    plan = Plan(
        plan_id=kb.new_id(),
        title=params.title,
        rationale=params.rationale,
        taxonomy_version=params.taxonomy_version,
        created_at=now,
        created_by=ctx.actor,
        updated_at=now,
    )
    PlanStore(kb.layout).save(plan)
    return _info(plan)


@command("plan.add_ops", params=PlanAddParams, result=PlanInfo, read_only=False)
def plan_add_ops(ctx: CallContext, params: PlanAddParams) -> PlanInfo:
    """Add operations to a plan that is not applied yet. The plan goes back to draft."""
    kb = _kb(ctx)
    store = PlanStore(kb.layout)
    plan = store.get(params.plan_id)
    ops = list(params.ops)
    errors = _problems(kb, ops)
    if errors:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{len(errors)} operation(s) are not valid; none was added",
            "Fix the operations listed in data.errors and send them again.",
            {"errors": errors},
        )
    plan.edit(ops, at=to_iso(ctx.now()))
    store.save(plan)
    return _info(plan)


def _problems(kb: KnowledgeBase, ops: list[Any]) -> list[dict[str, Any]]:
    """Paths that escape the base, and names that are not bare: caught when the op is added."""
    errors: list[dict[str, Any]] = []
    for index, op in enumerate(ops):
        try:
            for field in ("path", "dest_dir", "dest"):
                value = getattr(op, field, None)
                if value is not None:
                    reserved = isinstance(op, WriteFile) and value.replace("\\", "/").startswith(
                        NOTES_PREFIX
                    )
                    confine(kb.root, value, allow_reserved=reserved)
            name = getattr(op, "new_name", None)
            if name is not None and (
                name in ("", ".", "..") or any(sep in name for sep in ("/", "\\"))
            ):
                raise TctError(ErrorCode.invalid_argument, f"{name!r} is not a bare name")
            if isinstance(op, Mkdir) and not op.path.strip("/"):
                raise TctError(ErrorCode.invalid_argument, "mkdir needs a folder name")
        except TctError as exc:
            errors.append({"index": index, "code": exc.code, "message": exc.message})
    return errors


@command("plan.preview", params=PlanPreviewParams, result=PreviewResult, read_only=False)
def plan_preview(ctx: CallContext, params: PlanPreviewParams) -> PreviewResult:
    """Show what a plan would do and what to check. Stores the confirm_token of this revision."""
    kb = _kb(ctx)
    store = PlanStore(kb.layout)
    plan = store.get(params.plan_id)
    mode = effective_mode(ctx.config, kb)
    before = (plan.state, plan.confirm_token)
    plan.mark_previewed(at=to_iso(ctx.now()))
    simulation = simulate(kb, plan)
    if (plan.state, plan.confirm_token) != before:
        store.save(plan)
    found = assess(kb, plan, simulation)
    if found is not None:
        for change in simulation.changes:
            change.conformance = found.labels.get(change.seq)
        if mode == "policy":
            for seq, label in found.labels.items():
                if label != CONFORMS:
                    code = BELOW if label == BELOW else "policy_deviation"
                    simulation.checks.append(
                        Check(code=code, level="warning", seq=seq, detail=label)
                    )
    cap = params.limit
    return PreviewResult(
        plan_id=plan.plan_id,
        revision=plan.revision,
        state=plan.state,
        confirm_token=plan.confirm_token,
        ok=simulation.ok,
        counts=simulation.counts(plan),
        changes=simulation.changes[:cap],
        checks=simulation.checks[:cap],
        truncated=len(simulation.changes) > cap or len(simulation.checks) > cap,
        approval=ApprovalInfo(mode=mode, required=needs_approval(mode, plan, found)),
        policy=None if found is None else PolicyCheck(**found.model_dump(exclude={"labels"})),
        title=plan.title,
        rationale=plan.rationale,
        rejected=plan.rejection is not None,
        folders=_folders(kb, plan),
    )


def _folders(kb: KnowledgeBase, plan: Plan) -> list[str]:
    if plan.taxonomy_version is None:
        return []
    return sorted(folders_on_disk(kb, taxonomy.get(kb.layout, plan.taxonomy_version)).values())
