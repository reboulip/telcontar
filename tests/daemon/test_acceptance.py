"""Phase 31 acceptance on the daemon: scenarios S2, S5, S6, S9 and S10 of the POC (POC-6).

S1, S3 and S4 are measurements, not contracts. S7 (idle stop) is in ``test_lifecycle.py`` and S8
(access control) in ``test_endpoint.py`` / ``test_windows.py``; the other-user part of S8 is a
manual check at Gate G2. Every scenario runs on both operating systems, with real processes.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

from mcp import Client

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from telcontar.daemon.spawn import pid_alive
from tests.daemon.conftest import daemon_pid, hard_kill, wait_until
from tests.mcp.conftest import server_params
from tests.support.scan import build_tree

BIG = 400  # files, their text read too: a scan that lasts a few seconds, so a kill lands in the middle


async def _base(home: TctHome, tmp_path: Path, files: int) -> tuple[Path, str]:
    base = tmp_path / "base"
    build_tree(base, files)
    async with DaemonClient(home) as daemon:
        await daemon.call("kb.init", {"path": str(base)})
        return base, (await daemon.open_kb(base))["kb_id"]


def _tct(home: TctHome, *args: str) -> subprocess.Popen[str]:
    import os

    env = {k: v for k, v in os.environ.items() if k != "TCT_IN_PROCESS"} | {
        "TCT_HOME": str(home.root)
    }
    return subprocess.Popen(
        [sys.executable, "-m", "telcontar", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


async def test_s2_five_clients_that_start_at_once_get_one_daemon(daemon_home: TctHome) -> None:
    clients = [DaemonClient(daemon_home, client=f"racer-{n}") for n in range(5)]
    try:
        infos = await asyncio.gather(*(client.connect() for client in clients))
        assert len({info["pid"] for info in infos}) == 1
        assert daemon_pid(daemon_home) == infos[0]["pid"]
    finally:
        await asyncio.gather(*(client.aclose() for client in clients))


async def test_s5_two_clis_and_the_mcp_facade_scan_one_base_without_a_lock_error(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base, kb = await _base(daemon_home, tmp_path, 400)
    first = _tct(daemon_home, "scan", "--kb", str(base), "--json")
    second = _tct(daemon_home, "scan", "--kb", str(base), "--json")
    async with Client(server_params(daemon_home, "--kb", str(base))) as mcp:
        reply = await mcp.call_tool("kb_scan", {})
        if reply.is_error:  # a CLI scan was already running: the stable answer, not a lock error
            assert reply.structured_content["code"] == "job_running"
        else:
            job = reply.structured_content["job_id"]
            for _ in range(600):
                state = (await mcp.call_tool("job_status", {"job_id": job})).structured_content
                if state["state"] not in ("queued", "running"):
                    break
                await asyncio.sleep(0.1)
            assert state["state"] == "succeeded"
    for process in (first, second):
        out, err = await asyncio.to_thread(process.communicate, timeout=120)
        assert process.returncode == 0, err
        assert "counts" in json.loads(out)  # a summary, not an error
    async with DaemonClient(daemon_home) as daemon:
        status = await daemon.call("kb.status", {"kb": kb})
        assert status["documents"]["tracked"] == 400


async def test_s6_a_client_killed_in_the_middle_of_a_scan_does_not_stop_it(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base, kb = await _base(daemon_home, tmp_path, BIG)
    process = _tct(daemon_home, "scan", "--kb", str(base), "--json")
    async with DaemonClient(daemon_home) as watcher:
        async with asyncio.timeout(60):
            while not (await watcher.call("kb.status", {"kb": kb}))["jobs"]:
                await asyncio.sleep(0.05)  # the scan is running
        job_id = (await watcher.call("kb.status", {"kb": kb}))["jobs"][0]["job_id"]
        process.kill()
        await asyncio.to_thread(process.communicate)
        done = await watcher.job_wait(job_id, 120)
        assert done["state"] == "succeeded", done
        assert done["result"]["counts"]["new"] == BIG


async def test_s9_the_daemon_outlives_the_process_that_started_it(daemon_home: TctHome) -> None:
    from tests.daemon.test_windows import REPO_ROOT

    child = subprocess.Popen(
        [sys.executable, "-m", "tests.daemon.job_child"],
        cwd=REPO_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdin is not None and child.stdout is not None
    try:
        await asyncio.to_thread(child.stdout.readline)  # its pid line
        child.stdin.write("go\n")
        child.stdin.flush()
        info = json.loads(await asyncio.to_thread(child.stdout.readline))
    finally:
        child.kill()
        await asyncio.to_thread(child.wait)
    await asyncio.sleep(1.0)
    assert pid_alive(info["pid"]), "the daemon died with the process that launched it"
    async with DaemonClient(daemon_home, autostart=False) as client:
        assert (await client.connect())["pid"] == info["pid"]


async def test_s10_a_daemon_killed_during_a_scan_resumes_it_once(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base, kb = await _base(daemon_home, tmp_path, BIG)
    async with DaemonClient(daemon_home) as client:
        old = (await client.connect())["pid"]
        job_id = (await client.call("kb.scan", {"kb": kb}))["job_id"]
        async with asyncio.timeout(60):
            while (await client.call("job.status", {"job_id": job_id}))["state"] != "running":
                await asyncio.sleep(0.02)
        hard_kill(old)
        async with asyncio.timeout(30):
            while True:  # the client reconnects and starts a new daemon; opening the base resumes
                try:
                    await client.open_kb(base)
                    break
                except TctError as exc:
                    assert exc.code == ErrorCode.daemon_unavailable
                    await asyncio.sleep(0.1)
        assert client.info["pid"] != old
        done = await client.job_wait(job_id, 120)
        assert done["state"] == "succeeded", done
        assert done["result"]["counts"]["new"] == BIG
        scans = await client.call("kb.log", {"kb": kb, "kinds": ["scan"], "limit": 50})
        assert len(scans["events"]) == 1  # one scan in the history: resumed, not run twice
    assert wait_until(lambda: daemon_pid(daemon_home) is not None, 5)
