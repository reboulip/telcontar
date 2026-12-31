"""``plan.apply`` and ``plan.undo``: run an approved plan as a job, and take it back.

``plan.apply`` checks the approval before it starts anything (a refusal is an error, not a failed
job) and returns a job id. Calling it again on an applied plan returns the same job (no second
run); on a partly applied one it continues. It refuses while a scan runs. ``plan.undo`` is for a
person only: the AI facade has no such tool and the core refuses any other actor.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.approval import effective_mode, needs_approval
from telcontar.core.commands import command
from telcontar.core.commands.job import RESUMABLE
from telcontar.core.commands.plan import PlanPreviewParams, plan_preview
from telcontar.core.clock import to_iso
from telcontar.core.conformance import assess
from telcontar.core.decided import decided as already_decided
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import JobHandler, JobState
from telcontar.core.plans.apply import KIND, apply_handler
from telcontar.core.plans.approval import ensure_approved
from telcontar.core.plans.model import Plan, PlanState, PlanStore
from telcontar.core.plans.preview import simulate
from telcontar.core.plans.undo import undo_plan
from telcontar.core.policy import approved_policy
from telcontar.core.repository.base import KnowledgeBase

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

BUSY = (JobState.queued, JobState.running)


def _default_handler(engine: Engine) -> JobHandler:
    return apply_handler(engine.resolve_kb)


# Builds the handler of the ``plan_apply`` job kind. Tests replace it to inject a crash hook.
HANDLER_FACTORY: Callable[[Engine], JobHandler] = _default_handler
RESUMABLE[KIND] = lambda engine: HANDLER_FACTORY(engine)


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


class PlanApplyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    confirm_token: str | None = None


class ApplyStarted(BaseModel):
    """The plan runs as a job: follow it with ``job.status``. ``state`` is the plan's state."""

    plan_id: str
    job_id: str | None
    state: PlanState


@command(
    "plan.apply",
    params=PlanApplyParams,
    result=ApplyStarted,
    read_only=False,
    task_capable=True,
)
def plan_apply(ctx: CallContext, params: PlanApplyParams) -> ApplyStarted:
    """Apply an approved plan: move, rename, trash... Returns a job id; idempotent."""
    kb = _kb(ctx)
    store = PlanStore(kb.layout)
    plan = store.get(params.plan_id)
    if plan.state is PlanState.applied:
        return ApplyStarted(
            plan_id=plan.plan_id, job_id=(plan.apply or {}).get("job_id"), state=plan.state
        )
    ctx.jobs.register(KIND, HANDLER_FACTORY(ctx.engine))
    jobs = ctx.jobs.jobs(kb.kb_id)
    for other in jobs:
        if other["state"] in BUSY and other["kind"] in (KIND, "scan", "placement", "runtime_serve"):
            raise TctError(
                ErrorCode.job_running,
                f"a {other['kind']} job is running (job {other['job_id']})",
                "Wait for it, or cancel it.",
                {"job_id": other["job_id"]},
            )
    if (plan.approval or {}).get("via") in ("policy", "decided"):  # that run, not a later one
        if plan.state is PlanState.approved:
            plan.judge_again()
            store.save(plan)
        elif plan.state in (PlanState.partially_applied, PlanState.failed):
            raise TctError(
                ErrorCode.plan_not_approved,
                f"plan {plan.plan_id} was approved without a person, for one run",
                "Make a new plan for what is left.",
                {"plan_id": plan.plan_id, "reason": "policy_approval_spent"},
            )
    mode = effective_mode(ctx.config, kb)
    found = None
    decided = False
    if mode in ("policy", "destructive_only") and plan.state is PlanState.previewed:
        simulation = simulate(kb, plan)
        # judged again: a decision may have changed
        decided = already_decided(mode, kb, plan, simulation)
        if mode == "policy" and not decided:
            found = assess(kb, plan, simulation)
    required = needs_approval(mode, plan, found, decided=decided)
    if ensure_approved(
        plan, params.confirm_token, mode=mode, required=required
    ):  # the mode needs no approval for this plan: record that, so the history says why it ran
        by, via, extra = f"mode:{mode}", "mode", None
        if decided:
            by, via = "decisions", "decided"
        elif found is not None:
            policy = approved_policy(kb)
            by, via = f"policy:v{found.version}", "policy"
            extra = {
                "policy_version": found.version,
                "digest": policy.digest if policy else "",
                "sample": found.sample,
            }
        plan.approve(params.confirm_token, by=by, via=via, at=to_iso(ctx.now()), extra=extra)
        store.save(plan)
        _record_approval(kb, plan, ctx.actor)
    interrupted = sorted(  # only this plan's own job: another plan's is not ours to resume
        job["job_id"]
        for job in jobs
        if job["kind"] == KIND
        and job["state"] == JobState.interrupted
        and ctx.jobs.get(job["job_id"]).params.get("plan_id") == plan.plan_id
    )
    if interrupted:
        started = ctx.jobs.resume(interrupted[-1])
    else:
        started = ctx.jobs.start(
            KIND, kb=kb.kb_id, params={"plan_id": plan.plan_id, "actor": ctx.actor}
        )
    return ApplyStarted(plan_id=plan.plan_id, job_id=started.job_id, state=PlanState.applying)


def start(ctx: CallContext, plan: Plan) -> tuple[PlanState, str | None]:
    """Run a new plan at once when the approval mode allows it: its state and its job. Without a job
    the plan waits for the user (or for the scan that runs)."""
    PlanStore(_kb(ctx).layout).save(plan)
    preview = plan_preview(ctx, PlanPreviewParams(plan_id=plan.plan_id, limit=1))
    if preview.approval.required or not preview.ok:
        return preview.state, None
    try:
        started = plan_apply(
            ctx, PlanApplyParams(plan_id=plan.plan_id, confirm_token=preview.confirm_token)
        )
    except TctError as exc:
        if exc.code != ErrorCode.job_running:
            raise
        return preview.state, None  # say where the plan is, not "refused"
    return started.state, started.job_id


class PlanUndoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str | None = None


class Counts(BaseModel):
    reverted: int
    kept: int


class UndoResult(BaseModel):
    plan_id: str
    state: PlanState
    counts: Counts


@command("plan.undo", params=PlanUndoParams, result=UndoResult, read_only=False)
def plan_undo(ctx: CallContext, params: PlanUndoParams) -> dict[str, Any]:
    """Take back an applied plan (the last one if none is named). For the user only."""
    ctx.require_user("undo")
    kb = _kb(ctx)
    plan_id = params.plan_id
    if plan_id is None:
        store = PlanStore(kb.layout)
        undoable = {PlanState.applied, PlanState.partially_applied}
        for event in kb.history.query(kinds=["plan.applied"], limit=100).events:  # newest first
            try:
                if store.get(str(event.data["plan_id"])).state in undoable:
                    plan_id = str(event.data["plan_id"])
                    break
            except TctError:
                continue  # the plan file is gone: look further back
        if plan_id is None:
            raise TctError(ErrorCode.plan_not_found, "no applied plan is left to undo in this base")
    return undo_plan(kb, plan_id, ctx.actor)


def _record_approval(kb: KnowledgeBase, plan: Plan, actor: str) -> None:
    """The history line of an approval (by a person, an elicitation form, or the mode)."""
    approval = plan.approval or {}
    kb.history.append(
        "plan.approved",
        actor=actor,
        summary=f"plan {plan.plan_id} approved by {approval.get('by')} via {approval.get('via')}",
        data={"plan_id": plan.plan_id, **approval},
    )


class PlanApproveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    confirm_token: str
    via: Literal["elicitation", "view"] | None = Field(
        default=None,
        description="Set by the MCP facade after the user answered the approval form, or by "
        "view.act after the user approved in a view. It is not a tool argument.",
    )


class Approved(BaseModel):
    plan_id: str
    state: PlanState
    approved_by: str
    via: str


@command("plan.approve", params=PlanApproveParams, result=Approved, read_only=False)
def plan_approve(ctx: CallContext, params: PlanApproveParams) -> Approved:
    """Approve a previewed plan. Only a person: the user at a terminal or in the app, or the MCP
    facade after the user accepted the approval form or approved in a view. A model cannot approve
    its own plan."""
    kb = _kb(ctx)
    if ctx.actor.startswith("mcp:"):
        if params.via is None:
            raise TctError(
                ErrorCode.approval_required,
                f"plan {params.plan_id} must be approved by the user, not by {ctx.actor}",
                "Ask the user to run `tct plan approve <plan_id>` in a terminal, or to use the app.",
                {"plan_id": params.plan_id, "reason": "person_needed"},
            )
        via: str = params.via
    else:
        ctx.require_user("approve")
        via = ctx.actor
    store = PlanStore(kb.layout)
    plan = store.get(params.plan_id)
    if plan.state is PlanState.previewed and not simulate(kb, plan).ok:
        raise TctError(
            ErrorCode.plan_not_approved,
            f"plan {plan.plan_id} has errors: it cannot be approved",
            "Read the checks of the preview and fix the plan.",
            {"plan_id": plan.plan_id, "reason": "has_errors"},
        )
    before = plan.state
    plan.approve(params.confirm_token, by=ctx.actor, via=via, at=to_iso(ctx.now()))
    if before is PlanState.previewed:
        store.save(plan)
        _record_approval(kb, plan, ctx.actor)
    return Approved(plan_id=plan.plan_id, state=plan.state, approved_by=ctx.actor, via=via)
