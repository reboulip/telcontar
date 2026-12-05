"""``kb.log`` through the engine: parameters, paging, filters, errors, and the wiring to ``kb.*``."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import commands
from telcontar.core.client import InProcessClient
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.ids import new_ulid
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.kbtoml import update_kb_toml
from tests.support.clock import FakeClock
from tests.support.engine import FakeKb
from tests.support.repository import line, tree_snapshot, write_lines

FIELDS = {"v", "id", "at", "by", "actor", "kind", "data", "summary"}


@pytest.fixture
async def client(tct_home: Path, fake_clock: FakeClock) -> AsyncIterator[InProcessClient]:
    async with InProcessClient(engine=Engine(TctHome(tct_home), clock=fake_clock)) as instance:
        yield instance


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    root.mkdir()
    write_lines(root / "a.txt", ["hello"])
    return root


async def _opened(client: InProcessClient, folder: Path) -> KnowledgeBase:
    await client.call("kb.init", {"path": str(folder)})
    await client.open_kb(folder)
    [handle] = client.engine.open_kbs()
    assert isinstance(handle, KnowledgeBase)
    return handle


def _add(kb: KnowledgeBase, clock: FakeClock, count: int, kind: str = "scan") -> list[str]:
    found = []
    for number in range(count):
        clock.advance(seconds=1)
        found.append(kb.history.append(kind, actor="cli", summary=f"event {number}").id)
    return found


def test_the_command_is_registered_read_only_and_needs_a_base() -> None:
    commands.discover()
    command = commands.get("kb.log")
    assert command is not None
    assert (command.read_only, command.needs_kb, command.task_capable) == (True, True, False)
    assert command.summary


async def test_a_new_base_shows_its_init_event(client: InProcessClient, folder: Path) -> None:
    created = await client.call("kb.init", {"path": str(folder), "name": "Demo"})
    await client.open_kb(folder)
    result = await client.call("kb.log")  # one open base: no `kb` needed
    assert set(result) == {"events", "next_cursor"} and result["next_cursor"] is None
    [event] = result["events"]
    assert set(event) == FIELDS and event["v"] == 1
    assert (event["kind"], event["actor"], event["summary"]) == (
        "init",
        "in-process",
        "Base created: Demo",
    )
    assert event["data"]["kb_id"] == created["kb_id"]
    assert event["at"] == "2026-12-05T09:00:00.000Z" and event["by"].startswith("tct/")
    json.dumps(result)  # plain JSON all the way


async def test_the_base_can_be_named_by_id_or_by_root(
    client: InProcessClient, folder: Path
) -> None:
    kb = await _opened(client, folder)
    by_id = await client.call("kb.log", {"kb": kb.kb_id})
    by_root = await client.call("kb.log", {"kb": str(folder)})
    assert by_id == by_root and len(by_id["events"]) == 1


async def test_filters_order_and_paging(
    client: InProcessClient, folder: Path, fake_clock: FakeClock
) -> None:
    kb = await _opened(client, folder)
    made = _add(kb, fake_clock, 4)
    everything = (await client.call("kb.log", {"limit": 100, "order": "asc"}))["events"]
    assert [e["kind"] for e in everything] == ["init", "scan", "scan", "scan", "scan"]
    assert [e["id"] for e in everything[1:]] == made
    only_init = await client.call("kb.log", {"kinds": ["init"]})
    assert [e["kind"] for e in only_init["events"]] == ["init"]
    assert (await client.call("kb.log", {"kinds": ["repair"]}))["events"] == []

    first = await client.call("kb.log", {"limit": 2})
    assert [e["id"] for e in first["events"]] == [made[3], made[2]]
    second = await client.call("kb.log", {"limit": 2, "cursor": first["next_cursor"]})
    assert [e["id"] for e in second["events"]] == [made[1], made[0]]
    last = await client.call("kb.log", {"limit": 2, "cursor": second["next_cursor"]})
    assert [e["kind"] for e in last["events"]] == ["init"] and last["next_cursor"] is None

    after = await client.call("kb.log", {"since": made[1], "order": "asc"})
    assert [e["id"] for e in after["events"]] == made[2:]
    day = await client.call("kb.log", {"since": "2026-12-05", "until": "2026-12-05"})
    assert len(day["events"]) == 5
    assert (await client.call("kb.log", {"until": "2026-12-04"}))["events"] == []


async def test_the_parameters_are_checked(client: InProcessClient, folder: Path) -> None:
    await _opened(client, folder)
    bad: list[dict[str, Any]] = [
        {"limit": 0},
        {"limit": 501},
        {"limit": "ten"},
        {"order": "sideways"},
        {"kinds": "scan"},
        {"surprise": 1},
        {"since": 5},
        {"cursor": "garbage!"},
        {"since": "yesterday"},
        {"since": "2026-12-05T09:00:00"},  # no time zone
        {"since": new_ulid()},  # an id, but of no event
        {"until": new_ulid()},
        {"kinds": ["Scan"]},
    ]
    for params in bad:
        with pytest.raises(TctError) as caught:
            await client.call("kb.log", params)
        assert caught.value.code == ErrorCode.invalid_argument, params
    assert len((await client.call("kb.log", {"limit": 500}))["events"]) == 1
    assert len((await client.call("kb.log", {"limit": 1}))["events"]) == 1


async def test_without_an_open_base_the_call_is_kb_not_found(
    client: InProcessClient, folder: Path
) -> None:
    for params in ({}, {"kb": new_ulid()}, {"kb": str(folder)}):
        with pytest.raises(TctError) as caught:
            await client.call("kb.log", params)
        assert caught.value.code == ErrorCode.kb_not_found


async def test_a_handle_that_is_not_a_knowledge_base_is_an_internal_error(
    client: InProcessClient, tmp_path: Path
) -> None:
    client.engine.register_kb(FakeKb(new_ulid(), tmp_path / "fake"))
    with pytest.raises(TctError) as caught:
        await client.call("kb.log")
    assert caught.value.code == ErrorCode.internal


async def test_a_read_only_base_can_be_read_and_stays_untouched(
    client: InProcessClient, folder: Path
) -> None:
    await client.call("kb.init", {"path": str(folder)})
    update_kb_toml(folder / ".tct" / "kb.toml", {"schema": 2})
    opened = await client.open_kb(folder)
    assert opened["read_only"] is True
    before = tree_snapshot(folder)
    result = await client.call("kb.log")
    assert [e["kind"] for e in result["events"]] == ["init"]
    assert tree_snapshot(folder) == before


async def test_a_repair_on_open_shows_up_with_the_actor_of_the_open(
    client: InProcessClient, folder: Path
) -> None:
    kb = await _opened(client, folder)
    path = kb.layout.file_for_id("doc", "01JD")
    await client.close_kb(kb.kb_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(line("doc", "01JD", data={"a": 1}).encode() + b"\n{torn")
    await client.open_kb(folder)
    [repair] = (await client.call("kb.log", {"kinds": ["repair"]}))["events"]
    assert repair["actor"] == "in-process"
    assert repair["data"]["truncated"] == [f"docs/{path.name}"]
