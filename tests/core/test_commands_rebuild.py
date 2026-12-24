"""``kb.rebuild`` through the engine: the index is rebuilt in place, and the guards hold."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import commands
from telcontar.core.client import InProcessClient
from telcontar.core.documents import ContentRepository, DocumentRepository
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.jobs import JobContext
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.kbtoml import update_kb_toml
from tests.support.documents import SCAN_1, content_id
from tests.support.repository import write_lines


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with InProcessClient(engine=Engine(TctHome(tct_home))) as instance:
        yield instance


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    root.mkdir()
    write_lines(root / "a.txt", ["hello"])
    return root


async def open_with_documents(
    client: InProcessClient, folder: Path, count: int = 5
) -> KnowledgeBase:
    created = await client.call("kb.init", {"path": str(folder)})
    await client.open_kb(folder)
    [handle] = client.engine.open_kbs()
    assert isinstance(handle, KnowledgeBase) and handle.kb_id == created["kb_id"]
    docs = DocumentRepository(handle.records, clock=handle.clock)
    contents = ContentRepository(handle.records, clock=handle.clock)
    with handle.records.batch():
        for number in range(count):
            contents.ensure(content_id(number), size=number)
            docs.create(f"docs/file {number}.txt", content_id(number), scan=SCAN_1)
    return handle


def test_the_command_is_registered_as_a_write_on_a_base() -> None:
    commands.discover()
    cmd = commands.get("kb.rebuild")
    assert cmd is not None and cmd.read_only is False and cmd.needs_kb is True
    assert cmd.task_capable is False and cmd.summary


async def test_rebuild_replays_the_records_and_reports_the_counts(
    client: InProcessClient, folder: Path
) -> None:
    handle = await open_with_documents(client, folder)
    assert handle.state.dump_projection()["documents"] == []  # not caught up yet
    result = await client.call("kb.rebuild")
    assert result["scope"] == "index"
    assert (result["documents"], result["contents"]) == (5, 5)
    assert result["shards_replayed"] >= 2
    assert len(handle.state.dump_projection()["documents"]) == 5


async def test_rebuild_heals_a_damaged_projection_in_place(
    client: InProcessClient, folder: Path
) -> None:
    handle = await open_with_documents(client, folder)
    await client.call("kb.rebuild", {"scope": "index"})
    good = handle.state.dump_projection()
    with handle.state.transaction() as conn:
        conn.execute("DELETE FROM documents")
        conn.execute("INSERT INTO fp_untrusted(path) VALUES('keep.txt')")
    assert handle.state.dump_projection() != good
    result = await client.call("kb.rebuild", {"kb": handle.kb_id})
    assert result["documents"] == 5
    assert handle.state.dump_projection() == good
    assert [r[0] for r in handle.state.query("SELECT path FROM fp_untrusted")] == ["keep.txt"]


async def test_the_graph_scope_rebuilds_the_graph_and_leaves_the_index_alone(
    client: InProcessClient, folder: Path
) -> None:
    handle = await open_with_documents(client, folder)
    await client.call("kb.rebuild")
    before = handle.state.dump_projection()
    result = await client.call("kb.rebuild", {"scope": "graph"})
    assert result["scope"] == "graph"
    assert result["documents"] is None and result["shards_replayed"] is None
    assert result["nodes"] >= 5 and result["skipped"] == 0
    assert handle.state.dump_projection() == before
    assert handle.graph.counts()[0] == result["nodes"]


async def test_the_all_scope_rebuilds_both(client: InProcessClient, folder: Path) -> None:
    handle = await open_with_documents(client, folder)
    result = await client.call("kb.rebuild", {"scope": "all"})
    assert result["documents"] == 5 and result["nodes"] >= 5
    assert len(handle.state.dump_projection()["documents"]) == 5


async def test_a_bad_scope_or_an_extra_argument_is_an_invalid_argument(
    client: InProcessClient, folder: Path
) -> None:
    await open_with_documents(client, folder, 1)
    for params in ({"scope": "everything"}, {"scope": 3}, {"surprise": True}):
        with pytest.raises(TctError) as caught:
            await client.call("kb.rebuild", params)
        assert caught.value.code == ErrorCode.invalid_argument


async def test_a_read_only_base_cannot_be_rebuilt(client: InProcessClient, folder: Path) -> None:
    created = await client.call("kb.init", {"path": str(folder)})
    update_kb_toml(folder / ".tct" / "kb.toml", {"schema": 2})  # a newer schema: read-only open
    opened = await client.open_kb(folder)
    assert opened["read_only"] is True
    with pytest.raises(TctError) as caught:
        await client.call("kb.rebuild", {"kb": created["kb_id"]})
    assert caught.value.code == ErrorCode.kb_read_only


async def test_rebuild_needs_an_open_base(client: InProcessClient) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("kb.rebuild")
    assert caught.value.code == ErrorCode.kb_not_found


async def test_rebuild_is_refused_while_a_job_runs_on_the_base(
    client: InProcessClient, folder: Path
) -> None:
    handle = await open_with_documents(client, folder)
    gate = threading.Event()

    def slow(ctx: JobContext) -> dict[str, Any]:
        gate.wait(5)
        return {}

    client.engine.jobs.register("test.slow", slow)
    job = client.engine.jobs.start("test.slow", kb=handle.kb_id)
    try:
        with pytest.raises(TctError) as caught:
            await client.call("kb.rebuild")
        assert caught.value.code == ErrorCode.job_running
        assert caught.value.data == {"job_id": job.job_id}
    finally:
        gate.set()
    await client.job_wait(job.job_id, timeout=5)
    assert (await client.call("kb.rebuild"))["documents"] == 5  # a finished job does not block


async def test_the_engine_closes_the_index_with_the_base(
    client: InProcessClient, folder: Path
) -> None:
    handle = await open_with_documents(client, folder, 1)
    await client.close_kb(handle.kb_id)
    with pytest.raises(TctError) as caught:
        handle.state.query("SELECT 1")
    assert caught.value.code == ErrorCode.internal
