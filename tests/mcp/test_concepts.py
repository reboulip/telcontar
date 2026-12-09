"""The glossary and concept resources, and the form a weak merge asks for."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp import Client

from telcontar.core.home import TctHome
from tests.mcp.conftest import server_params
from tests.mcp.test_approval import Form, accept
from tests.mcp.test_server import _scanned_base

PROV = {"source": "fulltext", "producer": "m / skill@1", "confidence": 0.9}


def concept(label: str, **extra: Any) -> dict[str, Any]:
    return {"type": "concept", "label": label, **PROV, **extra}


async def test_the_resources_serve_the_glossary_and_a_concept(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        made = await client.call_tool(
            "graph_upsert", {"nodes": [concept("Risk", aliases=["Hazard"], status="validated")]}
        )
        assert not made.is_error, made.structured_content
        node = made.structured_content["nodes"][0]["id"]
        glossary = json.loads((await client.read_resource("tct://kb/glossary")).contents[0].text)
        assert [c["pref_label"] for c in glossary["concepts"]] == ["Risk"]
        assert glossary["concepts"][0]["alt_labels"] == ["Hazard"]
        one = json.loads((await client.read_resource(f"tct://concept/{node}")).contents[0].text)
        assert one["id"] == node and one["status"] == "validated"


async def test_a_weak_merge_asks_the_user_and_a_sure_one_does_not(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        ids = []
        for label in ("A", "B", "C"):
            made = await client.call_tool("graph_upsert", {"nodes": [concept(label)]})
            ids.append(made.structured_content["nodes"][0]["id"])
        assert form.questions == []
        sure = {"type": "concept", "id": ids[0], "merge_into": ids[1], "merge_confidence": 0.9}
        reply = await client.call_tool("graph_upsert", {"nodes": [{**sure, **PROV}]})
        assert not reply.is_error and form.questions == []
        weak = {"type": "concept", "id": ids[2], "merge_into": ids[1], "merge_confidence": 0.5}
        reply = await client.call_tool("graph_upsert", {"nodes": [{**weak, **PROV}]})
        assert not reply.is_error, reply.structured_content
        assert len(form.questions) == 1
    async with Client(server_params(daemon_home, cwd=base)) as client:  # no form support
        unmerge = {"type": "concept", "id": ids[2], "unmerge": True, **PROV}
        refused = await client.call_tool("graph_upsert", {"nodes": [unmerge]})
        assert refused.is_error and refused.structured_content["code"] == "approval_required"
