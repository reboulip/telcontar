"""A scripted runtime: a fixed, model-free walk through the duplicate-cleanup journey.

It speaks to a real ``tct mcp`` process like a runtime does (the ``check`` prompt's steps and the
``tct-check`` skill): status, scan if needed, duplicates, a trash plan for the non-canonical
copies, preview, apply. What differs between runs is only the client: it answers the approval
form (accept, decline, cancel, refuse) or has no form at all. First version, Phase 32; the analysis loop of the `tct-analyse-document` skill, Phase 33.
"""

from __future__ import annotations

import asyncio
import json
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


@dataclass
class Analysis:
    """What one scripted analysis did: the job result, the batches served and what was read."""

    result: dict[str, Any]
    batches: list[dict[str, Any]] = field(default_factory=list)
    written: list[str] = field(default_factory=list)
    """The paths whose fields were written."""
    offered: list[str] = field(default_factory=list)
    """The fragment ids the worklist offered, in order."""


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

    async def analyse(
        self,
        depth: str = "L2",
        *,
        titles: dict[str, str] | None = None,
        selection: dict[str, Any] | None = None,
        model: str = "scripted-model",
    ) -> Analysis:
        """The loop of the ``tct-analyse-document`` skill, with no model: ``analyze``, then for each
        item ``doc_text`` and ``doc_set_metadata``, until the worklist is empty.

        The values are scripted: ``titles`` gives the title of a path (default: its file name), the type
        is the first type of the profile, the rest is a fixed sentence. A real runtime would reason
        about the text; the protocol is the same.
        """
        arguments: dict[str, Any] = {"depth": depth, "model": model}
        if selection is not None:
            arguments["selection"] = selection
        job = await self.wait((await self.data("analyze", arguments))["job_id"])
        assert job["state"] == "succeeded", job
        run = Analysis(result=job["result"])
        profile = json.loads((await self.client.read_resource("tct://kb/profile")).contents[0].text)
        kind = profile["document_types"][0]["id"]
        while True:
            batch = (await self.data("analyze", {"worklist_id": run.result["worklist_id"]}))[
                "batch"
            ]
            if not batch["items"]:
                return run
            run.batches.append(batch)
            for item in batch["items"]:
                fragments = [f["locator"] for f in item["fragments"]]
                run.offered += [f["fragment_id"] for f in item["fragments"]]
                cursor = None
                while True:  # read it all, a page at a time
                    page = await self.data(
                        "doc_text",
                        {"doc": item["doc_id"], "fragments": fragments, "cursor": cursor},
                    )
                    cursor = page.get("next_cursor")
                    if cursor is None:
                        break
                values = {
                    "title": (titles or {}).get(item["path"], item["path"].rsplit("/", 1)[-1]),
                    "type": kind,
                }
                fields = {
                    name: {
                        "value": values.get(name, f"Scripted {name} of {item['path']}"),
                        "source": batch["source"],
                        "confidence": 0.8,
                        "producer": batch["producer"],
                    }
                    for name in item["fields"]
                }
                await self.data(
                    "doc_set_metadata",
                    {"doc": item["doc_id"], "fields": fields, "reason": "scripted"},
                )
                run.written.append(item["path"])


@dataclass
class Discovery:
    """What one scripted discovery did."""

    session_id: str
    rounds: list[dict[str, Any]] = field(default_factory=list)
    """The ``discovery_sample`` answers, one per round."""
    last: dict[str, Any] = field(default_factory=dict)
    """The last ``discovery_save`` answer."""
    read: list[str] = field(default_factory=list)


async def discover(self: ScriptedRuntime, *, max_rounds: int = 20) -> Discovery:
    """The loop of the ``tct-discover`` skill, with no model: ``discovery_sample``, ``doc_text`` of
    each pick, ``discovery_save`` with one scripted hypothesis and the same section, until the zones
    are covered and a round changed nothing; then ``close``. A real runtime would reason about the text."""
    status = await self.data("kb_status")
    if status["last_scan"] is None:
        await self.wait((await self.data("kb_scan"))["job_id"])
    run = Discovery(session_id="")
    for _ in range(max_rounds):
        round_ = await self.data("discovery_sample")
        run.session_id = round_["session_id"]
        run.rounds.append(round_)
        if not round_["picks"]:
            break
        for pick in round_["picks"]:
            await self.data("doc_text", {"doc": pick["doc_id"]})
        ids = [p["doc_id"] for p in round_["picks"]]
        run.read += ids
        existing = round_["hypotheses"]
        hypothesis = {
            "about": "purpose",
            "statement": "The base holds scripted project files.",
            "confidence": 0.5,
            "producer": "scripted-model / tct-discover@1",
        }
        if existing:
            hypothesis["id"] = existing[0]["id"]
        run.last = await self.data(
            "discovery_save",
            {
                "session_id": run.session_id,
                "read": ids,
                "hypotheses": [hypothesis],
                "sections": [
                    {
                        "name": "purpose",
                        "text": "Scripted project files.",
                        "producer": "scripted-model / tct-discover@1",
                    }
                ],
            },
        )
        if run.last["stop"]["zones_covered"] and run.last["stop"]["stable"]:
            break
    run.last = await self.data(
        "discovery_save", {"session_id": run.session_id, "close": True, "reason": "scripted"}
    )
    return run


ScriptedRuntime.discover = discover  # type: ignore[attr-defined]
