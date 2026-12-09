"""The dialogue journey over MCP: ``search`` finds units and nodes, a correction is seen by the next
question, a replaced thing is marked, and the ``ask`` prompt and subgraph view are there."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp import Client

from telcontar.core.home import TctHome
from tests.mcp.conftest import server_params
from tests.mcp.test_server import _scanned_base

PROV = {"source": "fulltext", "producer": "m / skill@1", "confidence": 0.9}


async def data(client: Client, tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    reply = await client.call_tool(tool, args or {})
    assert not reply.is_error, (tool, reply.structured_content)
    return dict(reply.structured_content)


async def two_docs(client: Client) -> tuple[dict[str, Any], dict[str, Any]]:
    listed = (await data(client, "doc_list"))["items"]
    docs = []
    for item in sorted(listed, key=lambda i: i["path"])[:2]:
        text = await data(client, "doc_text", {"doc": item["doc_id"]})
        docs.append(
            {
                "doc_id": item["doc_id"],
                "path": item["path"],
                "fragment": text["fragments"][0]["fragment_id"],
            }
        )
    return docs[0], docs[1]


def unit(statement: str, fragment: str, **extra: Any) -> dict[str, Any]:
    return {"type": "decision", "statement": statement, "fragment": fragment, "quote": "content",
            **PROV, **extra}  # fmt: skip


async def test_a_question_finds_the_unit_and_a_replaced_one_is_marked(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        old, new = await two_docs(client)
        first = await data(
            client, "ku_upsert", {"units": [unit("Lot 7 uses Zorglub A.", old["fragment"])]}
        )
        old_id = first["units"][0]["id"]
        await data(
            client,
            "ku_upsert",
            {"units": [unit("Lot 7 uses Zorglub B.", new["fragment"], replaces=old_id)]},
        )
        hits = (await data(client, "search", {"query": "zorglub lot", "mode": "any"}))["hits"]
        units = {h["node_id"]: h for h in hits if h["kind"] == "ku"}
        assert len(units) == 2
        replaced = units[old_id]
        assert replaced["validity"] == "replaced" and replaced["superseded_by"] in units
        current = units[replaced["superseded_by"]]
        assert current["validity"] == "in_force" and current["path"] == new["path"]
        assert current["fragment_id"] == new["fragment"]


async def test_a_correction_is_seen_by_the_next_question_and_the_view_draws_it(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        old, new = await two_docs(client)
        await data(client, "doc_text", {"doc": old["doc_id"]})
        before = (await data(client, "search", {"query": "content"}))["hits"]
        assert all(h["superseded_by"] is None for h in before)
        await data(client, "graph_upsert", {"relations": [
            {"type": "SUPERSEDES", "from": new["doc_id"], "to": old["doc_id"], **PROV,
             "evidence": [{"fragment": new["fragment"], "quote": "content"}]},
        ]})  # fmt: skip
        after = (await data(client, "search", {"query": "content", "limit": 100}))["hits"]
        old_hits = [
            h for h in after if h.get("doc_id") == old["doc_id"] and h["kind"] == "fragment"
        ]
        assert old_hits and all(h["superseded_by"] == new["doc_id"] for h in old_hits)
        asked = await data(client, "graph_query", {
            "cypher": "MATCH (n:Document)-[r:SUPERSEDES]->(o:Document) WHERE o.id IN $ids RETURN n, r, o",
            "params": {"ids": [old["doc_id"]]}, "view": "mermaid",
        })  # fmt: skip
        assert (
            asked["rows"]
            and asked["view_text"].startswith("graph LR")
            and "-->|SUPERSEDES|" in asked["view_text"]
        )
        paths = await data(client, "graph_query", {
            "cypher": "MATCH p = (n:Document)-[:SUPERSEDES]->(o:Document) RETURN p LIMIT 5", "view": "paths",
        })  # fmt: skip
        assert "-[SUPERSEDES]->" in paths["view_text"]
        plain = await data(
            client, "graph_query", {"cypher": "MATCH (d:Document) RETURN d.id LIMIT 1"}
        )
        assert plain["view_text"] is None


async def test_the_ask_prompt_takes_a_question_and_names_only_real_tools(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        listed = {p.name: p for p in (await client.list_prompts()).prompts}
        assert {a.name for a in listed["ask"].arguments} == {"question", "instructions"}
        got = await client.get_prompt("ask", {"question": "Who decided lot 7?"})
        text = got.messages[0].content.text
        assert "Who decided lot 7?" in text and "tct-dialogue" in text and "mode any" in text
        assert "graph_query" in text and "superseded_by" in text
        schema = {t.name: t for t in (await client.list_tools()).tools}
        assert "mode" in schema["search"].input_schema["properties"]
        assert "view" in schema["graph_query"].input_schema["properties"]
        assert json.loads(json.dumps(schema["search"].input_schema))  # still plain JSON
