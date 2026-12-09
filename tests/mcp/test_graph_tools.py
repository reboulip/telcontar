"""``graph_query`` and ``graph_upsert`` over MCP: a form for trust-raising items, none without one,
and the read-only tool keeps its promise."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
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


async def test_a_validated_item_needs_the_form(daemon_home: TctHome, tmp_path: Path) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    item = {"nodes": [node("Risk", status="validated")]}
    async with Client(server_params(daemon_home, cwd=base)) as client:  # no form support
        refused = await client.call_tool("graph_upsert", item)
        assert refused.is_error and refused.structured_content["code"] == "approval_required"
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        reply = await client.call_tool("graph_upsert", item)
        assert not reply.is_error, reply.structured_content
        assert len(form.questions) == 1 and "Risk" in form.questions[0].message
        plain = await client.call_tool("graph_upsert", {"nodes": [node("Cost")]})
        assert not plain.is_error and len(form.questions) == 1  # a proposal asks nothing
        log = (await client.call_tool("kb_log", {"limit": 50})).structured_content["events"]
        event = next(e for e in log if e["kind"] == "graph.upsert" and e["data"]["via"])
        assert event["data"]["via"] == "elicitation" and event["actor"].startswith("mcp:")


@pytest.mark.parametrize("answer", ["decline", "cancel"])
async def test_a_form_the_user_does_not_accept_writes_nothing(
    daemon_home: TctHome, tmp_path: Path, answer: str
) -> None:
    import mcp_types as types

    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(
        server_params(daemon_home, cwd=base),
        elicitation_callback=Form(types.ElicitResult(action=answer)),  # type: ignore[arg-type]
    ) as client:
        reply = await client.call_tool("graph_upsert", {"nodes": [node("Risk", source="human")]})
        assert reply.is_error and reply.structured_content["code"] == "approval_required"
        read = await client.call_tool("graph_query", {"cypher": "MATCH (c:Concept) RETURN c"})
        assert read.structured_content["rows"] == []


@pytest.mark.parametrize("engine", ["relate", pytest.param("ladybug", marks=pytest.mark.slow)])
async def test_every_statement_of_the_fuzz_list_is_refused_over_mcp_and_nothing_changes(
    daemon_home: TctHome, tmp_path: Path, engine: str
) -> None:
    from telcontar.core.userconfig import update_user_config
    from tests.support.cypher_fuzz import REFUSED
    from tests.support.graph import require_engine

    require_engine(engine)
    assert len(REFUSED) >= 50  # the G0 amendment asks for 50 statements
    update_user_config(daemon_home, {"graph": {"engine": engine}})
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        await client.call_tool("graph_upsert", {"nodes": [node("Risk"), node("Cost")]})
        count = "MATCH (n) RETURN count(n) AS n"
        before = (await client.call_tool("graph_query", {"cypher": count})).structured_content
        for statement, reason in REFUSED:
            reply = await client.call_tool("graph_query", {"cypher": statement})
            assert reply.is_error, statement
            assert reply.structured_content["data"]["reason"] == reason, statement
        after = (await client.call_tool("graph_query", {"cypher": count})).structured_content
        assert after["rows"] == before["rows"] and after["engine"] == engine
        named = await client.call_tool("graph_query", {"cypher": "MATCH (c:Concept) RETURN c.name"})
        assert sorted(r[0] for r in named.structured_content["rows"]) == ["Cost", "Risk"]
