"""``graph.subgraph`` and the subgraph view (AL4): the cited nodes and their neighbours, read-only,
on both engines; a click opens a record as the user, with the view's token."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands.subgraph import ids_of, seed_of
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.userconfig import UserConfig, update_user_config
from tests.support.graph import require_engine
from tests.support.scan import build_tree, open_client, scan_result, start

MODEL = "mcp:test"


@pytest.fixture(params=["relate", "ladybug"])
async def client(tct_home: Path, request: pytest.FixtureRequest) -> AsyncIterator[InProcessClient]:
    require_engine(request.param)
    update_user_config(TctHome(tct_home), {"graph": {"engine": request.param}})
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    build_tree(tmp_path / "base", 3)
    kb_id = await start(client, tmp_path / "base")
    await scan_result(client, kb_id)
    return kb_id


async def docs(client: InProcessClient, kb: str) -> dict[str, str]:
    listed = await client.call("doc.list", {"kb": kb, "limit": 10})
    return {d["doc_id"]: d["path"] for d in listed["items"]}


def test_a_seed_is_short_and_checked() -> None:
    assert ids_of(seed_of(["A", "B", "A"])) == ["A", "B"]
    for bad in ([], ["x"] * 0 + [str(n) for n in range(51)], ["x" * 2001], [""]):
        with pytest.raises(TctError) as caught:
            seed_of(bad)
        assert caught.value.code == ErrorCode.invalid_argument
    for damaged in ("%%%", "eyJhIjoxfQ"):  # not base64; a JSON object, not a list
        with pytest.raises(TctError):
            ids_of(damaged)


async def test_the_cited_nodes_come_with_their_neighbours(client: InProcessClient, kb: str) -> None:
    found = await docs(client, kb)
    cited = sorted(found)[:1] + ["NOT-IN-THE-GRAPH"]
    shown = await client.call("graph.subgraph", {"kb": kb, "seed": seed_of(cited)})
    ids = {n["id"] for n in shown["nodes"]}
    assert cited[0] in ids and "NOT-IN-THE-GRAPH" not in ids
    assert shown["seeds"] == cited and not shown["truncated"]
    assert all(r["src"] in ids and r["dst"] in ids for r in shown["relations"])
    [node] = [n for n in shown["nodes"] if n["id"] == cited[0]]
    assert node["label"] == "Document"


async def test_a_link_to_a_cited_file_shows_its_document(client: InProcessClient, kb: str) -> None:
    [(doc, path), *_] = sorted((await docs(client, kb)).items())
    uri = (await client.call("doc.text", {"kb": kb, "doc": doc}))["uri"]
    assert uri.startswith("file:///") and uri.endswith(path.rsplit("/", 1)[-1])
    shown = await client.call("graph.subgraph", {"kb": kb, "seed": seed_of([uri])})
    assert shown["seeds"] == [doc] and doc in {n["id"] for n in shown["nodes"]}
    for outside in ("file:///etc/passwd", uri + "/../../../../etc/passwd"):
        with pytest.raises(TctError) as caught:
            await client.call("graph.subgraph", {"kb": kb, "seed": seed_of([outside])})
        assert caught.value.code == ErrorCode.invalid_argument


async def test_a_runtime_that_may_not_read_documents_gets_no_names(
    client: InProcessClient, kb: str
) -> None:
    found = await docs(client, kb)
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    wire = {"kb": kb, "seed": seed_of(sorted(found))}
    own = await client.engine.call("graph.subgraph", wire, actor="cli")
    hidden = await client.engine.call("graph.subgraph", wire, actor=MODEL)
    assert any("name" in n["properties"] for n in own["nodes"] if n["label"] == "Document")
    assert not any("name" in n["properties"] for n in hidden["nodes"] if n["label"] == "Document")


async def test_a_click_opens_a_record_with_the_views_token_only(
    client: InProcessClient, kb: str
) -> None:
    found = await docs(client, kb)
    doc = sorted(found)[0]
    asked = {"kb": kb, "view": "subgraph", "id": seed_of([doc])}
    loaded = await client.engine.call("view.load", asked, actor=MODEL)
    assert doc in {n["id"] for n in loaded["data"]["nodes"]}
    act = {**asked, "action": "doc", "args": {"doc": doc}}
    with pytest.raises(TctError) as caught:  # the model cannot act for the view
        await client.engine.call("view.act", act, actor=MODEL)
    assert caught.value.code == ErrorCode.approval_required
    token = (await client.engine.call("view.token", {**asked, "scope": "bridge"}, actor=MODEL))[
        "token"
    ]
    opened = await client.engine.call("view.act", {**act, "token": token}, actor=MODEL)
    assert opened["data"] == {} and opened["opened"]["path"] == found[doc]
    with pytest.raises(TctError):  # a view may send only the arguments its action declares
        await client.engine.call(
            "view.act", {**act, "args": {"doc": doc, "max_chars": 5}, "token": token}, actor=MODEL
        )


async def test_the_names_to_browse_from_open_in_the_graph(client: InProcessClient, kb: str) -> None:
    item = {"source": "fulltext", "producer": "m", "confidence": 0.9}
    wire = {
        "kb": kb,
        "nodes": [
            {"type": "concept", "label": "Comité de pilotage", "aliases": ["COPIL"], **item},
            {"type": "person", "label": "Ann", **item},
            {"type": "event", "label": "Kick-off", **item},
        ],
    }
    await client.call("graph.upsert", wire)
    found = await client.call("graph.names", {"kb": kb})
    assert [(n["label"], n["name"], n["aliases"]) for n in found["names"]] == [
        ("Person", "Ann", []),
        ("Concept", "Comité de pilotage", ["COPIL"]),
    ]
    shown = await client.call("graph.subgraph", {"kb": kb, "seed": found["names"][1]["seed"]})
    assert [n["label"] for n in shown["nodes"]] == ["Concept"]
