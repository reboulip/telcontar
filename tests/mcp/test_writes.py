"""The write tools over MCP: forms for trust-raising writes, notes, memory (AG4)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import mcp_types as types
import pytest
from mcp import Client

from telcontar.core.home import TctHome
from tests.mcp.conftest import server_params
from tests.mcp.test_approval import Form, accept
from tests.mcp.test_server import _scanned_base

DOC = "docs/file-0.txt"


async def state(client: Client, state: str) -> Any:
    return await client.call_tool("doc_set_state", {"doc": DOC, "state": state, "reason": "r"})


async def markers(client: Client) -> dict[str, Any]:
    doc = await client.call_tool("doc_list", {"limit": 50})
    ids = {d["path"]: d["doc_id"] for d in doc.structured_content["items"]}
    detail = await client.call_tool("doc_get", {"doc": ids[DOC]})
    return detail.structured_content["markers"]


async def test_a_model_may_lower_trust_without_a_form(daemon_home: TctHome, tmp_path: Path) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:  # no form support
        for name in ("exclude", "quarantine"):
            reply = await state(client, name)
            assert not reply.is_error, reply.structured_content
        assert (await markers(client))["excluded"]
        refused = await state(client, "include")  # raises trust, and no form can be shown
        assert refused.is_error and refused.structured_content["code"] == "approval_required"
        assert (await markers(client))["excluded"]


async def test_the_user_can_raise_trust_through_the_form(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        await state(client, "exclude")
        reply = await state(client, "include")
        assert not reply.is_error, reply.structured_content
        assert not (await markers(client))["excluded"]
        assert len(form.questions) == 1 and DOC in form.questions[0].message
        log = (await client.call_tool("kb_log", {"limit": 50})).structured_content["events"]
        event = next(e for e in log if e["kind"] == "doc.state" and e["data"]["state"] == "include")
        assert event["data"]["via"] == "elicitation" and event["actor"].startswith("mcp:")


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (types.ElicitResult(action="decline"), "declined"),
        (types.ElicitResult(action="cancel"), "cancelled"),
        (types.ElicitResult(action="accept", content={"approve": False}), "declined"),
    ],
)
async def test_a_form_the_user_does_not_accept_changes_nothing(
    daemon_home: TctHome, tmp_path: Path, reply: types.ElicitResult, reason: str
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(
        server_params(daemon_home, cwd=base), elicitation_callback=Form(reply)
    ) as client:
        await state(client, "exclude")
        answer = await state(client, "include")
        assert answer.is_error and answer.structured_content["data"]["reason"] == reason
        assert (await markers(client))["excluded"]


async def test_a_human_value_needs_the_form_and_shows_the_values(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    human = {"summary": {"value": "Mine\nline two", "source": "human"}}
    async with Client(server_params(daemon_home, cwd=base)) as client:  # no form support
        refused = await client.call_tool("doc_set_metadata", {"doc": DOC, "fields": human})
        assert refused.is_error and refused.structured_content["code"] == "approval_required"
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        reply = await client.call_tool("doc_set_metadata", {"doc": DOC, "fields": human})
        assert not reply.is_error, reply.structured_content
        text = form.questions[0].message
        first, reason = text.split("\n")  # the values stay on one line, then the reason line
        assert "summary = Mine line two" in first and reason.startswith("Reason given")
        read = await client.call_tool("doc_get", {"doc": DOC})
        assert read.structured_content["fields"]["summary"]["source"] == "human"


async def test_a_model_value_needs_no_form_and_is_validated(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    ok = {"summary": {"value": "S", "source": "excerpt", "confidence": 0.7, "producer": "m / s@1"}}
    async with Client(server_params(daemon_home, cwd=base)) as client:
        reply = await client.call_tool("doc_set_metadata", {"doc": DOC, "fields": ok})
        assert not reply.is_error, reply.structured_content
        bad = {"nope": ok["summary"]}
        error = await client.call_tool("doc_set_metadata", {"doc": DOC, "fields": bad})
        assert error.is_error and error.structured_content["code"] == "invalid_argument"
        tool = next(t for t in (await client.list_tools()).tools if t.name == "doc_set_metadata")
        assert set(tool.input_schema["properties"]) == {"doc", "fields", "reason", "kb"}


async def test_notes_memory_and_the_memory_resource(daemon_home: TctHome, tmp_path: Path) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        saved = await client.call_tool("note_save", {"kind": "note", "text": "hi", "name": "n1"})
        assert saved.structured_content["path"] == ".tct/notes/n1.md"
        assert (base / ".tct/notes/n1.md").read_text() == "hi"
        await client.call_tool("note_save", {"kind": "memory", "text": "Keep invoices in place."})
        resource = await client.read_resource("tct://kb/memory")
        text = json.loads(resource.contents[0].text)["text"]
        assert "Keep invoices in place." in text
        tool = next(t for t in (await client.list_tools()).tools if t.name == "note_save")
        assert not tool.annotations.destructive_hint and not tool.annotations.read_only_hint


async def test_analyze_prepares_a_worklist_and_serves_it_in_batches(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        started = await client.call_tool("analyze", {"depth": "L2", "model": "some-model"})
        assert not started.is_error, started.structured_content
        job = started.structured_content["job_id"]
        for _ in range(300):
            status = (await client.call_tool("job_status", {"job_id": job})).structured_content
            if status["state"] not in ("queued", "running"):
                break
            await asyncio.sleep(0.1)
        assert status["state"] == "succeeded", status
        result = status["result"]
        assert result["items"] == 4 and result["estimate"]["model"] == "some-model"
        reply = await client.call_tool("analyze", {"worklist_id": result["worklist_id"]})
        assert not reply.is_error, reply.structured_content
        batch = reply.structured_content["batch"]
        assert len(batch["items"]) == 4 and batch["source"] == "excerpt"
        assert batch["producer"] == "some-model / tct-analyse-document@1"
        bad = await client.call_tool("analyze", {"worklist_id": "wl-none"})
        assert bad.is_error and bad.structured_content["code"] == "invalid_argument"


async def test_the_profile_is_a_resource(daemon_home: TctHome, tmp_path: Path) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        resource = await client.read_resource("tct://kb/profile")
        profile = json.loads(resource.contents[0].text)
        assert profile["id"] == "generic" and profile["fields"] and profile["document_types"]
