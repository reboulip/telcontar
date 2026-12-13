"""``ku_upsert`` over MCP, and the absence of any way to resolve a contradiction there."""

from __future__ import annotations

from pathlib import Path

from mcp import Client

from telcontar.core.home import TctHome
from tests.mcp.conftest import server_params
from tests.mcp.test_server import _scanned_base


async def test_a_bad_unit_is_refused_and_no_tool_resolves_contradictions(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert "ku_upsert" in tools
        # a model settles one only through the user's yes in a form
        assert [n for n in tools if "contradiction" in n] == ["contradiction_resolve"]
        assert tools["ku_upsert"].annotations.read_only_hint is False
        assert set(tools["ku_upsert"].input_schema["properties"]) == {
            "units", "contradictions", "reason", "kb",
        }  # fmt: skip
        bad = {
            "type": "decision", "statement": "S.", "fragment": "sha256:" + "0" * 64 + "#p=1",
            "source": "fulltext", "producer": "m", "confidence": 0.5,
        }  # fmt: skip
        reply = await client.call_tool("ku_upsert", {"units": [bad]})
        assert reply.is_error and reply.structured_content["code"] == "invalid_argument"
        human = await client.call_tool("ku_upsert", {"units": [{**bad, "source": "human"}]})
        assert human.is_error
