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
