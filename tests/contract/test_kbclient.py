"""``KbClient`` contract: errors, JSON-only exchange, jobs, events, read-only guard.

These tests use test-only commands and a test-only job kind, which live in this process: until
Phase 31 has real long commands over the wire, they apply to ``InProcessClient`` only. Tests
that need the engine skip on a client that has none.
"""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from telcontar.core.client import InProcessClient, KbClient
from telcontar.core.commands import Command, NoParams
from telcontar.core.context import CallContext
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.ids import new_ulid
from telcontar.core.jobs import JobContext
from tests.support.engine import FakeKb, registered

GATE = threading.Event()


class _Echo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


class _Start(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str


class _Out(BaseModel):
    value: str = "ok"


class _JobRef(BaseModel):
    job_id: str


class _Anything(BaseModel):
    value: Any = None


def _echo(ctx: CallContext, params: _Echo) -> dict[str, Any]:
    """Return the text."""
    return {"value": params.text}


def _start(ctx: CallContext, params: _Start) -> dict[str, Any]:
    """Start a test job."""
    return {"job_id": ctx.jobs.start("test.job", params={"mode": params.mode}).job_id}


def _write(ctx: CallContext, params: NoParams) -> None:
    """Pretend to write."""


def _read(ctx: CallContext, params: NoParams) -> dict[str, Any]:
    """Pretend to read."""
    return {"value": "read"}


def _object(ctx: CallContext, params: NoParams) -> dict[str, Any]:
    """Return a value JSON cannot carry."""
    return {"value": object()}


def _job(ctx: JobContext) -> dict[str, Any]:
    mode = ctx.params["mode"]
    if mode == "quick":
        ctx.progress(1, 2)
        ctx.progress(2, 2)
        return {"finished": True}
    if mode == "gate":
        GATE.wait(5)
        return {"finished": True}
    while True:  # "loop": run until cancelled
        ctx.raise_if_cancelled()
        threading.Event().wait(0.005)


@pytest.fixture(autouse=True)
def _test_commands() -> Iterator[None]:
    GATE.clear()
    cmds = [
        Command("test.echo", _echo, _Echo, _Out, read_only=True, needs_kb=False),
        Command("test.start", _start, _Start, _JobRef, read_only=False, needs_kb=False),
        Command("test.write", _write, NoParams, _Out, read_only=False),
        Command("test.read", _read, NoParams, _Out, read_only=True),
        Command("test.object", _object, NoParams, _Anything, read_only=True, needs_kb=False),
    ]
    with registered(*cmds):
        yield
    GATE.set()


def _engine_of(client: KbClient) -> Engine:
    engine = getattr(client, "engine", None)
    if engine is None:
        pytest.skip("this client has no in-process engine")
    assert isinstance(engine, Engine)
    engine.jobs.register("test.job", _job)
    return engine


async def test_unknown_method_is_not_supported(client: KbClient) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("nothing.here")
    assert caught.value.code == ErrorCode.not_supported


async def test_bad_params_are_an_invalid_argument(client: KbClient) -> None:
    _engine_of(client)  # test-only commands live in this process
    with pytest.raises(TctError) as caught:
        await client.call("test.echo", {"text": 12})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_params_that_are_not_json_fail_here_and_not_on_the_socket(
    client: KbClient, tmp_path: Path
) -> None:
    _engine_of(client)
    with pytest.raises(TctError) as caught:
        await client.call("test.echo", {"text": tmp_path})  # a Path is not JSON
    assert caught.value.code == ErrorCode.invalid_argument


async def test_a_result_that_is_not_json_is_an_internal_error(client: KbClient) -> None:
    _engine_of(client)
    with pytest.raises(TctError) as caught:
        await client.call("test.object")
    assert caught.value.code == ErrorCode.internal


async def test_a_result_is_a_plain_dict(client: KbClient) -> None:
    _engine_of(client)
    assert await client.call("test.echo", {"text": "hi"}) == {"value": "hi"}


async def test_an_unknown_job_is_not_found(client: KbClient) -> None:
    for call in (client.job_status, client.job_cancel):
        with pytest.raises(TctError) as caught:
            await call(new_ulid())
        assert caught.value.code == ErrorCode.job_not_found


async def test_a_job_runs_and_its_events_arrive_in_order(client: KbClient) -> None:
    _engine_of(client)
    events: list[dict[str, Any]] = []

    async def consume() -> None:
        async for event in client.subscribe():
            events.append(event)

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0.05)  # subscribe before the first call: the loop must still be bound
    job_id = (await client.call("test.start", {"mode": "quick"}))["job_id"]
    final = await client.job_wait(job_id, timeout=5)
    await asyncio.sleep(0.1)
    consumer.cancel()
    with suppress(asyncio.CancelledError):
        await consumer

    assert final["state"] == "succeeded"
    assert final["result"] == {"finished": True}
    assert final["progress"] == {"done": 2, "total": 2}
    states = [e["state"] for e in events if e["type"] == "job.state"]
    assert states == ["queued", "running", "succeeded"]
    progress = [e["done"] for e in events if e["type"] == "job.progress"]
    assert progress == [1, 2]
    assert all({"type", "kb", "at", "job_id"} <= set(e) for e in events)
    assert events.index(next(e for e in events if e["type"] == "job.progress")) > 0


async def test_cancel_then_wait_ends_cancelled(client: KbClient) -> None:
    _engine_of(client)
    job_id = (await client.call("test.start", {"mode": "loop"}))["job_id"]
    await client.job_cancel(job_id)
    assert (await client.job_wait(job_id, timeout=5))["state"] == "cancelled"


async def test_wait_times_out_while_the_job_runs(client: KbClient) -> None:
    _engine_of(client)
    job_id = (await client.call("test.start", {"mode": "gate"}))["job_id"]
    with pytest.raises(TimeoutError):
        await client.job_wait(job_id, timeout=0.1)
    assert (await client.job_status(job_id))["state"] in {"queued", "running"}
    GATE.set()
    assert (await client.job_wait(job_id, timeout=5))["state"] == "succeeded"


async def test_a_write_on_a_read_only_base_is_refused(client: KbClient, tmp_path: Path) -> None:
    engine = _engine_of(client)
    locked = FakeKb(new_ulid(), tmp_path / "locked", read_only=True)
    engine.register_kb(locked)
    with pytest.raises(TctError) as caught:
        await client.call("test.write", {"kb": locked.kb_id})
    assert caught.value.code == ErrorCode.kb_read_only
    assert await client.call("test.read", {"kb": locked.kb_id}) == {"value": "read"}


async def test_open_and_close_are_thin_wrappers_over_kb_commands(
    client: KbClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, dict[str, Any] | None]] = []

    async def record(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append((method, params))
        return {}

    monkeypatch.setattr(client, "call", record)
    await client.open_kb(tmp_path)
    await client.close_kb("some-kb")
    assert calls == [("kb.open", {"path": str(tmp_path)}), ("kb.close", {"kb": "some-kb"})]


async def test_closing_the_client_cancels_running_jobs_and_closes_bases(
    tct_home: Path, tmp_path: Path
) -> None:
    async with InProcessClient(TctHome(tct_home)) as local:
        assert isinstance(local, InProcessClient)
        local.engine.jobs.register("test.job", _job)
        kb = FakeKb(new_ulid(), tmp_path / "base")
        local.engine.register_kb(kb)
        job_id = (await local.call("test.start", {"mode": "loop"}))["job_id"]
    assert local.engine.jobs.status(job_id)["state"] == "cancelled"
    assert kb.closed


async def test_a_base_can_be_created_opened_and_closed_through_the_client(
    client: KbClient, tmp_path: Path
) -> None:
    folder = tmp_path / "base"
    folder.mkdir()
    created = await client.call("kb.init", {"path": str(folder), "name": "Contract"})
    assert created["created"] is True and created["name"] == "Contract"
    opened = await client.open_kb(folder)
    assert opened["kb_id"] == created["kb_id"] and opened["read_only"] is False
    await client.close_kb(created["kb_id"])
    with pytest.raises(TctError) as caught:
        await client.close_kb(created["kb_id"])  # no longer open
    assert caught.value.code == ErrorCode.kb_not_found


async def test_the_history_of_a_new_base_is_readable_through_the_client(
    client: KbClient, tmp_path: Path
) -> None:
    folder = tmp_path / "base"
    folder.mkdir()
    created = await client.call("kb.init", {"path": str(folder), "name": "Contract"})
    await client.open_kb(folder)
    log = await client.call("kb.log", {"kb": created["kb_id"]})
    assert log["next_cursor"] is None
    [event] = log["events"]
    assert event["kind"] == "init" and event["data"]["kb_id"] == created["kb_id"]
    assert {"v", "id", "at", "by", "actor", "kind", "data", "summary"} <= set(event)
    assert (await client.call("kb.log", {"kinds": ["scan"]}))["events"] == []
    with pytest.raises(TctError) as caught:
        await client.call("kb.log", {"limit": 0})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_the_index_of_a_base_can_be_rebuilt_through_the_client(
    client: KbClient, tmp_path: Path
) -> None:
    folder = tmp_path / "base"
    folder.mkdir()
    created = await client.call("kb.init", {"path": str(folder), "name": "Contract"})
    await client.open_kb(folder)
    rebuilt = await client.call("kb.rebuild", {"kb": created["kb_id"]})
    assert rebuilt == {
        "scope": "index",
        "shards_replayed": 0,
        "documents": 0,
        "contents": 0,
        "nodes": None,
        "relations": None,
        "skipped": None,
    }
    graph = await client.call("kb.rebuild", {"kb": created["kb_id"], "scope": "graph"})
    assert graph["scope"] == "graph" and graph["nodes"] == 0 and graph["documents"] is None


async def test_a_base_can_be_scanned_and_its_documents_listed_through_the_client(
    client: KbClient, tmp_path: Path
) -> None:
    folder = tmp_path / "base"
    folder.mkdir()
    for number in range(3):
        target = folder / f"file-{number}.txt"
        target.write_text(f"content {number}", encoding="utf-8")
        os.utime(target, (1_500_000_000, 1_500_000_000))  # old: the racy rule does not apply
    created = await client.call("kb.init", {"path": str(folder), "name": "Contract"})
    await client.open_kb(folder)
    kb = created["kb_id"]
    started = await client.call("kb.scan", {"kb": kb})
    assert set(started) == {"job_id"}
    status = await client.job_wait(started["job_id"], timeout=30)
    assert status["state"] == "succeeded" and status["kind"] == "scan"
    result = status["result"]
    assert result["scan_id"] == started["job_id"]
    assert result["counts"]["new"] == 3 and result["hashed_files"] == 3 and result["errors"] == []
    listing = await client.call("doc.list", {"kb": kb})
    assert listing["next_cursor"] is None and len(listing["items"]) == 3
    assert {item["state"] for item in listing["items"]} == {"new"}
    assert all(
        {"doc_id", "path", "content_id", "from", "level"} <= set(i) for i in listing["items"]
    )
    page = await client.call("doc.list", {"kb": kb, "limit": 2})
    assert len(page["items"]) == 2 and page["next_cursor"] == page["items"][-1]["doc_id"]
    # an unchanged rescan: nothing hashed, and the earlier "new" documents read "unchanged"
    again = await client.job_wait((await client.call("kb.scan", {"kb": kb}))["job_id"], timeout=30)
    assert again["result"]["counts"]["unchanged"] == 3 and again["result"]["hashed_files"] == 0
    states = {i["state"] for i in (await client.call("doc.list", {"kb": kb}))["items"]}
    assert states == {"unchanged"}
    log = await client.call("kb.log", {"kb": kb, "kinds": ["scan"]})
    assert [e["data"]["scan_id"] for e in log["events"]] == [again["job_id"], started["job_id"]]
    with pytest.raises(TctError) as caught:
        await client.call("doc.list", {"kb": kb, "limit": 501})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_a_value_that_is_not_json_is_refused_before_it_is_sent(
    client: KbClient, tmp_path: Path
) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("kb.init", {"path": tmp_path})  # a Path is not JSON
    assert caught.value.code == ErrorCode.invalid_argument
