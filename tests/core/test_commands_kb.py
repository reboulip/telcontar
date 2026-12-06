"""``kb.init``, ``kb.open`` and ``kb.close`` through the engine."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.ids import new_ulid
from telcontar.core.jobs import JobContext
from telcontar.core.repository.kbtoml import update_kb_toml
from tests.support.repository import lock_is_free, write_lines


@pytest.fixture
def user_home(tmp_path: Path) -> Path:
    path = tmp_path / "users" / "me"
    path.mkdir(parents=True)
    return path


@pytest.fixture
async def client(tct_home: Path, user_home: Path) -> AsyncIterator[InProcessClient]:
    async with InProcessClient(engine=Engine(TctHome(tct_home), user_home=user_home)) as instance:
        yield instance


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    root.mkdir()
    write_lines(root / "a.txt", ["hello"])
    return root


async def test_init_creates_a_base_and_a_second_init_reports_it(
    client: InProcessClient, folder: Path
) -> None:
    first = await client.call("kb.init", {"path": str(folder), "name": "Demo"})
    assert first["created"] is True and first["name"] == "Demo" and first["root"] == str(folder)
    assert (first["profile"], first["schema_version"]) == ("generic", 1)
    second = await client.call("kb.init", {"path": str(folder)})
    assert second["created"] is False and second["kb_id"] == first["kb_id"]


async def test_init_accepts_a_builtin_profile_and_refuses_any_other(
    client: InProcessClient, folder: Path
) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("kb.init", {"path": str(folder), "profile": "nope"})
    assert caught.value.code == ErrorCode.invalid_argument and "generic" in caught.value.hint
    assert not (folder / ".tct").exists()  # nothing was created
    made = await client.call("kb.init", {"path": str(folder), "profile": "is_it_project"})
    assert made["profile"] == "is_it_project"


async def test_init_checks_its_arguments(client: InProcessClient, folder: Path) -> None:
    for params in ({}, {"path": str(folder), "surprise": 1}, {"path": str(folder), "kb": "x"}):
        with pytest.raises(TctError) as caught:
            await client.call("kb.init", params)
        assert caught.value.code == ErrorCode.invalid_argument


async def test_init_refuses_the_home_directory_the_engine_was_told_about(
    client: InProcessClient, user_home: Path
) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("kb.init", {"path": str(user_home)})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_init_refuses_portable_mode(client: InProcessClient, folder: Path) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("kb.init", {"path": str(folder), "portable": True})
    assert caught.value.code == ErrorCode.not_supported


async def test_open_registers_the_base_so_other_commands_can_name_it(
    client: InProcessClient, folder: Path
) -> None:
    created = await client.call("kb.init", {"path": str(folder)})
    opened = await client.open_kb(folder / "sub-that-does-not-exist-yet")
    assert opened["kb_id"] == created["kb_id"] and opened["read_only"] is False
    assert opened["read_only_reason"] is None and opened["root"] == str(folder)
    assert [h.kb_id for h in client.engine.open_kbs()] == [created["kb_id"]]
    closed = await client.call("kb.close", {"kb": created["kb_id"]})
    assert closed == {"kb_id": created["kb_id"], "closed": True}


async def test_opening_twice_keeps_one_handle(client: InProcessClient, folder: Path) -> None:
    await client.call("kb.init", {"path": str(folder)})
    first = await client.open_kb(folder)
    second = await client.open_kb(folder)
    assert first == second
    assert len(client.engine.open_kbs()) == 1 and not second["read_only"]


async def test_open_reports_a_read_only_base_with_its_reason(
    client: InProcessClient, folder: Path
) -> None:
    await client.call("kb.init", {"path": str(folder)})
    update_kb_toml(folder / ".tct" / "kb.toml", {"schema": 2})
    opened = await client.open_kb(folder)
    assert opened["read_only"] is True and "schema 2" in opened["read_only_reason"]


async def test_open_without_a_base_is_kb_not_found(client: InProcessClient, folder: Path) -> None:
    with pytest.raises(TctError) as caught:
        await client.open_kb(folder)
    assert caught.value.code == ErrorCode.kb_not_found
    with pytest.raises(TctError):
        await client.open_kb(new_ulid())


async def test_close_without_a_named_base_and_none_open_is_kb_not_found(
    client: InProcessClient,
) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("kb.close")
    assert caught.value.code == ErrorCode.kb_not_found


async def test_close_with_a_single_open_base_needs_no_argument_and_frees_the_lock(
    client: InProcessClient, folder: Path, tct_home: Path
) -> None:
    created = await client.call("kb.init", {"path": str(folder)})
    await client.open_kb(folder)
    lock = TctHome(tct_home).kb_dir(created["kb_id"]) / "writer.lock"
    assert not lock_is_free(lock)
    await client.close_kb(created["kb_id"])
    assert client.engine.open_kbs() == []
    assert lock_is_free(lock)
    reopened = await client.open_kb(folder)  # it can be opened again
    assert reopened["read_only"] is False


async def test_a_read_only_base_can_be_closed(client: InProcessClient, folder: Path) -> None:
    created = await client.call("kb.init", {"path": str(folder)})
    update_kb_toml(folder / ".tct" / "kb.toml", {"schema": 2})
    await client.open_kb(folder)
    assert (await client.call("kb.close", {"kb": created["kb_id"]}))["closed"] is True


async def test_close_is_refused_while_a_job_runs_on_the_base(
    client: InProcessClient, folder: Path
) -> None:
    created = await client.call("kb.init", {"path": str(folder)})
    await client.open_kb(folder)
    gate = threading.Event()

    def slow(ctx: JobContext) -> dict[str, Any]:
        gate.wait(5)
        return {}

    client.engine.jobs.register("test.slow", slow)
    job = client.engine.jobs.start("test.slow", kb=created["kb_id"])
    try:
        with pytest.raises(TctError) as caught:
            await client.close_kb(created["kb_id"])
        assert caught.value.code == ErrorCode.job_running
        assert caught.value.data == {"job_id": job.job_id}
        assert len(client.engine.open_kbs()) == 1
    finally:
        gate.set()
    await client.job_wait(job.job_id, timeout=5)
    await client.close_kb(created["kb_id"])  # finished jobs do not block
    assert client.engine.open_kbs() == []


async def test_closing_the_client_closes_the_open_bases(
    tct_home: Path, user_home: Path, folder: Path
) -> None:
    async with InProcessClient(engine=Engine(TctHome(tct_home), user_home=user_home)) as local:
        created = await local.call("kb.init", {"path": str(folder)})
        await local.open_kb(folder)
        lock = TctHome(tct_home).kb_dir(created["kb_id"]) / "writer.lock"
        assert not lock_is_free(lock)
    assert lock_is_free(lock)
