"""Helpers to build plans in tests (reused by the apply, approval and journey tests)."""

from __future__ import annotations

from typing import Any

from telcontar.core.client import InProcessClient
from tests.support.scan import base_of


async def make_plan(
    client: InProcessClient, kb: str, ops: list[dict[str, Any]], title: str = "test plan"
) -> str:
    """Create a plan with ``ops`` and return its id."""
    plan = await client.call("plan.create", {"kb": kb, "title": title})
    await client.call("plan.add_ops", {"kb": kb, "plan_id": plan["plan_id"], "ops": ops})
    return str(plan["plan_id"])


async def preview(client: InProcessClient, kb: str, plan_id: str, **params: Any) -> dict[str, Any]:
    return await client.call("plan.preview", {"kb": kb, "plan_id": plan_id, **params})


async def doc_id(client: InProcessClient, kb: str, path: str) -> str:
    """The id of the live document at ``path``."""
    items = (await client.call("doc.list", {"kb": kb, "path_prefix": path}))["items"]
    return str(next(item["doc_id"] for item in items if item["path"] == path))


def stored(client: InProcessClient, kb: str, plan_id: str) -> Any:
    """The plan as the store holds it (for assertions on state and approval)."""
    from telcontar.core.plans.model import PlanStore

    return PlanStore(base_of(client, kb).layout).get(plan_id)


async def approve(client: InProcessClient, kb: str, plan_id: str) -> str:
    """Preview and approve a plan the way a person does (``plan.approve``, actor in-process).

    Returns the confirm_token of the approved revision.
    """
    shown = await preview(client, kb, plan_id)
    token = str(shown["confirm_token"])
    await client.call("plan.approve", {"kb": kb, "plan_id": plan_id, "confirm_token": token})
    return token


async def apply_plan(
    client: InProcessClient, kb: str, plan_id: str, token: str | None = None, *, timeout: float = 60
) -> dict[str, Any]:
    """``plan.apply`` and wait: return the job status (its ``result`` is the apply summary)."""
    started = await client.call(
        "plan.apply", {"kb": kb, "plan_id": plan_id, "confirm_token": token}
    )
    return await client.job_wait(started["job_id"], timeout)


async def approved_and_applied(
    client: InProcessClient, kb: str, ops: list[dict[str, Any]]
) -> tuple[str, dict[str, Any]]:
    """Make a plan, approve it and apply it. Return ``(plan_id, job result)``."""
    plan_id = await make_plan(client, kb, ops)
    token = await approve(client, kb, plan_id)
    job = await apply_plan(client, kb, plan_id, token)
    assert job["state"] == "succeeded", job
    return plan_id, job["result"]


async def approve_despite_errors(client: InProcessClient, kb: str, plan_id: str) -> str:
    """Approve in the store, skipping the refusal of a plan whose preview has errors.

    It stands for a plan that was fine when approved and went wrong after (a file moved, a name
    taken): apply must then report each failed operation and stay safe.
    """
    from telcontar.core.plans.model import PlanStore

    shown = await preview(client, kb, plan_id)
    store = PlanStore(base_of(client, kb).layout)
    plan = store.get(plan_id)
    plan.approve(shown["confirm_token"], by="cli", via="cli", at="2026-12-07T00:00:00.000Z")
    store.save(plan)
    return str(shown["confirm_token"])
