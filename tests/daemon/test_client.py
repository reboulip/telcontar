"""``DaemonClient``: lazy connection, what is resent after a lost connection, and events."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from telcontar.daemon.spawn import pid_alive
from tests.daemon.conftest import daemon_pid, hard_kill
from tests.support.scan import build_tree


async def test_nothing_happens_before_the_first_call(daemon_home: TctHome) -> None:
    client = DaemonClient(daemon_home)
    assert not client.connected
    assert daemon_pid(daemon_home) is None  # constructing a client starts nothing
    await client.aclose()


async def test_without_autostart_a_missing_daemon_is_daemon_unavailable(
    daemon_home: TctHome,
) -> None:
    async with DaemonClient(daemon_home, autostart=False) as client:
        with pytest.raises(TctError) as caught:
            await client.connect()
    assert caught.value.code == ErrorCode.daemon_unavailable
    assert "tct daemon --status" in caught.value.hint
    assert daemon_pid(daemon_home) is None


async def test_a_read_survives_a_killed_daemon_and_starts_a_new_one(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        old = (await client.connect())["pid"]
        hard_kill(old)
        async with asyncio.timeout(5):
            while client.connected:  # the reader notices the closed socket
                await asyncio.sleep(0.02)
        status = await client.call("daemon.status")  # a read: the client reconnects and resends
        assert status["pid"] != old
        assert pid_alive(status["pid"])


async def test_a_write_cut_off_by_a_lost_connection_is_not_resent(
    daemon_home: TctHome, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with DaemonClient(daemon_home) as client:
        await client.connect()
        sent: list[str] = []
        real_send = client._send

        async def cut(method: str, params: dict[str, Any]) -> Any:
            sent.append(method)
            if method == "kb.init":
                raise ConnectionError("cut")
            return await real_send(method, params)

        monkeypatch.setattr(client, "_send", cut)
        with pytest.raises(TctError) as caught:
            await client.call("kb.init", {"path": str(tmp_path)})
        assert caught.value.code == ErrorCode.daemon_unavailable
        assert "may or may not have run" in caught.value.hint
        assert sent.count("kb.init") == 1  # never sent twice: the daemon may have applied it

        sent.clear()
        cuts = {"left": 1}

        async def cut_once(method: str, params: dict[str, Any]) -> Any:
            sent.append(method)
            if method == "daemon.status" and cuts["left"]:
                cuts["left"] -= 1
                raise ConnectionError("cut")
            return await real_send(method, params)

        monkeypatch.setattr(client, "_send", cut_once)
        assert (await client.call("daemon.status"))["pid"] == daemon_pid(daemon_home)
        assert sent.count("daemon.status") == 2  # a read is resent once


async def _next(events: Any, wanted: str, timeout: float = 30) -> dict[str, Any]:
    async with asyncio.timeout(timeout):
        async for event in events:
            if event["type"] == wanted:
                return event  # type: ignore[no-any-return]
    raise AssertionError(f"no {wanted} event")


async def test_each_subscriber_gets_the_job_events(daemon_home: TctHome, tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    async with DaemonClient(daemon_home) as client:
        created = await client.call("kb.init", {"path": str(base)})
        await client.open_kb(base)
        first, second = client.subscribe(), client.subscribe()
        waiting = [
            asyncio.create_task(_next(first, "job.state")),
            asyncio.create_task(_next(second, "job.state")),
        ]
        await asyncio.sleep(0.2)  # both are subscribed before the scan starts
        started = await client.call("kb.scan", {"kb": created["kb_id"]})
        events = await asyncio.gather(*waiting)
        assert {event["job_id"] for event in events} == {started["job_id"]}
        assert {event["kind"] for event in events} == {"scan"}
        await first.aclose()
        await second.aclose()


async def test_a_subscriber_is_told_when_the_daemon_restarted(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        old = (await client.connect())["pid"]
        events = client.subscribe()
        reading = asyncio.create_task(_next(events, "daemon.reconnected", timeout=30))
        await asyncio.sleep(0.2)
        hard_kill(old)
        event = await reading
        assert event["kb"] is None
        assert client.info["pid"] != old  # it reconnected to a new daemon
        await events.aclose()


async def test_a_refused_hello_leaves_the_client_disconnected(
    daemon_home: TctHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telcontar.daemon import protocol

    async with DaemonClient(daemon_home) as client:
        await client.connect()  # starts the daemon
        await client._drop()
        monkeypatch.setattr(protocol, "PROTOCOL", 0)  # now this client is older than the daemon
        with pytest.raises(TctError) as caught:
            await client.connect()
        assert caught.value.code == ErrorCode.not_supported
        assert not client.connected and client._writer is None
