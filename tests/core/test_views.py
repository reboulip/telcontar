"""``view.load`` and ``view.act``: a model cannot act without the token of the view."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.plans import make_plan, stored
from tests.support.scan import build_tree, open_client, scan_result, start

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
    assert done["data"]["state"] == "approved"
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
    assert done["data"]["state"] == "approved"
    with pytest.raises(TctError):
        await client.call("view.load", {**asked, "view": "nope"})
