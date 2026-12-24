"""``view.load`` and ``view.act``: a model cannot act without the token of the view."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.plans import make_plan, preview, stored
from tests.support.scan import build_tree, open_client, put, scan_result, start

MODEL = "mcp:model"


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def plan(client: InProcessClient, tmp_path: Path) -> tuple[str, str]:
    base = tmp_path / "base"
    build_tree(base, 4)
    kb = await start(client, base)
    await scan_result(client, kb)
    ops = [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Archive"}]
    return kb, await make_plan(client, kb, ops)


async def test_a_view_loads_and_only_its_token_lets_a_model_approve(
    client: InProcessClient, plan: tuple[str, str]
) -> None:
    kb, plan_id = plan
    asked: dict[str, Any] = {"kb": kb, "view": "plan", "id": plan_id}
    shown = await client.engine.call("view.load", asked, actor=MODEL)
    confirm = {"confirm_token": shown["data"]["confirm_token"]}
    act = {**asked, "action": "approve", "args": confirm}

    link = await client.call("view.token", {**asked, "scope": "link"})
    other = await client.call("view.token", {**asked, "id": "x", "scope": "bridge"})
    for bad in (None, "nonsense", link["token"], other["token"]):
        with pytest.raises(TctError) as caught:
            await client.engine.call("view.act", {**act, "token": bad}, actor=MODEL)
        assert caught.value.code == ErrorCode.approval_required

    bridge = await client.call("view.token", {**asked, "scope": "bridge"})
    done = await client.engine.call("view.act", {**act, "token": bridge["token"]}, actor=MODEL)
    assert done["data"]["state"] in ("approved", "applying", "applied")  # approving applies
    assert stored(client, kb, plan_id).approval["via"] == "view"


async def test_a_person_needs_no_token_and_only_listed_acts_exist(
    client: InProcessClient, plan: tuple[str, str]
) -> None:
    kb, plan_id = plan
    asked: dict[str, Any] = {"kb": kb, "view": "plan", "id": plan_id}
    shown = await client.call("view.load", asked)
    confirm = shown["data"]["confirm_token"]
    for action, args in (
        ("apply", {}),
        ("approve", {"confirm_token": confirm, "via": "view"}),
        ("approve", {"confirm_token": confirm, "plan_id": "x"}),
    ):
        with pytest.raises(TctError) as caught:
            await client.call("view.act", {**asked, "action": action, "args": args})
        assert caught.value.code == ErrorCode.invalid_argument
    done = await client.engine.call(
        "view.act", {**asked, "action": "approve", "args": {"confirm_token": confirm}}, actor="app"
    )
    assert done["data"]["state"] in ("approved", "applying", "applied")  # approving applies
    with pytest.raises(TctError):
        await client.call("view.load", {**asked, "view": "nope"})


async def test_the_user_changes_and_rejects_a_plan_in_its_view(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    put(base, "in/a.txt", "alpha")
    put(base, "in/b.txt", "beta")
    kb = await start(client, base)
    await scan_result(client, kb)
    ops = [{"op": "move", "path": f"in/{n}.txt", "dest_dir": "Kept"} for n in "ab"]
    plan_id = await make_plan(client, kb, ops)
    shown = await preview(client, kb, plan_id)

    def act(action: str, **args: Any) -> Any:
        wire = {"kb": kb, "view": "plan", "id": plan_id, "action": action, "args": args}
        return client.engine.call("view.act", wire, actor="app")

    change = {"revision": shown["revision"], "retarget": [{"seq": 0, "dest_dir": "Other"}]}
    after = (await act("amend", remove=[1], **change))["data"]
    assert [c["to"] for c in after["changes"]] == ["Other/a.txt"]
    assert after["revision"] == shown["revision"] + 1 and after["state"] == "previewed"
    with pytest.raises(TctError) as stale:
        await act("amend", remove=[0], revision=shown["revision"])
    assert stale.value.data and stale.value.data["reason"] == "stale_preview"

    rejected = (await act("reject", revision=after["revision"], note="not now"))["data"]
    assert rejected["rejected"] and rejected["state"] == "previewed"
    wire = {"kb": kb, "plan_id": plan_id, "confirm_token": rejected["confirm_token"]}
    with pytest.raises(TctError) as refused:
        await client.engine.call("plan.apply", wire)
    assert refused.value.data and refused.value.data["reason"] == "rejected"
    with pytest.raises(TctError):  # no tool and no model gets these
        direct = {"kb": kb, "plan_id": plan_id, "revision": after["revision"]}
        await client.engine.call("plan.reject", direct, actor="mcp:model")


async def test_the_taxonomy_review_and_policy_views_load_and_act(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    put(base, "in/invoice-1.txt", "one")
    put(base, "in/zzz.txt", "two")
    kb = await start(client, base)
    await scan_result(client, kb)
    body = {"categories": [{"id": "bills", "name": "Bills", "match": {"names": ["invoice*"]}}]}
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})

    async def view(name: str, obj_id: str, action: str = "load", **args: Any) -> Any:
        wire = {"kb": kb, "view": name, "id": obj_id, "action": action, "args": args}
        return (await client.engine.call("view.act", wire, actor="app"))["data"]

    shown = await view("taxonomy", "current")
    assert shown["status"] == "draft"
    assert (await view("taxonomy", "current", "save", status="validated", version=1))[
        "status"
    ] == "validated"

    started = await client.call("placement.suggest", {"kb": kb})
    run = (await client.job_wait(started["job_id"]))["result"]["run_id"]
    rows = (await view("review", run))["rows"]
    decisions = [{"doc_id": rows[0]["doc_id"], "action": "change", "value": "bills"}]
    after = await view("review", run, "decide", decisions=decisions)
    decided = {r["doc_id"]: r["decided"] for r in after["rows"]}
    assert decided[rows[0]["doc_id"]] == "bills"
    assert after["rows"][-1]["doc_id"] == rows[0]["doc_id"]  # what is chosen goes last

    value = {"doc": rows[0]["doc_id"], "value": 0.1, "justification": "a lock file"}
    await client.call("capitalise.set", {"kb": kb, "items": [value]})
    [worth] = (await view("capitalisation", "current"))["rows"]
    assert worth["proposal"]["value"] == "no_value" and worth["note"] == "a lock file"
    accept = [{"doc_id": worth["doc_id"], "action": "accept", "value": "no_value"}]
    done = await view("capitalisation", "current", "decide", decisions=accept)
    assert done["rows"][0]["decided"] == "no_value"

    rules = {"structure": {"taxonomy_version": 1}}
    await client.call("policy.propose", {"kb": kb, "policy": rules, "rationale": "r"})
    offered = await view("policy", "1")
    approved = await view("policy", "1", "approve", digest=offered["digest"])
    assert approved["approved"] == 1


async def test_the_dashboard_view_loads_the_status_and_offers_no_action(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    put(base, "a/one.txt", "one")
    put(base, "a/b/two.txt", "two")
    kb = await start(client, base)
    await scan_result(client, kb)
    asked = {"kb": kb, "view": "dashboard", "id": "current"}
    shown = await client.engine.call("view.load", asked, actor="app")
    assert shown["data"]["documents"]["live"] == 2
    assert [b["key"] for b in shown["data"]["reliability"]["by_folder"]] == ["a", "a/b"]
    with pytest.raises(TctError) as caught:
        await client.engine.call("view.act", {**asked, "action": "scan", "args": {}}, actor="app")
    assert caught.value.code == ErrorCode.invalid_argument


async def test_a_call_cannot_mint_the_daemons_own_page_tokens(
    client: InProcessClient, plan: tuple[str, str]
) -> None:
    kb, plan_id = plan
    for scope in ("app", "boot"):
        with pytest.raises(TctError) as caught:
            await client.engine.call(
                "view.token", {"kb": kb, "view": "plan", "id": plan_id, "scope": scope}, actor=MODEL
            )
        assert caught.value.code == ErrorCode.invalid_argument
