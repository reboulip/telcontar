from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.projection import project_all
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path):
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    for name in ("plan v2", "plan v1", "note"):
        put(tmp_path / "base", f"in/{name}.txt", f"the {name}")
    kb_id = await start(client, tmp_path / "base")
    await scan_result(client, kb_id)
    return kb_id


def plan_bundle(**extra: Any) -> dict[str, Any]:
    return {
        "subject": "The plan",
        "members": [
            {"doc": "in/plan v2.txt", "role": "canonical"},
            {"doc": "in/plan v1.txt", "role": "superseded", "why": "older"},
        ],
        "relations": [{"type": "SUPERSEDES", "from": "in/plan v2.txt", "to": "in/plan v1.txt"}],
        **extra,
    }


def unit(client: InProcessClient, kb: str, doc_id: str, ku_id: str, statement: str) -> None:
    records = base_of(client, kb).records
    content = records.get("doc", doc_id)["content_id"]
    records.upsert(
        "ku",
        ku_id,
        {"type": "decision", "statement": statement, "provenance": {"fragment": f"{content}#0"}},
    )


async def model(client: InProcessClient, method: str, wire: dict[str, Any]) -> Any:
    return await client.engine.call(method, wire, actor="mcp:test")


async def test_a_bundle_is_recorded_once_and_read_with_what_follows_from_it(
    client: InProcessClient, kb: str
) -> None:
    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    assert made["created"] and made["changed"]
    again = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    assert (again["bundle_id"], again["created"], again["changed"]) == (
        made["bundle_id"],
        False,
        False,
    )

    shown = await client.call("bundle.get", {"kb": kb, "bundle_id": made["bundle_id"]})
    by_role = {m["role"]: m for m in shown["members"]}
    assert by_role["superseded"]["action"] == "archive" and by_role["canonical"]["action"] == "keep"
    assert by_role["superseded"]["version"] == "v1"
    [link] = shown["relations"]
    assert (link["type"], link["status"]) == ("SUPERSEDES", "proposed")
    rows = project_all(base_of(client, kb).records).rels[("MEMBER_OF", "Document", "Bundle")]
    assert sorted(r["role"] for r in rows) == ["canonical", "superseded"]
    found = await client.call(
        "graph.query",
        {"kb": kb, "cypher": "MATCH (d:Document)-[m:MEMBER_OF]->(b:Bundle) RETURN b.name"},
    )
    assert len(found["rows"]) == 2


async def test_a_wrong_bundle_writes_nothing(client: InProcessClient, kb: str) -> None:
    lone = plan_bundle(relations=[])  # superseded by what?
    two = plan_bundle(
        members=[{"doc": "in/note.txt", "role": "canonical"}, {"doc": "no", "role": "canonical"}]
    )
    for wire in (lone, two):
        with pytest.raises(TctError) as caught:
            await client.call("bundle.upsert", {"kb": kb, **wire})
        assert caught.value.data and caught.value.data["errors"]
    assert not list(base_of(client, kb).records.live("bundle"))


async def test_what_the_user_validated_is_not_changed_by_a_model(
    client: InProcessClient, kb: str
) -> None:
    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    with pytest.raises(TctError) as caught:
        await model(client, "bundle.upsert", {"kb": kb, **plan_bundle(status="validated")})
    assert caught.value.code == ErrorCode.approval_required
    await client.call("bundle.upsert", {"kb": kb, **plan_bundle(status="validated")})
    with pytest.raises(TctError) as caught:
        await model(
            client, "bundle.upsert", {"kb": kb, "bundle_id": made["bundle_id"], "subject": "x"}
        )
    assert caught.value.code == ErrorCode.approval_required


async def test_a_contradiction_of_a_bundle_is_arbitrated_by_the_user_only(
    client: InProcessClient, kb: str
) -> None:
    note = {"doc": "in/note.txt", "role": "complementary"}  # read too, unlike the old version
    bundle = {**plan_bundle(), "members": [*plan_bundle()["members"], note]}
    made = await client.call("bundle.upsert", {"kb": kb, **bundle})
    wire = {"kb": kb, "bundle_id": made["bundle_id"]}
    members = (await client.call("bundle.get", wire))["members"]
    unit(client, kb, members[0]["doc_id"], "KA", "we go in May")
    unit(client, kb, members[2]["doc_id"], "KB", "we go in June")
    records = base_of(client, kb).records
    records.upsert("contradiction", "KA|KB", {"kus": ["KA", "KB"], "status": "open"})
    records.upsert("contradiction", "KC|KD", {"kus": ["KC", "KD"], "status": "open"})

    [clash] = (await client.call("bundle.get", wire))["contradictions"]
    assert [k["statement"] for k in clash["kus"]] == ["we go in May", "we go in June"]
    resolve = {
        "kb": kb,
        "id": clash["id"],
        "outcome": "winner",
        "winner": "KA",
        "justification": "j",
    }
    with pytest.raises(TctError) as caught:
        await model(client, "contradiction.resolve", resolve)
    assert caught.value.code == ErrorCode.approval_required
    with pytest.raises(TctError):  # not one of this bundle
        await client.call(
            "contradiction.resolve",
            {**resolve, "id": "KC|KD", "outcome": "both_valid", "winner": None,
             "bundle_id": made["bundle_id"]},
        )  # fmt: skip
    await model(client, "contradiction.resolve", {**resolve, "via": "elicitation"})
    shown = await client.call("bundle.get", wire)  # settled: no longer shown, only counted
    assert (shown["contradictions"], shown["others"]) == ([], 1)
    listed = await client.call("contradiction.list", {"kb": kb, "status": "all", "id": clash["id"]})
    [settled] = listed["items"]
    assert (settled["status"], settled["resolution"]["winner"]) == ("resolved", "KA")


async def test_the_view_saves_roles_and_settles_as_the_user(
    client: InProcessClient, kb: str
) -> None:
    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    asked = {"kb": kb, "view": "bundle", "id": made["bundle_id"]}
    token = (await model(client, "view.token", {**asked, "scope": "bridge"}))["token"]
    shown = (await model(client, "view.load", asked))["data"]
    members = [{"doc": m["doc_id"], "role": m["role"]} for m in shown["members"]]
    args = {"members": members, "status": "validated"}
    saved = await model(
        client, "view.act", {**asked, "action": "save", "args": args, "token": token}
    )
    assert saved["data"]["status"] == "validated"
    assert [m["why"] for m in saved["data"]["members"]] == [None, "older"]
    record = base_of(client, kb).records.get("bundle", made["bundle_id"])
    assert record["status_by"] == "view" and record["producer"].startswith("mcp:")
    with pytest.raises(TctError) as caught:  # without the view's token it is just the model
        await model(client, "view.act", {**asked, "action": "save", "args": args})
    assert caught.value.code == ErrorCode.approval_required


async def test_the_one_the_user_says_to_read_is_no_longer_superseded(
    client: InProcessClient, kb: str
) -> None:
    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    wire = {"kb": kb, "bundle_id": made["bundle_id"]}
    shown = await client.call("bundle.get", wire)
    new, old = (m["doc_id"] for m in shown["members"])
    assert [(r["from"], r["to"]) for r in shown["relations"]] == [(new, old)]
    swapped = {
        **wire,
        "members": [{"doc": new, "role": "superseded"}, {"doc": old, "role": "canonical"}],
        "relations": [{"type": "SUPERSEDES", "from": old, "to": new}],
    }
    await client.call("bundle.upsert", swapped)
    [link] = (await client.call("bundle.get", wire))["relations"]
    assert (link["from"], link["to"]) == (old, new)


async def test_a_users_no_holds_and_a_model_cannot_bring_the_link_back(
    client: InProcessClient, kb: str
) -> None:
    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    wire = {"kb": kb, "bundle_id": made["bundle_id"]}
    await client.call("bundle.upsert", {**wire, "status": "rejected"})
    assert not (await client.call("bundle.get", wire))["relations"]
    again = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    assert again["created"]  # a new proposal is allowed, the refused link stays refused
    shown = await client.call("bundle.get", {"kb": kb, "bundle_id": again["bundle_id"]})
    assert not shown["relations"]


async def test_a_member_that_only_completes_is_no_longer_superseded(
    client: InProcessClient, kb: str
) -> None:
    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    wire = {"kb": kb, "bundle_id": made["bundle_id"]}
    new, old = (m["doc_id"] for m in (await client.call("bundle.get", wire))["members"])
    members = [{"doc": new, "role": "canonical"}, {"doc": old, "role": "complementary"}]
    await client.call("bundle.upsert", {**wire, "members": members})
    assert not (await client.call("bundle.get", wire))["relations"]


async def test_a_bundle_stays_editable_once_a_member_is_gone(
    client: InProcessClient, kb: str
) -> None:
    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    (base_of(client, kb).root / "in/plan v1.txt").rename(base_of(client, kb).root.parent / "gone")
    await scan_result(client, kb)
    wire = {"kb": kb, "bundle_id": made["bundle_id"]}
    members = [
        {"doc": m["doc_id"], "role": m["role"]}
        for m in (await client.call("bundle.get", wire))["members"]
    ]
    await client.call("bundle.upsert", {**wire, "members": members, "status": "validated"})
    assert (await client.call("bundle.get", wire))["status"] == "validated"


async def test_a_model_cannot_supersede_the_one_to_read_nor_quote_a_made_up_source(
    client: InProcessClient, kb: str
) -> None:
    fake = plan_bundle()
    fake["relations"][0]["evidence"] = [{"fragment": "sha256:made-up#0", "quote": "q"}]
    with pytest.raises(TctError) as caught:
        await model(client, "bundle.upsert", {"kb": kb, **fake})
    assert "unknown fragment" in str(caught.value.data)

    made = await model(client, "bundle.upsert", {"kb": kb, **plan_bundle()})
    wire = {"kb": kb, "bundle_id": made["bundle_id"]}
    new, old = (m["doc_id"] for m in (await client.call("bundle.get", wire))["members"])
    swapped = {
        **wire,
        "members": [{"doc": new, "role": "superseded"}, {"doc": old, "role": "canonical"}],
        "relations": [{"type": "SUPERSEDES", "from": old, "to": new}],
    }
    await model(client, "bundle.upsert", swapped)  # the model corrects itself
    [link] = (await client.call("bundle.get", wire))["relations"]
    assert (link["from"], link["to"]) == (old, new)
