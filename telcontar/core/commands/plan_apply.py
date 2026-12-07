"""``plan.apply`` and ``plan.undo``: run an approved plan as a job, and take it back.

``plan.apply`` checks the approval before it starts anything (a refusal is an error, not a failed
job) and returns a job id. Calling it again on an applied plan returns the same job (no second
run); on a partly applied one it continues. It refuses while a scan runs. ``plan.undo`` is for a
person only: the AI facade has no such tool and the core refuses any other actor.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import command
from telcontar.core.commands.job import RESUMABLE
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import JobHandler, JobState
from telcontar.core.plans.apply import KIND, apply_handler
from telcontar.core.plans.approval import ensure_approved
from telcontar.core.plans.model import PlanState, PlanStore
from telcontar.core.plans.undo import undo_plan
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
    plan = PlanStore(kb.layout).get(params.plan_id)
    ensure_approved(plan, params.confirm_token)
    if plan.state is PlanState.applied:
        return ApplyStarted(
            plan_id=plan.plan_id, job_id=(plan.apply or {}).get("job_id"), state=plan.state
        )
    ctx.jobs.register(KIND, HANDLER_FACTORY(ctx.engine))
    jobs = ctx.jobs.jobs(kb.kb_id)
    for other in jobs:
        if other["state"] in BUSY and other["kind"] in (KIND, "scan"):
            raise TctError(
                ErrorCode.job_running,
                f"a {other['kind']} job is running (job {other['job_id']})",
                "Wait for it, or cancel it.",
                {"job_id": other["job_id"]},
            )
    interrupted = sorted(
        job["job_id"]
        for job in jobs
        if job["kind"] == KIND and job["state"] == JobState.interrupted
    )
    if interrupted:
        started = ctx.jobs.resume(interrupted[-1])
    else:
        started = ctx.jobs.start(
            KIND, kb=kb.kb_id, params={"plan_id": plan.plan_id, "actor": ctx.actor}
        )
    return ApplyStarted(plan_id=plan.plan_id, job_id=started.job_id, state=PlanState.applying)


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
        last = kb.history.last("plan.applied")
        if last is None:
            raise TctError(ErrorCode.plan_not_found, "no plan was applied in this base")
        plan_id = str(last.data["plan_id"])
    return undo_plan(kb, plan_id, ctx.actor)
