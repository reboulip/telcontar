"""The commands the app page calls: ``kb.list``, ``plan.list``, ``settings.get`` and
``settings.save``, and the list of what the page may call at all."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import commands, views
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import load_user_config
from tests.support.plans import make_plan
from tests.support.scan import build_tree, open_client, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def base(client: InProcessClient, root: Path) -> str:
    build_tree(root, 2)
    return await start(client, root)


async def test_the_bases_are_listed_newest_first_even_gone_or_broken(
    client: InProcessClient, tmp_path: Path
) -> None:
    first = await base(client, tmp_path / "first")
    client.engine.clock.advance(seconds=60)  # type: ignore[attr-defined]
    second = await base(client, tmp_path / "second")
    broken = client.engine.home.kbs_dir / "01J0000000000000000000000Z"
    broken.mkdir()
    (broken / "kb.json").write_text("{not json", encoding="utf-8")
    (client.engine.home.kbs_dir / "not-an-id").mkdir()
    shutil.rmtree(tmp_path / "first" / ".tct")
    listed = (await client.call("kb.list"))["bases"]
    assert [b["kb_id"] for b in listed] == [second, first, broken.name]
    assert [(b["exists"], b["open"]) for b in listed] == [
        (True, True),
        (False, True),
        (False, False),
    ]
    assert listed[0]["name"] == "second" and listed[0]["root"] == str(tmp_path / "second")


async def test_a_base_is_forgotten_not_deleted_and_comes_back_when_opened(
    client: InProcessClient, tmp_path: Path
) -> None:
    kb = await base(client, tmp_path / "old")
    with pytest.raises(TctError) as caught:
        await client.call("kb.forget", {"kb_id": kb})  # still open
    assert caught.value.code == ErrorCode.invalid_argument
    await client.close_kb(kb)
    assert (await client.call("kb.forget", {"kb_id": kb})) == {"kb_id": kb, "forgotten": True}
    assert (await client.call("kb.list"))["bases"] == []
    assert (tmp_path / "old" / ".tct").is_dir() and (client.engine.home.kb_dir(kb)).is_dir()
    await client.open_kb(tmp_path / "old")
    assert [b["kb_id"] for b in (await client.call("kb.list"))["bases"]] == [kb]
    with pytest.raises(TctError) as unknown:
        await client.call("kb.forget", {"kb_id": "01J0000000000000000000000Z"})
    assert unknown.value.code == ErrorCode.kb_not_found


async def test_the_plans_are_listed_newest_first_and_filtered(
    client: InProcessClient, tmp_path: Path
) -> None:
    kb = await base(client, tmp_path / "base")
    ops = [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Archive"}]
    older = await make_plan(client, kb, ops)
    newer = (await client.call("plan.create", {"kb": kb, "title": "Empty"}))["plan_id"]
    (tmp_path / "base/.tct/plans/01J0000000000000000000000Z.json").write_text("{", "utf-8")
    listed = await client.call("plan.list", {"kb": kb})
    assert [p["plan_id"] for p in listed["plans"]] == [newer, older] and listed["skipped"] == 1
    assert listed["plans"][1]["ops"] == 1
    drafts = await client.call("plan.list", {"kb": kb, "states": ["draft"], "limit": 1})
    assert [p["plan_id"] for p in drafts["plans"]] == [newer]
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": older})
    await client.call("plan.reject", {"kb": kb, "plan_id": older, "revision": shown["revision"]})
    said_no = {
        p["plan_id"]: p["rejected"] for p in (await client.call("plan.list", {"kb": kb}))["plans"]
    }
    assert said_no == {newer: False, older: True}


async def test_the_settings_change_and_the_engine_sees_them(client: InProcessClient) -> None:
    shown = await client.call("settings.get")
    assert shown["language"] is None and shown["approval_mode"] == "policy"
    saved = await client.call(
        "settings.save",
        {"language": "fr", "routing": {"classify": "local"}, "egress": {"mode": "local_only"}},
    )
    assert (saved["language"], saved["routing"]["classify"], saved["egress"]["mode"]) == (
        "fr", "local", "local_only",
    )  # fmt: skip
    assert client.engine.config.routing.classify == "local"
    assert load_user_config(client.engine.home).language == "fr"
    asked = await client.call("settings.save", {"approval_mode": "always"})
    assert asked["approval_mode"] == "always" == client.engine.config.approval.mode
    cleared = await client.call("settings.save", {"language": None})
    assert cleared["language"] is None and cleared["egress"]["mode"] == "local_only"


@pytest.mark.parametrize(
    "params",
    [
        {"approval": {"mode": "never"}},
        {"approval_mode": "sometimes"},
        {"providers": {"x": {"base_url": "https://x"}}},
        {"routing": {"nonsense": "local"}},
        {"routing": {"classify": "cloud"}},
    ],
)
async def test_the_app_cannot_save_an_unknown_setting_or_a_provider(
    client: InProcessClient, params: dict[str, Any]
) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("settings.save", params)
    assert caught.value.code == ErrorCode.invalid_argument
    assert not client.engine.home.config_file.exists()


async def test_a_model_cannot_save_settings(client: InProcessClient) -> None:
    with pytest.raises(TctError) as caught:
        await client.engine.call("settings.save", {"language": "de"}, actor="mcp:model")
    assert caught.value.code == ErrorCode.approval_required


def test_the_app_may_call_only_real_commands_and_never_delete_or_approve_directly() -> None:
    commands.discover()
    assert {name for name in views.APP_METHODS if commands.get(name) is None} == set()
    assert not views.APP_METHODS & {"trash.purge", "plan.approve", "policy.approve", "plan.apply"}


def test_a_boot_code_lives_one_minute() -> None:
    code = views.mint("boot", "app", "", "", 1000.0, ttl=views.BOOT_TTL_SECONDS)
    assert views.claims(code, 1059.0) is not None and views.claims(code, 1061.0) is None
    assert views.claims(views.mint("app", "app", "", "", 1000.0), 1000.0 + 11 * 3600)
