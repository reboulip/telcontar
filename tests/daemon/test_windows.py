"""Windows-only checks: the pipe's access control, and a daemon that outlives a closed Job Object.

These cannot run in the Linux dev container. They run on ``ci-windows.yml`` (a GitHub runner is an
elevated admin inside its own Job Object, which a managed PC is not: the managed-PC proof of the
launch is a manual check at Gate G2, ADR-06).
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.home import TctHome
from telcontar.daemon import spawn
from telcontar.daemon.client import DaemonClient
from telcontar.daemon.endpoint import resolve
from tests.daemon.conftest import wait_until

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows named pipes and jobs")

REPO_ROOT = Path(__file__).resolve().parents[2]


async def test_the_pipe_dacl_has_one_ace_for_the_current_user(daemon_home: TctHome) -> None:
    import win32file
    import win32security

    from telcontar.daemon import _win32

    async with DaemonClient(daemon_home) as client:
        await client.connect()
        address = resolve(daemon_home).address
        handle = win32file.CreateFile(
            address,
            win32file.GENERIC_READ | win32file.GENERIC_WRITE,
            0,
            None,
            win32file.OPEN_EXISTING,
            0,
            None,
        )
        descriptor = win32security.GetSecurityInfo(
            handle, win32security.SE_KERNEL_OBJECT, win32security.DACL_SECURITY_INFORMATION
        )
        handle.Close()
    dacl = descriptor.GetSecurityDescriptorDacl()
    assert dacl.GetAceCount() == 1
    (ace_type, _flags), _mask, sid = dacl.GetAce(0)
    assert ace_type == 0  # ACCESS_ALLOWED
    assert win32security.ConvertSidToStringSid(sid) == _win32.current_user_sid()


async def test_the_pipe_refuses_a_network_path_and_a_second_first_instance(
    daemon_home: TctHome,
) -> None:
    import win32file
    import win32pipe

    async with DaemonClient(daemon_home) as client:
        await client.connect()
        address = resolve(daemon_home).address
        remote = address.replace(r"\\.", r"\\localhost", 1)
        with pytest.raises(Exception):  # noqa: B017, PT011  (pywintypes.error)
            win32file.CreateFile(
                remote,
                win32file.GENERIC_READ | win32file.GENERIC_WRITE,
                0,
                None,
                win32file.OPEN_EXISTING,
                0,
                None,
            ).Close()
        with pytest.raises(Exception):  # noqa: B017, PT011
            win32pipe.CreateNamedPipe(
                address,
                win32pipe.PIPE_ACCESS_DUPLEX | 0x00080000,  # FILE_FLAG_FIRST_PIPE_INSTANCE
                win32pipe.PIPE_TYPE_BYTE,
                win32pipe.PIPE_UNLIMITED_INSTANCES,
                4096,
                4096,
                0,
                None,
            ).Close()
        assert (await client.call("daemon.status"))["home"] == str(daemon_home.root)


async def test_a_daemon_started_through_wmi_gets_its_directories_as_arguments(
    daemon_home: TctHome,
) -> None:
    """WMI inherits no environment: the daemon must still serve the test home."""
    endpoint = resolve(daemon_home)
    how = await asyncio.to_thread(spawn.start_daemon, endpoint, None, method="wmi")
    assert how == "wmi"
    async with DaemonClient(daemon_home, autostart=False) as client:
        async with asyncio.timeout(30):
            while True:
                try:
                    info = await client.connect()
                    break
                except Exception:  # not listening yet
                    await asyncio.sleep(0.2)
        assert info["home"] == str(daemon_home.root)


async def test_a_daemon_survives_the_close_of_a_kill_on_close_job(daemon_home: TctHome) -> None:
    import win32api
    import win32job

    child = subprocess.Popen(
        [sys.executable, "-m", "tests.daemon.job_child"],
        cwd=REPO_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdin is not None and child.stdout is not None
    try:
        real_pid = json.loads(await asyncio.to_thread(child.stdout.readline))["pid"]
        job = win32job.CreateJobObject(None, "")
        kind = win32job.JobObjectExtendedLimitInformation
        limits = win32job.QueryInformationJobObject(job, kind)
        # No BREAKAWAY_OK: the job offers no way out except the launch chain's own (WMI).
        limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, kind, limits)
        process = win32api.OpenProcess(0x0101, False, real_pid)  # SET_QUOTA | TERMINATE
        win32job.AssignProcessToJobObject(job, process)
        win32api.CloseHandle(process)
        child.stdin.write("go\n")
        child.stdin.flush()
        info: dict[str, Any] = json.loads(await asyncio.to_thread(child.stdout.readline))
        win32api.CloseHandle(job)  # kills the child, and everything still in the job
        await asyncio.sleep(1.5)
        assert spawn.pid_alive(info["pid"]), f"the daemon died with its host (launched: {info})"
        async with DaemonClient(daemon_home, autostart=False) as client:
            assert (await client.connect())["pid"] == info["pid"]
    finally:
        child.kill()
        wait_until(lambda: child.poll() is not None, 5)
