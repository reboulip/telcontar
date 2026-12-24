"""Bundles over MCP: what the user decides is asked in a form (AK2)."""

from __future__ import annotations

import json
from pathlib import Path

from mcp import Client
from mcp import types

from telcontar.core.home import TctHome
from tests.mcp.conftest import server_params
from tests.mcp.test_approval import Form, accept
from tests.mcp.test_server import _scanned_base

SECRET_WHY = "the older one"


async def test_a_validation_and_an_arbitration_are_confirmed_in_a_form(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(types.ElicitResult(action="decline"))
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        listed = (await client.call_tool("doc_list", {})).structured_content["items"]
        new, old = (d["doc_id"] for d in listed[:2])
        paths = {d["doc_id"]: d["path"] for d in listed}
        wire = {
            "subject": "One subject",
            "members": [
                {"doc": new, "role": "canonical"},
                {"doc": old, "role": "superseded", "why": SECRET_WHY},
            ],
            "relations": [{"type": "SUPERSEDES", "from": new, "to": old}],
        }
        proposed = await client.call_tool("bundle_upsert", wire)
        assert not proposed.is_error, proposed.structured_content
        assert not form.questions
        bundle_id = proposed.structured_content["bundle_id"]

        unnamed = await client.call_tool("bundle_upsert", {**wire, "status": "validated"})
        assert unnamed.structured_content["code"] == "invalid_argument" and not form.questions
        wire = {**wire, "bundle_id": bundle_id}
        refused = await client.call_tool("bundle_upsert", {**wire, "status": "validated"})
        assert refused.is_error
        [question] = form.questions
        assert all(paths[doc] in question.message for doc in (new, old))

        form.reply = accept()
        agreed = await client.call_tool("bundle_upsert", {**wire, "status": "validated"})
        assert not agreed.is_error, agreed.structured_content

        long = "word " * 700 + "the last words"
        only = [{"doc": new, "role": "canonical"}, {"doc": old, "role": "complementary"}]
        form.reply = types.ElicitResult(action="decline")
        changed = {
            "bundle_id": bundle_id,
            "members": only,
            "synthesis": long,
            "status": "validated",
        }
        assert (await client.call_tool("bundle_upsert", changed)).is_error
        said = form.questions[-1].message
        assert "the last words" in said  # the whole synthesis is shown
        assert f"no longer recorded: {paths[new]} SUPERSEDES {paths[old]}" in said
        form.reply = accept()
        # agreed: the old one is a complement, read too, so what it says against the new matters
        assert not (await client.call_tool("bundle_upsert", changed)).is_error

        fragments = []
        for doc in (new, old):
            text = (await client.call_tool("doc_text", {"doc": doc})).structured_content
            fragments.append(text["fragments"][0]["fragment_id"])
        declared = await client.call_tool(
            "ku_upsert",
            {
                "units": [
                    {
                        "type": "decision",
                        "statement": f"we go in {month}",
                        "source": "fulltext",
                        "fragment": fragment,
                        "quote": "x",
                        "producer": "test",
                        "confidence": 0.9,
                    }
                    for month, fragment in zip(("May", "June"), fragments, strict=True)
                ]
            },
        )
        assert not declared.is_error, declared.content
        may, june = (u["id"] for u in declared.structured_content["units"])
        clash = await client.call_tool(
            "ku_upsert",
            {
                "contradictions": [
                    {
                        "ku_a": may,
                        "ku_b": june,
                        "why": "two dates",
                        "confidence": 0.9,
                        "producer": "test",
                    }
                ]
            },
        )
        assert not clash.is_error, clash.structured_content

        resource = await client.read_resource(f"tct://bundle/{bundle_id}")
        [found] = json.loads(resource.contents[0].text)["contradictions"]
        decision = {
            "id": found["id"],
            "outcome": "winner",
            "winner": may,
            "justification": "signed",
        }

        form.reply = types.ElicitResult(action="decline")
        assert (await client.call_tool("contradiction_resolve", decision)).is_error
        assert "we go in May" in form.questions[-1].message
        assert "we go in June" in form.questions[-1].message

        form.reply = accept()
        settled = await client.call_tool("contradiction_resolve", decision)
        assert not settled.is_error, settled.structured_content
        assert settled.structured_content["winner"] == may


async def test_without_forms_neither_is_possible(daemon_home: TctHome, tmp_path: Path) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        reply = await client.call_tool(
            "contradiction_resolve",
            {"id": "a|b", "outcome": "both_valid", "justification": "j"},
        )
        assert reply.is_error
        assert reply.structured_content["code"] == "approval_required"
