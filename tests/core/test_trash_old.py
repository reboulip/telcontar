"""BL53, ADR-47: the app offers to empty old trash, and deletes only what is over the base's limit."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import TctError
from tests.support.plans import approved_and_applied, doc_id
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def trashed(client: InProcessClient, kb: str, name: str) -> str:
    """Trash one file; the plan's id is the batch's."""
    ops = [{"op": "trash", "doc": await doc_id(client, kb, name), "reason": "old"}]
    return (await approved_and_applied(client, kb, ops))[0]


async def test_only_what_is_over_the_limit_is_offered_and_deleted(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("a", "b", "c"):
        put(tmp_path / "base", f"{name}.txt", f"the text of {name}")
    kb = await start(client, tmp_path / "base")
    await scan_result(client, kb)
    now = client.engine.clock
    old = await trashed(client, kb, "a.txt")
    assert (await client.call("trash.old", {"kb": kb}))["files"] == 0
    monkeypatch.setattr(client.engine, "clock", lambda: now() + timedelta(days=61))
    monkeypatch.setattr(base_of(client, kb), "clock", client.engine.clock)
    new = await trashed(client, kb, "b.txt")
    (base_of(client, kb).layout.bin / "undated").mkdir()

    found = await client.call("trash.old", {"kb": kb})
    assert (found["days"], found["batches"], found["files"]) == (60, [old], 1)
    with pytest.raises(TctError):  # a model never deletes
        await client.engine.call("trash.empty_old", {"kb": kb, "batches": [old]}, actor="mcp:x")
    asked = {"kb": kb, "batches": [old, new, "undated", "../../a"]}
    assert await client.call("trash.empty_old", asked) == {"purged": [old], "files": 1}
    left = {b["batch"] for b in (await client.call("trash.list", {"kb": kb}))["batches"]}
    assert left == {new, "undated"}
    # the plan can no longer give that file back, and says so
    undone = await client.call("plan.undo", {"kb": kb, "plan_id": old})
    assert undone["counts"] == {"reverted": 0, "kept": 1}

    assert (await client.call("trash.remind", {"kb": kb, "days": 1})) == {"days": 30}  # the floor
    assert (await client.call("trash.remind", {"kb": kb, "days": 0})) == {"days": 0}
    assert (await client.call("trash.old", {"kb": kb}))["batches"] == []
    assert "remind_days = 0" in base_of(client, kb).layout.kb_toml.read_text("utf-8")


async def test_what_a_file_in_use_leaves_is_still_offered(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path / "base", "in/a.txt", "the text of a")
    kb = await start(client, tmp_path / "base")
    await scan_result(client, kb)
    now = client.engine.clock
    old = await trashed(client, kb, "in/a.txt")
    monkeypatch.setattr(client.engine, "clock", lambda: now() + timedelta(days=61))

    def in_use(path: Path, **_: object) -> None:
        raise PermissionError(f"{path} is open")

    with monkeypatch.context() as held:
        held.setattr("telcontar.core.repository.purge.shutil.rmtree", in_use)
        with pytest.raises((PermissionError, TctError)):
            await client.call("trash.empty_old", {"kb": kb, "batches": [old]})
    assert (base_of(client, kb).layout.bin / old / "manifest.json").is_file()
    assert (await client.call("trash.old", {"kb": kb}))["batches"] == [old]
