"""``plan.amend`` and ``plan.reject``: what the user answers to a plan in a view (AJ6). No tool
exposes them: a model adds operations or makes another plan."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import taxonomy
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.plan import _kb
from telcontar.core.context import CallContext
from telcontar.core.placements import folder_keys
from telcontar.core.plans.model import Move, Plan, PlanStore, Rename, SetCategory
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.collisions import collision_key


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    revision: int = Field(ge=1, description="The revision the user read.")
    via: Literal["view"] | None = Field(
        default=None, description="Set by the view. It is not a tool argument."
    )


class Retarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int = Field(ge=0)
    dest_dir: str = Field(max_length=1024)


class AmendParams(_Answer):
    remove: list[int] = Field(default_factory=list, max_length=10_000)
    retarget: list[Retarget] = Field(default_factory=list, max_length=10_000)


class RejectParams(_Answer):
    note: str = Field(default="", max_length=500)


class Answered(BaseModel):
    plan_id: str
    revision: int
    state: str


def _recategorise(kb: KnowledgeBase, plan: Plan, moved: dict[str, str | None]) -> None:
    """A document sent elsewhere, or not moved after all (``None``), must not be recorded in the
    category the plan had for it: record the category of its new folder, or none. A document that
    stays where it is keeps its name too."""
    if plan.taxonomy_version is None:
        return
    by_folder = folder_keys(taxonomy.get(kb.layout, plan.taxonomy_version))
    kept = []
    for op in plan.ops:
        if isinstance(op, Rename) and op.doc and moved.get(op.doc.upper(), "") is None:
            continue
        if isinstance(op, SetCategory) and op.doc.upper() in moved:
            folder = moved[op.doc.upper()]
            category = None if folder is None else by_folder.get(collision_key(folder))
            if category is None:
                continue
            op = op.model_copy(update={"category": category})
        kept.append(op)
    plan.ops = kept


@command("plan.amend", params=AmendParams, result=Answered, read_only=False)
def plan_amend(ctx: CallContext, params: AmendParams) -> Answered:
    """Remove operations of a plan, or send moves to other folders. The plan is previewed again
    before it can be approved."""
    ctx.require_user_or_form("changing a plan", params.via)
    kb = _kb(ctx)
    store = PlanStore(kb.layout)
    plan = store.get(params.plan_id)
    retarget = {r.seq: r.dest_dir.strip("/") for r in params.retarget}
    moved: dict[str, str | None] = {
        op.doc.upper(): None if seq in params.remove else retarget[seq]
        for seq, op in enumerate(plan.ops)
        if (seq in retarget or seq in params.remove) and isinstance(op, Move) and op.doc
    }
    plan.amend(
        revision=params.revision,
        remove=set(params.remove),
        retarget=retarget,
        at=to_iso(ctx.now()),
    )
    _recategorise(kb, plan, moved)
    store.save(plan)
    kb.history.append(
        "plan.amended",
        actor=ctx.actor,
        summary=f"plan {plan.plan_id}: {len(params.remove)} removed, {len(retarget)} moved",
        data={"plan_id": plan.plan_id, "revision": plan.revision},
    )
    return Answered(plan_id=plan.plan_id, revision=plan.revision, state=plan.state)


@command("plan.reject", params=RejectParams, result=Answered, read_only=False)
def plan_reject(ctx: CallContext, params: RejectParams) -> Answered:
    """Say no to a plan. It stays pending and nothing can apply it until it changes."""
    via = ctx.require_user_or_form("rejecting a plan", params.via)
    kb = _kb(ctx)
    store = PlanStore(kb.layout)
    plan = store.get(params.plan_id)
    plan.reject(
        revision=params.revision, by=ctx.actor, via=via, at=to_iso(ctx.now()), note=params.note
    )
    store.save(plan)
    kb.history.append(
        "plan.rejected",
        actor=ctx.actor,
        summary=f"plan {plan.plan_id} rejected",
        data={"plan_id": plan.plan_id, "revision": plan.revision, "note": params.note},
    )
    return Answered(plan_id=plan.plan_id, revision=plan.revision, state=plan.state)
