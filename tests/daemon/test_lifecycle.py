"""The daemon as a real process: start on demand, handshake, work, stop and idle stop."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.locks import FileLock
from telcontar.daemon import protocol, transport
from telcontar.daemon import server as server_module
from telcontar.daemon.client import DaemonClient
from telcontar.daemon.endpoint import resolve
from telcontar.daemon.server import Daemon
from telcontar.daemon.spawn import pid_alive
from tests.daemon.conftest import daemon_pid, wait_until
from tests.support.scan import build_tree


async def test_the_first_call_starts_the_daemon_and_a_second_client_reuses_it(
    daemon_home: TctHome,
) -> None:
    async with DaemonClient(daemon_home) as first:
        info = await first.connect()
        assert info["protocol"] == protocol.PROTOCOL
        assert info["home"] == str(daemon_home.root)  # the daemon runs for this home, not another
        assert pid_alive(info["pid"]) and info["pid"] == daemon_pid(daemon_home)
        assert first.launched is not None
        async with DaemonClient(daemon_home) as second:
            assert (await second.connect())["pid"] == info["pid"]
            assert second.launched is None  # it only connected
            assert (await second.call("daemon.status"))["clients"] == 2
    read_only = set(info["read_only_methods"])
    assert {"kb.status", "daemon.status", "job.status"} <= read_only
    assert "kb.scan" not in read_only


async def test_a_base_is_created_scanned_and_read_through_the_daemon(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 6)
    async with DaemonClient(daemon_home, client="mcp:test") as client:
        created = await client.call("kb.init", {"path": str(base)})
        opened = await client.open_kb(base)
        assert opened["kb_id"] == created["kb_id"]
        started = await client.call("kb.scan", {"kb": opened["kb_id"]})
        status = await client.job_wait(started["job_id"], 60)
        assert status["state"] == "succeeded", status["error"]
        assert status["result"]["counts"]["new"] == 6
        overview = await client.call("kb.status", {"kb": opened["kb_id"]})
        assert overview["documents"]["tracked"] == 6
        log = await client.call("kb.log", {"kb": opened["kb_id"]})
        assert {event["actor"] for event in log["events"]} >= {"mcp:test"}  # the hello's client


async def test_an_error_keeps_its_code_over_the_wire(daemon_home: TctHome, tmp_path: Path) -> None:
    async with DaemonClient(daemon_home) as client:
        with pytest.raises(TctError) as unknown:
            await client.call("nope.nothing")
        assert unknown.value.code == ErrorCode.not_supported
        with pytest.raises(TctError) as missing:
            await client.call("job.status", {"job_id": "01M965EHFXJD00QV0K0WE0G535"})
        assert missing.value.code == ErrorCode.job_not_found


async def test_a_relative_path_or_base_reference_is_refused(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        with pytest.raises(TctError) as path:
            await client.call("kb.open", {"path": "relative/folder"})
        assert path.value.code == ErrorCode.invalid_argument
        with pytest.raises(TctError) as ref:
            await client.call("kb.status", {"kb": "relative/folder"})
        assert ref.value.code == ErrorCode.invalid_argument


async def _raw(home: TctHome) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await transport.connect(resolve(home).address)


async def _exchange(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, method: str, **params: Any
) -> dict[str, Any]:
    request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    writer.write(protocol.encode(request))
    await writer.drain()
    return protocol.decode(await asyncio.wait_for(reader.readline(), 10))


async def test_the_hello_must_come_first(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        await client.connect()
    reader, writer = await _raw(daemon_home)
    reply = await _exchange(reader, writer, "kb.status")
    assert reply["error"]["data"]["code"] == "not_supported"
    writer.close()


async def test_an_older_client_is_refused_and_the_daemon_stays(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        pid = (await client.connect())["pid"]
        reader, writer = await _raw(daemon_home)
        reply = await _exchange(reader, writer, "rpc.hello", protocol=0, client="old")
        assert reply["error"]["data"]["code"] == "not_supported"
        assert reply["error"]["data"]["data"] == {"daemon_protocol": 1, "client_protocol": 0}
        writer.close()
        assert (await client.call("daemon.status"))["pid"] == pid


async def test_a_newer_client_makes_the_daemon_drain_and_stop(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        pid = (await client.connect())["pid"]
        reader, writer = await _raw(daemon_home)
        reply = await _exchange(reader, writer, "rpc.hello", protocol=99, client="new")
        assert reply["error"]["data"]["code"] == "not_supported"
        writer.close()
    assert wait_until(lambda: not pid_alive(pid), 10)  # no job runs: it gives way at once


async def test_daemon_stop_ends_the_process_and_empties_its_pid_file(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        pid = (await client.connect())["pid"]
        assert (await client.call("daemon.stop")) == {"stopping": True, "interrupted": 0}
    assert wait_until(lambda: not pid_alive(pid), 10)
    endpoint = resolve(daemon_home)
    assert wait_until(lambda: endpoint.pid_file.read_text(encoding="ascii") == "", 5)
    assert daemon_pid(daemon_home) is None  # an empty pid file means no daemon
    with pytest.raises(OSError):  # the socket file may stay (no deletion API); nobody answers
        await transport.connect(endpoint.address)


async def test_the_daemon_stops_when_idle_but_not_while_a_client_stays(
    daemon_home: TctHome,
) -> None:
    (daemon_home.root / "config.toml").write_text(
        "[daemon]\nidle_timeout = 1.0\n", encoding="utf-8"
    )
    async with DaemonClient(daemon_home) as client:
        pid = (await client.connect())["pid"]
        await asyncio.sleep(2.5)  # longer than the timeout, with a client connected
        assert pid_alive(pid)
        assert (await client.call("daemon.status"))["pid"] == pid
    assert wait_until(lambda: not pid_alive(pid), 10)


async def test_the_time_the_computer_sleeps_is_not_idle_time(
    daemon_home: TctHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(server_module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    daemon = Daemon(resolve(daemon_home), Engine(daemon_home), 0.8)
    daemon.watchers = None
    watcher = asyncio.create_task(daemon.watch_idle())
    await asyncio.sleep(0.3)
    clock[0] += 3600  # the computer slept
    await asyncio.sleep(0.5)
    assert not daemon.stopping.is_set()
    clock[0] += 1  # then nobody came
    await asyncio.wait_for(watcher, 5)
    assert daemon.stopping.is_set()


async def test_a_daemon_waits_for_the_one_that_is_still_stopping(daemon_home: TctHome) -> None:
    """A stop gives the jobs 5 s: a daemon that gives up before leaves the client with none."""
    endpoint = resolve(daemon_home)
    endpoint.daemon_dir.mkdir(parents=True, exist_ok=True)
    lock = FileLock(endpoint.daemon_lock)
    assert lock.acquire(timeout=1)
    asyncio.get_running_loop().call_later(5.5, lock.release)
    async with DaemonClient(daemon_home) as client:
        assert await client.connect()


async def test_a_second_daemon_exits_quietly(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home) as client:
        pid = (await client.connect())["pid"]
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "telcontar", "daemon", "--home", str(daemon_home.root)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert (await client.call("daemon.status"))["pid"] == pid  # the first one is untouched


def _tct(*args: str, home: TctHome) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "telcontar", *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_the_cli_uses_the_daemon_and_manages_it(daemon_home: TctHome, tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 3)
    assert json.loads(_tct("daemon", "--status", "--json", home=daemon_home).stdout) == {
        "running": False
    }
    assert _tct("init", str(base), home=daemon_home).returncode == 0
    scanned = _tct("scan", "--kb", str(base), "--json", home=daemon_home)
    assert json.loads(scanned.stdout)["counts"]["new"] == 3
    status = json.loads(_tct("daemon", "--status", "--json", home=daemon_home).stdout)
    assert status["running"] is True and status["pid"] == daemon_pid(daemon_home)
    assert status["open_kbs"] == 1  # the base stays open in the daemon between commands
    stopped = json.loads(_tct("daemon", "--stop", "--json", home=daemon_home).stdout)
    assert stopped["stopping"] is True
    assert wait_until(lambda: not pid_alive(status["pid"]), 10)
