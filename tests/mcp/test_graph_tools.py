"""``graph_query`` and ``graph_upsert`` over MCP: a trust-raising item is the user's word relayed
from the chat, with no form (Gate G4, AL10), and the read-only tool keeps its promise."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp import Client

from telcontar.core.home import TctHome
from tests.mcp.conftest import server_params
from tests.mcp.test_approval import Form, accept
from tests.mcp.test_server import _scanned_base

PROV = {"source": "fulltext", "producer": "m / skill@1", "confidence": 0.9}


def node(label: str, **extra: Any) -> dict[str, Any]:
    return {"type": "concept", "label": label, **PROV, **extra}


async def test_a_model_proposes_and_reads_back_through_the_tools(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        reply = await client.call_tool("graph_upsert", {"nodes": [node("Risk")]})
        assert not reply.is_error, reply.structured_content
        assert reply.structured_content["nodes"][0]["created"] is True
        read = await client.call_tool(
            "graph_query", {"cypher": "MATCH (c:Concept) RETURN c.name AS name"}
        )
        assert not read.is_error, read.structured_content
        assert read.structured_content["rows"] == [["Risk"]]
        bad = await client.call_tool("graph_query", {"cypher": "MATCH (n) DETACH DELETE n"})
        assert bad.is_error and bad.structured_content["data"]["reason"] == "write_clause"
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools["graph_upsert"].input_schema["properties"]) == {
            "nodes", "relations", "reason", "kb",
        }  # fmt: skip
        assert tools["graph_query"].annotations.read_only_hint is True
        assert tools["graph_upsert"].annotations.read_only_hint is False


async def test_a_validated_item_is_the_users_word_relayed_with_no_form(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    item = {"nodes": [node("Risk", status="validated")]}
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        reply = await client.call_tool("graph_upsert", item)
        assert not reply.is_error, reply.structured_content
        plain = await client.call_tool("graph_upsert", {"nodes": [node("Cost")]})
        assert not plain.is_error and form.questions == []  # Gate G4 (AL10): no form
        log = (await client.call_tool("kb_log", {"limit": 50})).structured_content["events"]
        event = next(e for e in log if e["kind"] == "graph.upsert" and e["data"]["via"])
        assert event["data"]["via"] == "chat" and event["actor"].startswith("mcp:")
