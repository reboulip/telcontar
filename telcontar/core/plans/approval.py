"""The one gate in front of ``plan.apply``: only an approved plan runs.

``confirm_token`` is not approval (D-03). It proves which preview the caller saw, and it is also
required here, so a plan that changed after it was approved cannot run under an old approval.
"""

from __future__ import annotations

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans.model import Plan, PlanState

CONTINUE = frozenset({PlanState.applying, PlanState.partially_applied, PlanState.failed})
"""States a person approved already: calling apply again continues or retries the plan."""


def ensure_approved(plan: Plan, token: str | None) -> None:
    """Raise unless ``plan`` may be applied (or is already applied: that is a no-op)."""
    if plan.state is PlanState.applied or plan.state in CONTINUE:
        return
    if plan.state in (PlanState.undone, PlanState.abandoned):
        raise TctError(
            ErrorCode.plan_already_applied,
            f"plan {plan.plan_id} is {plan.state}",
            "Create a new plan.",
            {"plan_id": plan.plan_id, "state": plan.state.value},
        )
    if plan.state is PlanState.approved:
        if not plan.token_is(token):
            raise _refused(plan, "stale_preview", "Pass the confirm_token of the last preview.")
        return
    reason = "not_previewed" if plan.state is PlanState.draft else "not_approved"
    hint = "Preview the plan first." if reason == "not_previewed" else "The user must approve it."
    raise _refused(plan, reason, hint)


def _refused(plan: Plan, reason: str, hint: str) -> TctError:
    return TctError(
        ErrorCode.plan_not_approved,
        f"plan {plan.plan_id} is not approved ({reason.replace('_', ' ')})",
        hint,
        {"plan_id": plan.plan_id, "reason": reason},
    )
