"""``plan.migrate_quarantine``: the plan that moves a migrated base's ``_quarantine/`` into the trash.

``kb.migrate`` only computes the moves (it never touches ``_quarantine/``). This command turns them
into an ordinary plan: one ``trash`` op per file, in the fixed trash batch ``migrated-1x``
(``Plan.batch``, which no tool can set), so that it is previewed, approved, journaled and
undoable like any other plan. Each op's reason says where 1.x had taken the file from.
"""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict

from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.migrate import TRASH
from telcontar.core.commands.plan import PlanInfo, _info, _kb
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans.model import MAX_OPS_PER_PLAN, Op, Plan, PlanStore, Trash

BATCH = "migrated-1x"


class Quarantine1xParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


@command("plan.migrate_quarantine", params=Quarantine1xParams, result=PlanInfo, read_only=False)
def plan_migrate_quarantine(ctx: CallContext, params: Quarantine1xParams) -> PlanInfo:
    """Draft the plan that moves the 1.x `_quarantine/` files into the trash (user-only)."""
    ctx.require_user("quarantine migration")
    kb = _kb(ctx)
    try:
        marker = json.loads((kb.layout.journal / "migration-1x.json").read_text("utf-8"))
    except (OSError, ValueError):
        marker = {}
    moves = marker.get("quarantine_moves") or []
    if not moves:
        raise TctError(
            ErrorCode.invalid_argument,
            "this base has no 1.x `_quarantine/` files to move",
            "Run `tct migrate` first on a 1.x folder.",
        )
    if len(moves) > MAX_OPS_PER_PLAN:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{len(moves)} files are too many for one plan (maximum {MAX_OPS_PER_PLAN})",
            "Move part of `_quarantine/` by hand, then run the command again.",
        )
    ops: list[Op] = [
        Trash(
            path=move["source"],
            reason=f"1.x quarantine; was: {move['to'].removeprefix(TRASH + '/')}"[:500],
        )
        for move in moves
        if (kb.root / move["source"]).exists()
    ]
    if not ops:
        raise TctError(
            ErrorCode.invalid_argument,
            "every `_quarantine/` file is already gone from its place",
            "Nothing is left to move.",
        )
    now = to_iso(ctx.now())
    plan = Plan(
        plan_id=kb.new_id(),
        title="Move the 1.x _quarantine/ files into the trash",
        created_at=now,
        created_by=ctx.actor,
        updated_at=now,
        ops=ops,
        batch=BATCH,
    )
    PlanStore(kb.layout).save(plan)
    return _info(plan)
