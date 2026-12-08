"""A scripted runtime: a fixed, model-free walk through the duplicate-cleanup journey.

It speaks to a real ``tct mcp`` process like a runtime does (the ``check`` prompt's steps and the
``tct-check`` skill): status, scan if needed, duplicates, a trash plan for the non-canonical
copies, preview, apply. What differs between runs is only the client: it answers the approval
form (accept, decline, cancel, refuse) or has no form at all. First version, Phase 32.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from mcp import Client


@dataclass
class Journey:
    plan_id: str
    token: str
    copies: list[dict[str, str]]
    """The copies the plan sends to the trash: ``{doc_id, path}``."""
    preview: dict[str, Any]
    apply: Any = None
    """The raw result of ``plan_apply``."""
    job: dict[str, Any] | None = None
    groups: list[dict[str, Any]] = field(default_factory=list)


class ScriptedRuntime:
    def __init__(self, client: Client) -> None:
        self.client = client

    async def tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        return await self.client.call_tool(name, arguments or {})

    async def data(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        reply = await self.tool(name, arguments)
        assert not reply.is_error, (name, reply.structured_content)
        return dict(reply.structured_content)

    async def wait(self, job_id: str) -> dict[str, Any]:
        for _ in range(600):
            job = await self.data("job_status", {"job_id": job_id})
            if job["state"] not in ("queued", "running"):
                return job
            await asyncio.sleep(0.1)
        raise AssertionError(f"job {job_id} did not finish")

    async def prepare(self) -> Journey:
        """Steps 1-5 of the skill: scan if needed, find duplicates, plan, preview."""
        status = await self.data("kb_status")
        if status["last_scan"] is None:
            await self.wait((await self.data("kb_scan"))["job_id"])
        groups = (await self.data("kb_duplicates"))["groups"]
        copies = [c for group in groups for c in group["copies"]]
        plan_id = (
            await self.data(
                "plan_create",
                {
                    "title": "Remove exact duplicates",
                    "rationale": "Send the extra copies of identical files to the trash.",
                },
            )
        )["plan_id"]
        ops = [
            {"op": "trash", "doc": c["doc_id"], "reason": "exact_duplicate_non_canonical"}
            for c in copies
        ]
        await self.data("plan_add_ops", {"plan_id": plan_id, "ops": ops})
        preview = await self.data("plan_preview", {"plan_id": plan_id})
        return Journey(plan_id, preview["confirm_token"], copies, preview, groups=groups)

    async def apply(self, journey: Journey, *, with_token: bool = True) -> Journey:
        """Step 6: ``plan_apply`` and, when it starts a job, follow it."""
        arguments = {"plan_id": journey.plan_id}
        if with_token:
            arguments["confirm_token"] = journey.token
        journey.apply = await self.tool("plan_apply", arguments)
        if not journey.apply.is_error:
            journey.job = await self.wait(journey.apply.structured_content["job_id"])
        return journey
