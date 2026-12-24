"""The one gate in front of ``plan.apply``: only an approved plan runs.

``confirm_token`` is not approval (D-03). It proves which preview the caller saw, and it is also
required here, so a plan that changed after it was approved cannot run under an old approval.
Who may approve is decided elsewhere: ``plan.approve`` (a person, or the facade after an
elicitation form the person answered) and the mode (``core/approval.py``).
"""

from __future__ import annotations

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans.model import Plan, PlanState

CONTINUE = frozenset({PlanState.applying, PlanState.partially_applied, PlanState.failed})
"""States a person approved already: calling apply again continues or retries the plan."""


def ensure_approved(plan: Plan, token: str | None, *, mode: str, required: bool) -> bool:
    """Raise unless ``plan`` may be applied now.

    Returns ``True`` when the plan is only previewed and the mode needs no approval for it: the
    caller then records an automatic approval (``by`` ``mode:<mode>``) before it applies.
    """
    if plan.state is PlanState.applied or plan.state in CONTINUE:
        return False
    if plan.state in (PlanState.undone, PlanState.abandoned):
        raise TctError(
            ErrorCode.plan_already_applied,
            f"plan {plan.plan_id} is {plan.state}",
            "Create a new plan.",
            {"plan_id": plan.plan_id, "state": plan.state.value},
        )
    if plan.state is PlanState.draft:
        raise _refused(plan, "not_previewed", "Preview the plan first.")
    if plan.state is PlanState.previewed and plan.rejection:
        # No mode applies what the user refused; only their own approval, later, lifts it.
        raise _refused(plan, "rejected", "The user rejected this plan. Change it, or make another.")
    if plan.state is PlanState.previewed and required:
        raise TctError(
            ErrorCode.approval_required,
            f"plan {plan.plan_id} needs the user's approval (mode {mode})",
            "Ask the user to approve it: `tct plan approve <plan_id>` in a terminal, or in the app.",
            {"plan_id": plan.plan_id, "mode": mode, "reason": "person_needed"},
        )
    if not plan.token_is(token):
        raise _refused(plan, "stale_preview", "Pass the confirm_token of the last preview.")
    return plan.state is PlanState.previewed


def _refused(plan: Plan, reason: str, hint: str) -> TctError:
    return TctError(
        ErrorCode.plan_not_approved,
        f"plan {plan.plan_id} is not approved ({reason.replace('_', ' ')})",
        hint,
        {"plan_id": plan.plan_id, "reason": reason},
    )
