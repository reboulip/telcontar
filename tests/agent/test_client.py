"""``EngineClient``: the runtime calls the engine from its own thread and loop; the calls and the
events stay on the engine's loop, under the runtime's actor."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from telcontar.agent.client import EngineClient
from telcontar.core.client import InProcessClient
from telcontar.core.context import EMBEDDED_JOB_CLIENT
from telcontar.core.errors import ErrorCode, TctError

JOB = f"mcp:{EMBEDDED_JOB_CLIENT}"


def in_another_thread(work: Any) -> Any:
    """Run ``work()`` on a new loop in a worker thread, as a runtime job does."""
    return asyncio.to_thread(lambda: asyncio.run(work()))


async def test_a_call_from_another_loop_runs_on_the_engines_loop(
    client: InProcessClient, kb: str
) -> None:
    engine_loop = client.engine.loop
    assert engine_loop is asyncio.get_running_loop()
    runtime = EngineClient(client.engine, JOB)

    async def work() -> dict[str, Any]:
        return await runtime.call("kb.status", {"kb": kb})

    status = await in_another_thread(work)
    assert status["documents"]["tracked"] == 2
    assert client.engine.loop is engine_loop  # never moved to the runtime's loop


async def test_events_reach_a_subscriber_on_another_loop_without_moving_the_engine(
    client: InProcessClient, kb: str
) -> None:
    engine_loop = client.engine.loop
    runtime = EngineClient(client.engine, JOB)
    subscribed = asyncio.Event()

    async def work() -> dict[str, Any]:
        events = runtime.subscribe()
        first = asyncio.ensure_future(anext(events))
        await asyncio.sleep(0)  # the listener is added once the generator starts
        engine_loop.call_soon_threadsafe(subscribed.set)
        event = await asyncio.wait_for(first, 5)
        await events.aclose()
        return event

    pending = asyncio.ensure_future(in_another_thread(work))
    await subscribed.wait()
    client.engine.notify("kb.dirty", kb)
    event = await asyncio.wait_for(pending, 10)
    assert (event["type"], event["kb"]) == ("kb.dirty", kb)
    assert client.engine.loop is engine_loop


async def test_it_calls_as_the_runtime_and_closing_it_leaves_the_engine(
    client: InProcessClient, kb: str
) -> None:
    runtime = EngineClient(client.engine, JOB)
    with pytest.raises(TctError) as caught:
        await runtime.call("runtime.providers")
    assert caught.value.code == ErrorCode.approval_required
    await runtime.aclose()
    assert (await client.call("kb.status", {"kb": kb}))["documents"]["tracked"] == 2
    with pytest.raises(ValueError):
        EngineClient(client.engine, "cli")
