"""``plan.list``: the plans of a base, newest first (the app's plans screen)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans.model import PlanState, PlanStore
from telcontar.core.repository.base import KnowledgeBase


class PlanListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    states: list[PlanState] | None = None
    """Only plans in these states (default: all)."""
    limit: int = Field(default=50, ge=1, le=200)


class PlanSummary(BaseModel):
    plan_id: str
    title: str
    state: PlanState
    created_at: str
    updated_at: str
    ops: int


class PlanList(BaseModel):
    plans: list[PlanSummary]
    skipped: int
    """Plan files that could not be read (damaged, or from a newer telcontar)."""


@command("plan.list", params=PlanListParams, result=PlanList, read_only=True)
def plan_list(ctx: CallContext, params: PlanListParams) -> PlanList:
    """List the plans of the base, newest first, optionally only those in some states."""
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    store = PlanStore(ctx.kb.layout)
    wanted = set(params.states or PlanState)
    found, skipped = [], 0
    for plan_id in store.ids():
        try:
            plan = store.get(plan_id)
        except TctError:
            skipped += 1
            continue
        if plan.state in wanted:
            found.append(
                PlanSummary(
                    plan_id=plan.plan_id,
                    title=plan.title,
                    state=plan.state,
                    created_at=plan.created_at,
                    updated_at=plan.updated_at,
                    ops=len(plan.ops),
                )
            )
            if len(found) == params.limit:
                break
    return PlanList(plans=found, skipped=skipped)
