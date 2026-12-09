"""``ku.upsert``, ``contradiction.list`` and ``contradiction.resolve``: a model proposes and
declares, only the user resolves, validity follows, and the graph follows the records."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.graph import require_engine
from tests.support.scan import base_of, build_tree, open_client, scan_result, start

MODEL = "mcp:test"
FRAGMENT = "sha256:" + "ab" * 32 + "#page=1"


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    require_engine("relate")
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    build_tree(base, 2)
    kb_id = await start(client, base, "is_it_project")
    await scan_result(client, kb_id)
    base_of(client, kb_id).records.upsert("fragment", FRAGMENT, {"seq": 1, "locator": "page=1"})
    return kb_id


def unit(statement: str, **extra: Any) -> dict[str, Any]:
    return {
        "type": "decision", "statement": statement, "fragment": FRAGMENT, "source": "fulltext",
        "producer": "m / skill@1", "confidence": 0.9, **extra,
    }  # fmt: skip


async def ku(
    client: InProcessClient, kb: str, *units: dict[str, Any], **rest: Any
) -> dict[str, Any]:
    return await client.engine.call(
        "ku.upsert", {"kb": kb, "units": list(units), **rest}, actor=MODEL
    )


async def two(client: InProcessClient, kb: str) -> tuple[str, str]:
    made = await ku(
        client, kb, unit("Lot 2 uses architecture A."), unit("Lot 2 uses architecture B.")
    )
    return made["units"][0]["id"], made["units"][1]["id"]


async def declare(client: InProcessClient, kb: str, a: str, b: str, **extra: Any) -> dict[str, Any]:
    item = {"ku_a": a, "ku_b": b, "why": "A and B exclude each other.", "confidence": 0.8,
            "producer": "m / skill@1", **extra}  # fmt: skip
    return await client.engine.call("ku.upsert", {"kb": kb, "contradictions": [item]}, actor=MODEL)


def stored(client: InProcessClient, kb: str, ku_id: str) -> dict[str, Any]:
    return base_of(client, kb).records.get("ku", ku_id) or {}


async def test_a_model_proposes_a_unit_with_its_provenance(
    client: InProcessClient, kb: str
) -> None:
    result = await ku(
        client, kb, unit("Lot 2 uses architecture B.", rationale="Cost.", date="2026-03-14",
                         quote="architecture B retained"),
    )  # fmt: skip
    [out] = result["units"]
    assert out["created"] and out["changed"] and out["validity"] == "in_force"
    data = stored(client, kb, out["id"])
    assert data["status"] == "proposed" and data["status_by"] == MODEL and data["at"]
    assert data["provenance"] == {
        "fragment": FRAGMENT, "quote": "architecture B retained", "source": "fulltext",
        "producer": "m / skill@1", "confidence": 0.9,
    }  # fmt: skip
    assert (data["rationale"], data["date"], data["about"]) == ("Cost.", "2026-03-14", [])


async def test_a_repeat_changes_nothing_and_a_statement_finds_its_unit(
    client: InProcessClient, kb: str
) -> None:
    first = await ku(client, kb, unit("Lot 2 uses B."))
    again = await ku(client, kb, unit("  LOT 2 uses  b. "))
    assert again["units"][0]["id"] == first["units"][0]["id"]
    assert again["units"][0]["created"] is False and again["units"][0]["changed"] is False
    assert stored(client, kb, first["units"][0]["id"])["statement"] == "Lot 2 uses B."
    log = (await client.call("kb.log", {"kb": kb}))["events"]
    assert len([e for e in log if e["kind"] == "ku.upsert"]) == 1  # the no-op wrote no event


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ({"type": "nope"}, "unknown type"),
        ({"date": "14/03/2026"}, "YYYY"),
        ({"fragment": "sha256:" + "0" * 64 + "#p=1"}, "unknown fragment"),
        ({"id": "ghost"}, "no unit has the id"),
        ({"about": ["ghost"]}, "no live concept"),
        ({"replaces": "ghost"}, "no other unit"),
    ],
)
async def test_a_bad_unit_writes_nothing(
    client: InProcessClient, kb: str, bad: dict[str, Any], message: str
) -> None:
    with pytest.raises(TctError) as caught:
        await ku(client, kb, unit("Fine."), unit("Bad.", **bad))
    assert caught.value.code == ErrorCode.invalid_argument
    assert message in caught.value.data["errors"][0]["message"]
    assert list(base_of(client, kb).records.live("ku")) == []


async def test_the_profile_adds_types_and_a_model_cannot_validate(
    client: InProcessClient, kb: str
) -> None:
    view = await client.call("kb.profile", {"kb": kb})
    assert "decision" in view["ku_types"] and "architecture_principle" in view["ku_types"]
    await ku(client, kb, unit("Use hexagonal layers.", type="architecture_principle"))
    with pytest.raises(TctError) as caught:
        await ku(client, kb, unit("X.", status="validated"))
    assert caught.value.code == ErrorCode.invalid_argument  # not in the schema: proposed|rejected
    with pytest.raises(TctError):
        await ku(client, kb, unit("Y.", source="human"))
    rejected = await ku(client, kb, unit("Z.", status="rejected"))
    assert stored(client, kb, rejected["units"][0]["id"])["status"] == "rejected"


async def test_a_unit_can_be_about_a_live_concept(client: InProcessClient, kb: str) -> None:
    concept = (
        await client.engine.call(
            "graph.upsert",
            {"kb": kb, "nodes": [{"type": "concept", "label": "Lot 2", "source": "fulltext",
                                  "producer": "m"}]},
            actor=MODEL,
        )
    )["nodes"][0]["id"]  # fmt: skip
    made = await ku(client, kb, unit("Lot 2 uses B.", about=[concept]))
    assert stored(client, kb, made["units"][0]["id"])["about"] == [concept]
    rows = await client.call(
        "graph.query",
        {"kb": kb, "cypher": "MATCH (k:KnowledgeUnit)-[:ABOUT]->(c:Concept) RETURN c.id"},
    )
    assert rows["rows"] == [[concept]]


async def test_replaces_marks_the_old_unit_replaced_and_the_graph_agrees(
    client: InProcessClient, kb: str
) -> None:
    old = (await ku(client, kb, unit("Lot 2 uses A.")))["units"][0]["id"]
    await client.call("graph.query", {"kb": kb, "cypher": "MATCH (n) RETURN count(*)"})  # builds
    new = (await ku(client, kb, unit("Lot 2 uses B.", replaces=old)))["units"][0]["id"]
    assert stored(client, kb, old)["validity"] == "replaced"
    assert stored(client, kb, old)["replaced_by"] == new
    assert stored(client, kb, new)["validity"] == "in_force"
    rows = await client.call(
        "graph.query",
        {
            "kb": kb,
            "cypher": "MATCH (a:KnowledgeUnit)-[:REPLACES]->(b:KnowledgeUnit) RETURN a.id, b.id",
        },
    )
    assert rows["rows"] == [[new, old]]
    validity = await client.call(
        "graph.query",
        {
            "kb": kb,
            "cypher": "MATCH (k:KnowledgeUnit {id: $i}) RETURN k.validity",
            "params": {"i": old},
        },
    )
    assert validity["rows"] == [["replaced"]]  # the old node was refreshed in place
    handle = base_of(client, kb)
    seen = handle.graph.dump()
    handle.graph.rebuild()
    assert handle.graph.dump() == seen


async def test_a_contradiction_marks_both_units_and_is_found_again_without_change(
    client: InProcessClient, kb: str
) -> None:
    a, b = await two(client, kb)
    await client.call("graph.query", {"kb": kb, "cypher": "MATCH (n) RETURN count(*)"})
    made = await declare(client, kb, b, a, proposed_rule="most_recent", proposed_winner=a)
    [out] = made["contradictions"]
    assert out == {
        "id": "|".join(sorted((a, b))),
        "status": "open",
        "created": True,
        "changed": True,
    }
    assert stored(client, kb, a)["validity"] == stored(client, kb, b)["validity"] == "contradicted"
    again = await declare(client, kb, a, b, proposed_rule="most_recent", proposed_winner=a)
    assert again["contradictions"][0]["changed"] is False
    rows = await client.call(
        "graph.query",
        {"kb": kb, "cypher": "MATCH (k:KnowledgeUnit) RETURN k.validity ORDER BY k.id"},
    )
    assert rows["rows"] == [["contradicted"], ["contradicted"]]
    handle = base_of(client, kb)
    seen = handle.graph.dump()
    handle.graph.rebuild()
    assert handle.graph.dump() == seen
    listed = await client.call("contradiction.list", {"kb": kb})
    assert listed["count"] == 1 and {k["id"] for k in listed["items"][0]["kus"]} == {a, b}
    assert listed["items"][0]["proposed"] == {"rule": "most_recent", "winner": a}


@pytest.mark.parametrize("bad", [{"ku_b": "SAME"}, {"ku_b": "ghost"}, {"proposed_winner": "ghost"}])
async def test_a_bad_contradiction_is_refused(
    client: InProcessClient, kb: str, bad: dict[str, Any]
) -> None:
    a, b = await two(client, kb)
    item = {"ku_a": a, "ku_b": b, "why": "x", "confidence": 0.5, "producer": "m"}
    item |= {k: (a if v == "SAME" else v) for k, v in bad.items()}
    with pytest.raises(TctError) as caught:
        await client.engine.call("ku.upsert", {"kb": kb, "contradictions": [item]}, actor=MODEL)
    assert caught.value.code == ErrorCode.invalid_argument


async def test_a_unit_in_an_open_contradiction_cannot_be_replaced(
    client: InProcessClient, kb: str
) -> None:
    a, b = await two(client, kb)
    await declare(client, kb, a, b)
    with pytest.raises(TctError) as caught:
        await ku(client, kb, unit("Lot 2 uses C.", replaces=a))
    assert "open contradiction" in caught.value.data["errors"][0]["message"]


async def test_only_the_user_resolves_a_contradiction(client: InProcessClient, kb: str) -> None:
    a, b = await two(client, kb)
    cid = (await declare(client, kb, a, b))["contradictions"][0]["id"]
    ask = {"kb": kb, "id": cid, "outcome": "winner", "winner": a, "justification": "A is newer."}
    with pytest.raises(TctError) as caught:
        await client.engine.call("contradiction.resolve", ask, actor=MODEL)
    assert caught.value.code == ErrorCode.approval_required
    assert stored(client, kb, a)["validity"] == "contradicted"
    done = await client.engine.call("contradiction.resolve", ask, actor="cli")
    assert done["changed"] is True
    assert stored(client, kb, a)["validity"] == "in_force"
    assert (
        stored(client, kb, b)["validity"] == "replaced"
        and stored(client, kb, b)["replaced_by"] == a
    )
    record = base_of(client, kb).records.get("contradiction", cid) or {}
    assert record["status"] == "resolved"
    assert (
        record["resolution"]["by"] == "user"
        and record["resolution"]["justification"] == "A is newer."
    )
    again = await client.engine.call("contradiction.resolve", ask, actor="cli")
    assert again["changed"] is False
    redeclared = await declare(client, kb, a, b)  # a model cannot reopen a resolved pair
    assert redeclared["contradictions"][0] | {"changed": False} == {
        "id": cid, "status": "resolved", "created": False, "changed": False,
    }  # fmt: skip
    assert (await client.call("contradiction.list", {"kb": kb}))["count"] == 0
    assert (await client.call("contradiction.list", {"kb": kb, "status": "all"}))["count"] == 1
    handle = base_of(client, kb)
    await client.call("graph.query", {"kb": kb, "cypher": "MATCH (n) RETURN count(*)"})
    seen = handle.graph.dump()
    handle.graph.rebuild()
    assert handle.graph.dump() == seen


async def test_keeping_both_puts_both_units_back_in_force(client: InProcessClient, kb: str) -> None:
    a, b = await two(client, kb)
    cid = (await declare(client, kb, a, b))["contradictions"][0]["id"]
    await client.engine.call(
        "contradiction.resolve",
        {"kb": kb, "id": cid, "outcome": "both_valid", "justification": "Two scopes."},
        actor="cli",
    )
    assert stored(client, kb, a)["validity"] == stored(client, kb, b)["validity"] == "in_force"


@pytest.mark.parametrize(
    "bad", [{"outcome": "winner"}, {"outcome": "winner", "winner": "ghost"},
            {"outcome": "both_valid", "winner": "A"}],
)  # fmt: skip
async def test_a_bad_resolution_changes_nothing(
    client: InProcessClient, kb: str, bad: dict[str, Any]
) -> None:
    a, b = await two(client, kb)
    cid = (await declare(client, kb, a, b))["contradictions"][0]["id"]
    bad = {k: (a if v == "A" else v) for k, v in bad.items()}
    with pytest.raises(TctError) as caught:
        await client.engine.call(
            "contradiction.resolve", {"kb": kb, "id": cid, "justification": "x", **bad}, actor="cli"
        )
    assert caught.value.code == ErrorCode.invalid_argument
    assert (base_of(client, kb).records.get("contradiction", cid) or {})["status"] == "open"
