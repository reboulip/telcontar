"""POC-6 scenarios. Records one result per scenario and never aborts on a failure.

    uv run --no-sync python spikes/daemon-ipc/harness.py [--only S1,S8] [--out results.json]

All state lives under a temporary directory used as TCT_HOME; every process is stopped at the end.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import os
import platform
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import endpoint as ep  # noqa: E402
import protocol  # noqa: E402
import transport  # noqa: E402
from core import Core  # noqa: E402
from kbclient import DaemonClient, InProcessClient  # noqa: E402
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import (  # noqa: E402
    DEFAULT_INHERITED_ENV_VARS,
    get_default_environment,
    stdio_client,
)
from protocol import RpcError  # noqa: E402

WINDOWS = sys.platform == "win32"
CLI = str(HERE / "cli.py")
RELAY = str(HERE / "relay.py")


# --- processes ------------------------------------------------------------------------------


def pid_alive(pid: int) -> bool:
    if WINDOWS:
        import win32api
        import win32process

        try:
            handle = win32api.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        except Exception:
            return False
        try:
            return win32process.GetExitCodeProcess(handle) == 259  # STILL_ACTIVE
        finally:
            win32api.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    return not (stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] == "Z")


def hard_kill(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGTERM if WINDOWS else signal.SIGKILL)  # TerminateProcess on Windows
    except OSError:
        pass


async def wait_until(predicate, timeout: float, tick: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(tick)
    return True


def daemon_pid(home: Path) -> int | None:
    try:
        return int((home / "daemon" / "daemon.pid").read_text())
    except (OSError, ValueError):
        return None


def log_text(home: Path) -> str:
    parts = []
    for name in ("daemon.log", "daemon.err"):
        path = home / "daemon" / name
        if path.exists():
            parts.append(path.read_text(errors="replace"))
    return "".join(parts)


def leftovers(root: Path) -> list[int]:
    """Processes whose command line mentions the run directory (Linux)."""
    found = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if str(root).encode() in entry.read_bytes() and int(entry.parent.name) != os.getpid():
                found.append(int(entry.parent.name))
        except OSError:
            continue
    return found


def child_env(home: Path, **extra: str) -> dict[str, str]:
    env = dict(os.environ) | {"TCT_HOME": str(home)} | extra
    return env


async def run_cli(home: Path, *args: str) -> tuple[int, list[dict[str, Any]], str]:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        CLI,
        *args,
        env=child_env(home),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    async with asyncio.timeout(120):
        out, err = await process.communicate()
    lines = [json.loads(line) for line in out.decode().splitlines() if line.strip()]
    return process.returncode or 0, lines, err.decode(errors="replace")


@asynccontextmanager
async def relay_session(home: Path):
    # get_default_environment() mirrors what a runtime built on the SDK would pass.
    env = get_default_environment() | {"TCT_HOME": str(home)}
    for name in ("TCT_IDLE_TIMEOUT", "TCT_DETACH"):
        if name in os.environ:
            env[name] = os.environ[name]
    params = StdioServerParameters(command=sys.executable, args=[RELAY], env=env)
    with open(home / "relay.err", "a", encoding="utf-8") as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


async def tool(session: ClientSession, name: str, **arguments: Any) -> dict[str, Any]:
    result = await session.call_tool(name, arguments)
    if result.isError:
        raise RuntimeError(f"{name}: {result.content}")
    return result.structuredContent or json.loads(result.content[0].text)


def stats(samples_ms: list[float]) -> dict[str, float]:
    ordered = sorted(samples_ms)
    pick = lambda q: round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 3)  # noqa: E731
    return {
        "n": len(ordered),
        "p50_ms": pick(0.50),
        "p95_ms": pick(0.95),
        "p99_ms": pick(0.99),
        "max_ms": round(ordered[-1], 3),
        "mean_ms": round(statistics.fmean(ordered), 3),
    }


async def timed(awaitable) -> tuple[float, Any]:
    start = time.perf_counter()
    value = await awaitable
    return (time.perf_counter() - start) * 1000, value


# --- scenario bookkeeping -------------------------------------------------------------------


class Result:
    def __init__(self, scenario: str, title: str) -> None:
        self.data: dict[str, Any] = {
            "id": scenario,
            "title": title,
            "status": "PASS",
            "checks": {},
            "measured": {},
            "not_run": [],
        }

    def check(self, name: str, ok: bool) -> None:
        self.data["checks"][name] = bool(ok)
        if not ok:
            self.data["status"] = "FAIL"

    def measure(self, name: str, value: Any) -> None:
        self.data["measured"][name] = value

    def not_run(self, what: str) -> None:
        self.data["not_run"].append(what)


# --- scenarios ------------------------------------------------------------------------------


async def s1_cold_start(home: Path, r: Result) -> None:
    api, cli, relay_init, relay_first = [], [], [], []
    for _ in range(10):
        client = DaemonClient(ep.resolve(home))
        elapsed, info = await timed(client.connect())
        api.append(elapsed)
        r.measure("launch_method", client.launched)
        r.measure("daemon_in_job_object", info["in_job_object"])
        await client.call("daemon.stop")
        await client.aclose()
        await wait_until(lambda: daemon_pid(home) is None, 5)
    for _ in range(5):
        elapsed, (code, _out, _err) = await timed(run_cli(home, "ping"))
        r.check("cli ping exit 0", code == 0)
        cli.append(elapsed)
        await run_cli(home, "daemon", "stop")
        await wait_until(lambda: daemon_pid(home) is None, 5)
    for _ in range(5):
        start = time.perf_counter()
        async with relay_session(home) as session:
            relay_init.append((time.perf_counter() - start) * 1000)
            elapsed, _ = await timed(tool(session, "kb_ping"))
            relay_first.append(elapsed)
        await run_cli(home, "daemon", "stop")
        await wait_until(lambda: daemon_pid(home) is None, 5)
    r.measure("client_start_to_handshake", stats(api))
    r.measure("cli_process_cold_ping", stats(cli))
    r.measure("relay_spawn_to_initialize", stats(relay_init))
    r.measure("relay_first_tool_call_cold_daemon", stats(relay_first))
    r.check("handshake within 5 s", max(api) < 5000)
    r.check("relay initialize p50 under 1.5 s", stats(relay_init)["p50_ms"] < 1500)


async def s2_race(home: Path, r: Result) -> None:
    rounds = 5
    for number in range(rounds):
        outcomes = await asyncio.gather(*(run_cli(home, "ping") for _ in range(5)))
        pids = {lines[-1]["daemon"]["pid"] for code, lines, _ in outcomes if code == 0}
        r.check(f"round {number}: five clients succeed", all(o[0] == 0 for o in outcomes))
        r.check(f"round {number}: one daemon pid", len(pids) == 1)
        await run_cli(home, "daemon", "stop")
        await wait_until(lambda: daemon_pid(home) is None, 5)
    log = log_text(home)
    r.measure("daemons_started", log.count(" started pid="))
    r.measure("lost_lock_exits", log.count("another daemon holds the lock"))
    r.check("exactly one daemon per round", log.count(" started pid=") == rounds)


async def s3_ping_latency(home: Path, r: Result) -> None:
    client = DaemonClient(ep.resolve(home))
    await client.connect()
    for _ in range(50):
        await client.call("rpc.ping")
    samples = [(await timed(client.call("rpc.ping")))[0] for _ in range(1000)]
    await client.aclose()
    r.measure("direct_ping", stats(samples))
    r.check("p95 under 5 ms", stats(samples)["p95_ms"] < 5)


async def s4_relay_overhead(home: Path, r: Result) -> None:
    client = DaemonClient(ep.resolve(home))
    await client.connect()
    direct, local, relayed = [], [], []
    async with relay_session(home) as session:
        for _ in range(50):
            await tool(session, "kb_ping")
        for _ in range(500):
            direct.append((await timed(client.call("rpc.ping")))[0])
            local.append((await timed(tool(session, "relay_noop")))[0])
            relayed.append((await timed(tool(session, "kb_ping")))[0])
    await client.aclose()
    r.measure("direct_kbclient", stats(direct))
    r.measure("mcp_call_without_daemon", stats(local))
    r.measure("mcp_call_through_relay_to_daemon", stats(relayed))
    for q in ("p50_ms", "p95_ms"):
        r.measure(f"added_by_relay_{q}", round(stats(relayed)[q] - stats(direct)[q], 3))
        r.measure(f"daemon_hop_inside_relay_{q}", round(stats(relayed)[q] - stats(local)[q], 3))
    r.check("relay adds under 5 ms at p95", r.data["measured"]["added_by_relay_p95_ms"] < 5)


async def s5_concurrent_writers(home: Path, r: Result) -> None:
    client = DaemonClient(ep.resolve(home))
    await client.connect()
    async with relay_session(home) as session:
        start = time.perf_counter()
        first, second, _ = await asyncio.gather(
            run_cli(home, "insert", "--writer", "cli-a", "--count", "500"),
            run_cli(home, "insert", "--writer", "cli-b", "--count", "500"),
            asyncio.gather(
                *(tool(session, "note_add", writer="mcp", value=str(n)) for n in range(200))
            ),
        )
        r.measure("wall_seconds", round(time.perf_counter() - start, 3))
        status = await tool(session, "kb_status")
    await client.aclose()
    r.check("both CLI writers exit 0", first[0] == 0 and second[0] == 0)
    r.measure("final_status", status)
    r.check("1200 rows", status["notes"] == 1200)
    r.check("three writers", status["writers"] == 3)
    r.check("no lock error", "locked" not in (log_text(home) + first[2] + second[2]).lower())
    db = sqlite3.connect(home / "kb" / "state.db")
    r.check("integrity_check ok", db.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
    r.measure("journal_mode", db.execute("PRAGMA journal_mode").fetchone()[0])
    db.close()


async def s6_kill_client(home: Path, r: Result) -> None:
    watcher = DaemonClient(ep.resolve(home))
    await watcher.connect()
    events: list[dict[str, Any]] = []

    async def collect() -> None:
        async for event in watcher.subscribe():
            events.append(event)

    collector = asyncio.create_task(collect())
    await asyncio.sleep(0.2)
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        CLI,
        *("job", "start", "--steps", "30", "--step-ms", "100", "--wait"),
        env=child_env(home),
        stdout=subprocess.PIPE,
    )
    first_line = json.loads(await asyncio.wait_for(process.stdout.readline(), 30))
    job_id = first_line["job_id"]
    while (await watcher.job_status(job_id))["done"] < 5:
        await asyncio.sleep(0.05)
    hard_kill(first_line["client_pid"])
    await process.communicate()
    at_kill = await watcher.job_status(job_id)
    r.check("client killed while job running", at_kill["state"] == "running")
    r.measure("steps_done_at_kill", at_kill["done"])
    await wait_until(lambda: any(e.get("state") == "done" for e in events), 20)
    final = await watcher.job_status(job_id)
    r.check("job completes without its client", final["state"] == "done" and final["done"] == 30)
    r.check("subscriber got progress events", sum(e["type"] == "job.progress" for e in events) > 10)

    writer = await asyncio.create_subprocess_exec(
        sys.executable,
        CLI,
        *("insert", "--writer", "doomed", "--count", "100000"),
        env=child_env(home),
        stdout=subprocess.PIPE,
    )
    writer_pid = json.loads(await asyncio.wait_for(writer.stdout.readline(), 30))["client_pid"]
    while (await watcher.call("kb.status"))["notes"] < 50:
        await asyncio.sleep(0.02)
    hard_kill(writer_pid)
    await writer.communicate()
    await asyncio.sleep(0.5)
    first = (await watcher.call("kb.status"))["notes"]
    await asyncio.sleep(0.3)
    second = (await watcher.call("kb.status"))["notes"]
    r.measure("rows_committed_before_writer_kill", second)
    r.check("daemon serves and row count is stable after killing a writer", first == second > 0)
    cancelled = await watcher.job_start(steps=100, step_ms=100)
    r.check("job cancel", (await watcher.job_cancel(cancelled))["state"] == "cancelled")
    collector.cancel()
    await watcher.aclose()


async def s7_idle_stop(home: Path, r: Result) -> None:
    timeout = 1.5
    os.environ["TCT_IDLE_TIMEOUT"] = str(timeout)
    endpoint = ep.resolve(home)

    client = DaemonClient(endpoint)
    pid = (await client.connect())["pid"]
    await asyncio.sleep(timeout * 2.5)
    r.check("stays up while a client is connected", pid_alive(pid))
    await client.aclose()
    elapsed, stopped = await timed(wait_until(lambda: not pid_alive(pid), timeout + 8))
    r.check("stops after the idle timeout", stopped)
    r.measure("configured_timeout_s", timeout)
    r.measure("observed_stop_after_disconnect_s", round(elapsed / 1000, 2))
    r.check("does not stop before the timeout", elapsed / 1000 >= timeout * 0.9)
    r.check("pid file removed", daemon_pid(home) is None)
    if not WINDOWS:
        r.check("socket file removed", not Path(endpoint.address).exists())

    client = DaemonClient(endpoint)
    pid = (await client.connect())["pid"]
    job_id = await client.job_start(steps=50, step_ms=100)
    await client.aclose()
    await asyncio.sleep(3.5)
    r.check("stays up while a job runs with no client", pid_alive(pid))
    r.check("stops once the job is done", await wait_until(lambda: not pid_alive(pid), 15))
    db = sqlite3.connect(home / "kb" / "state.db")
    [state] = db.execute("SELECT state FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    db.close()
    r.check("job finished before the stop", state == "done")


PROBE = """
import socket, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(5)
try:
    s.connect(sys.argv[1])
    s.sendall(b'{"jsonrpc":"2.0","id":1,"method":"rpc.hello","params":{"protocol":1}}\\n')
    print("answered" if s.recv(4096) else "closed-by-daemon")
except OSError as exc:
    print("refused:" + type(exc).__name__)
"""


def probe(address: str, as_user: str | None) -> str:
    python = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
    command = [python, "-I", "-c", PROBE, address]
    if as_user:
        command = ["sudo", "-n", "-u", as_user, *command]
    done = subprocess.run(command, capture_output=True, text=True, timeout=30, cwd="/")
    return done.stdout.strip() or f"probe-error: {done.stderr.strip()[:200]}"


def mode(path: str | Path) -> str:
    return oct(os.stat(path).st_mode & 0o777)


async def s8_unix(home: Path, r: Result) -> None:
    endpoint = ep.resolve(home)
    client = DaemonClient(endpoint)
    await client.connect()
    sock = Path(endpoint.address)
    r.measure("socket_path", endpoint.address)
    r.check("socket mode 0600", mode(sock) == "0o600")
    r.check("socket directory mode 0700", mode(sock.parent) == "0o700")
    r.check("owner control probe is answered", probe(endpoint.address, None) == "answered")

    sudo = (
        shutil.which("sudo")
        and subprocess.run(["sudo", "-n", "-u", "nobody", "true"], capture_output=True).returncode
        == 0
    )
    if sudo:
        # Open the parents so that only the daemon's own protections remain in the way.
        saved = {p: os.stat(p).st_mode & 0o777 for p in (home.parent, home)}
        for parent in saved:
            os.chmod(parent, 0o755)
        outcome = probe(endpoint.address, "nobody")
        r.measure("other_user_default_modes", outcome)
        r.check("other user refused by file modes", outcome == "refused:PermissionError")
        os.chmod(sock.parent, 0o755)
        os.chmod(sock, 0o666)
        outcome = probe(endpoint.address, "nobody")
        r.measure("other_user_modes_deliberately_opened", outcome)
        r.check(
            "other user refused by SO_PEERCRED",
            outcome
            in ("closed-by-daemon", "refused:ConnectionResetError", "refused:BrokenPipeError"),
        )
        os.chmod(sock.parent, 0o700)
        os.chmod(sock, 0o600)
        for parent, bits in saved.items():
            os.chmod(parent, bits)
    else:
        r.not_run("other-OS-user probes: no passwordless sudo on this machine")
        r.data["status"] = "PARTIAL" if r.data["status"] == "PASS" else r.data["status"]
    await client.aclose()

    deep = home / ("d" * 90)
    deep.mkdir()
    long_endpoint = ep.resolve(deep)
    client = DaemonClient(long_endpoint)
    await client.connect()
    r.measure("long_home_socket_path", long_endpoint.address)
    r.check(
        "long TCT_HOME falls back to a short socket path",
        long_endpoint.address.startswith(f"/tmp/telcontar-{os.getuid()}/"),
    )
    r.check(
        "fallback modes 0700/0600",
        (mode(Path(long_endpoint.address).parent), mode(long_endpoint.address))
        == ("0o700", "0o600"),
    )
    await client.call("daemon.stop")
    await client.aclose()
    await wait_until(lambda: daemon_pid(deep) is None, 5)
    r.measure(
        "XDG_RUNTIME_DIR_inherited_by_mcp_sdk_stdio",
        "XDG_RUNTIME_DIR" in DEFAULT_INHERITED_ENV_VARS,
    )


async def s8_windows(home: Path, r: Result) -> None:
    import win32file
    import win32pipe
    import win32security

    endpoint = ep.resolve(home)
    client = DaemonClient(endpoint)
    await client.connect()
    r.measure("pipe_name", endpoint.address)
    generic_rw = win32file.GENERIC_READ | win32file.GENERIC_WRITE

    handle = win32file.CreateFile(
        endpoint.address, generic_rw, 0, None, win32file.OPEN_EXISTING, 0, None
    )
    descriptor = win32security.GetSecurityInfo(
        handle, win32security.SE_KERNEL_OBJECT, win32security.DACL_SECURITY_INFORMATION
    )
    dacl = descriptor.GetSecurityDescriptorDacl()
    aces = []
    for index in range(dacl.GetAceCount()):
        (ace_type, _flags), access, sid = dacl.GetAce(index)
        aces.append(
            {"type": ace_type, "mask": hex(access), "sid": win32security.ConvertSidToStringSid(sid)}
        )
    handle.Close()
    r.measure("dacl", aces)
    r.check("DACL has exactly one ACE", len(aces) == 1)
    r.check(
        "the ACE allows the current user only",
        bool(aces) and aces[0]["sid"] == ep.current_user_sid() and aces[0]["type"] == 0,
    )

    remote = endpoint.address.replace(r"\\.", r"\\localhost", 1)
    try:
        win32file.CreateFile(remote, generic_rw, 0, None, win32file.OPEN_EXISTING, 0, None).Close()
        outcome = "connected"
    except Exception as exc:
        outcome = f"refused: {exc}"
    r.measure("open_through_network_path", outcome)
    r.check("network path refused (PIPE_REJECT_REMOTE_CLIENTS)", outcome.startswith("refused"))

    try:
        second = win32pipe.CreateNamedPipe(
            endpoint.address,
            win32pipe.PIPE_ACCESS_DUPLEX | 0x00080000,  # FILE_FLAG_FIRST_PIPE_INSTANCE
            win32pipe.PIPE_TYPE_BYTE,
            win32pipe.PIPE_UNLIMITED_INSTANCES,
            4096,
            4096,
            0,
            None,
        )
        second.Close()
        outcome = "created"
    except Exception as exc:
        outcome = f"refused: {exc}"
    r.measure("second_first_instance", outcome)
    r.check("a second 'first instance' is refused", outcome.startswith("refused"))
    await client.call("rpc.ping")
    await client.aclose()
    r.not_run("another OS user is refused: PENDING - maintainer (G0), see probe_pipe.ps1")


async def s8_access_control(home: Path, r: Result) -> None:
    await (s8_windows if WINDOWS else s8_unix)(home, r)


# S9 runs the host in a separate process, because on Windows its Job Object handle only closes
# when that process exits.


async def helper(kind: str, home: Path) -> None:
    if kind in ("sdk-host", "sdk-host-hold"):
        async with relay_session(home) as session:
            await tool(session, "kb_ping")
            info = await tool(session, "daemon_status")
            print(json.dumps(info | {"host_pid": os.getpid()}), flush=True)
            if kind == "sdk-host-hold":
                await asyncio.sleep(60)
    else:  # job-child: wait until the harness has put this process in its job, then start
        print(json.dumps({"pid": os.getpid()}), flush=True)
        sys.stdin.readline()
        client = DaemonClient(ep.resolve(home))
        info = await client.connect()
        print(json.dumps(info | {"launched": client.launched}), flush=True)
        await asyncio.sleep(60)


def start_helper(kind: str, home: Path, **extra: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--helper", kind, "--home", str(home)],
        env=child_env(home, **extra),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=not WINDOWS,
    )


async def read_json(process: subprocess.Popen[str]) -> dict[str, Any]:
    line = await asyncio.wait_for(asyncio.to_thread(process.stdout.readline), 60)
    return json.loads(line)


async def survived(home: Path, pid: int) -> bool:
    await asyncio.sleep(1.5)
    if not pid_alive(pid):
        return False
    client = DaemonClient(ep.resolve(home), autostart=False)
    try:
        return (await client.connect())["pid"] == pid
    except ConnectionError:
        return False
    finally:
        await client.aclose()


async def stop_daemon(home: Path) -> None:
    if pid := daemon_pid(home):
        hard_kill(pid)
        await wait_until(lambda: not pid_alive(pid), 5)
        (home / "daemon" / "daemon.pid").unlink(missing_ok=True)


async def s9_detach(home: Path, r: Result) -> None:
    host = start_helper("sdk-host", home)
    info = await read_json(host)
    await asyncio.to_thread(host.wait, 60)
    r.measure("daemon_in_job_object_under_sdk_host", info["in_job_object"])
    r.check("daemon survives a clean MCP host exit", await survived(home, info["pid"]))
    await stop_daemon(home)

    host = start_helper("sdk-host-hold", home)
    info = await read_json(host)
    if WINDOWS:
        hard_kill(info["host_pid"])
    else:
        os.killpg(host.pid, signal.SIGKILL)
    await asyncio.to_thread(host.wait, 60)
    r.check("daemon survives a killed MCP host", await survived(home, info["pid"]))
    await stop_daemon(home)

    if not WINDOWS:
        r.not_run("Windows Job Object variants (not Windows)")
        return
    import win32api
    import win32job

    # Informational: the same real SDK host, with the WMI launch.
    try:
        host = start_helper("sdk-host", home, TCT_DETACH="wmi")
        info = await read_json(host)
        await asyncio.to_thread(host.wait, 60)
        r.measure("sdk_host_with_wmi_launch_survived", await survived(home, info["pid"]))
    except Exception:
        r.measure("sdk_host_with_wmi_launch_survived", traceback.format_exc(limit=3))
    finally:
        await stop_daemon(home)

    variants = (
        ("job_with_breakaway_ok", True, ""),
        ("job_without_breakaway", False, ""),
        ("job_without_breakaway_wmi_launch", False, "wmi"),
    )
    for name, breakaway, detach in variants:
        try:
            child = start_helper("job-child", home, TCT_DETACH=detach)
            real_pid = (await read_json(child))["pid"]  # not the venv launcher's pid
            job = win32job.CreateJobObject(None, "")
            kind = win32job.JobObjectExtendedLimitInformation
            limits = win32job.QueryInformationJobObject(job, kind)
            flags = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if breakaway:
                flags |= win32job.JOB_OBJECT_LIMIT_BREAKAWAY_OK
            limits["BasicLimitInformation"]["LimitFlags"] = flags
            win32job.SetInformationJobObject(job, kind, limits)
            process = win32api.OpenProcess(0x0101, False, real_pid)  # SET_QUOTA | TERMINATE
            win32job.AssignProcessToJobObject(job, process)
            win32api.CloseHandle(process)
            child.stdin.write("go\n")
            child.stdin.flush()
            info = await read_json(child)
            win32api.CloseHandle(job)
            alive = await survived(home, info["pid"])
            r.measure(
                name,
                {
                    "launched": info["launched"],
                    "daemon_in_job_object": info["in_job_object"],
                    "survived_job_close": alive,
                },
            )
            if name == "job_with_breakaway_ok":
                r.check("daemon escapes a job that allows breakaway", alive)
            child.kill()
        except Exception:
            r.measure(name, {"error": traceback.format_exc(limit=3)})
            r.check(f"{name} could be measured", False)
        finally:
            await stop_daemon(home)


async def s10_sigkill(home: Path, r: Result) -> None:
    endpoint = ep.resolve(home)
    client = DaemonClient(endpoint)
    restarted = None
    # The relay session stays open until the jobs are checked: on Windows, closing it can kill the
    # daemon the relay restarted (S9), which would resume the job a second time.
    async with relay_session(home) as session:
        old = (await tool(session, "daemon_status"))["pid"]
        resumable = await client.job_start(steps=40, step_ms=100)
        fragile = await client.job_start(steps=40, step_ms=100, resumable=False)
        while (await client.job_status(resumable))["done"] < 5:
            await asyncio.sleep(0.05)
        await client.aclose()
        hard_kill(old)
        r.check("daemon killed", await wait_until(lambda: not pid_alive(old), 5))
        if not WINDOWS:
            r.check("stale socket file left behind", Path(endpoint.address).exists())
        r.check("stale pid file left behind", daemon_pid(home) == old)
        try:
            elapsed, info = await timed(tool(session, "daemon_status"))
            restarted = info["pid"]
            r.check("relay reconnects on its next call", restarted != old)
            r.measure("restart_after_crash_ms", round(elapsed, 1))
        except RuntimeError as exc:
            r.measure("relay_error", str(exc))
            r.check("relay reconnects on its next call", False)
        client = DaemonClient(endpoint)
        async with asyncio.timeout(20):
            while (job := await client.job_status(resumable))["state"] == "running":
                await asyncio.sleep(0.1)
        r.measure("resumable_job", job)
        r.check(
            "resumable job finishes from its checkpoint",
            (job["state"], job["done"], job["resumed"]) == ("done", 40, 1),
        )
        job = await client.job_status(fragile)
        r.measure("non_resumable_job", job)
        r.check(
            "non-resumable job marked failed with a reason",
            job["state"] == "failed" and bool(job["reason"]),
        )
        await client.aclose()
    r.measure("daemons_started", log_text(home).count(" started pid="))
    if restarted:  # informational: S9 gives the verdict on this
        r.measure("restarted_daemon_survives_relay_close", await survived(home, restarted))


async def expect_error(awaitable, code: str) -> bool:
    try:
        await awaitable
    except RpcError as exc:
        return exc.code == code
    return False


async def s11_protocol(home: Path, r: Result) -> None:
    endpoint = ep.resolve(home)
    client = DaemonClient(endpoint)
    pid = (await client.connect())["pid"]
    r.check(
        "unknown base gives kb_not_found",
        await expect_error(client.call("kb.status", {"kb": "nope"}), "kb_not_found"),
    )
    r.check(
        "unknown method gives not_supported",
        await expect_error(client.call("nope"), "not_supported"),
    )

    async def raw(payload: bytes) -> bytes:
        reader, writer = await transport.connect(endpoint.address)
        try:
            writer.write(payload)
            await writer.drain()
            async with asyncio.timeout(10):
                return await reader.readline()
        except (ConnectionError, OSError):
            return b""
        finally:
            writer.close()

    def request(method: str, **params: Any) -> bytes:
        return protocol.encode({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    r.check("call before hello refused", b"not_supported" in await raw(request("kb.status")))
    r.check(
        "line over 16 MiB drops the connection",
        await raw(b"x" * (protocol.MAX_LINE + 10) + b"\n") == b"",
    )
    r.check("daemon alive afterwards", (await client.call("rpc.ping"))["pong"])
    r.check(
        "older client refused",
        b"not_supported" in await raw(request("rpc.hello", protocol=protocol.PROTOCOL - 1)),
    )
    r.check("older client does not drain the daemon", bool(await client.job_start(steps=1)))
    job_id = await client.job_start(steps=15, step_ms=100)
    r.check(
        "newer client refused",
        b"not_supported" in await raw(request("rpc.hello", protocol=protocol.PROTOCOL + 1)),
    )
    r.check(
        "draining daemon refuses new jobs",
        await expect_error(client.job_start(steps=1), "not_supported"),
    )
    r.check(
        "draining daemon exits after its jobs", await wait_until(lambda: not pid_alive(pid), 10)
    )
    db = sqlite3.connect(home / "kb" / "state.db")
    [state] = db.execute("SELECT state FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    db.close()
    r.check("running job finished first", state == "done")
    await client.aclose()

    core = Core(home / "inprocess.db")
    await core.open()
    local = InProcessClient(core)
    job_id = await local.job_start(steps=3, step_ms=10)
    async for event in local.subscribe():
        if event.get("state") == "done":
            break
    r.check("InProcessClient runs the same job", (await local.job_status(job_id))["done"] == 3)
    await local.aclose()


SCENARIOS = (
    ("S1", "Cold start", s1_cold_start),
    ("S2", "Five-client start race", s2_race),
    ("S3", "1000 direct pings", s3_ping_latency),
    ("S4", "MCP relay overhead", s4_relay_overhead),
    ("S5", "Concurrent writers (2x500 CLI + 200 MCP)", s5_concurrent_writers),
    ("S6", "Client killed mid-job", s6_kill_client),
    ("S7", "Idle stop", s7_idle_stop),
    ("S8", "Access control", s8_access_control),
    ("S9", "Daemon survives its MCP host", s9_detach),
    ("S10", "Daemon killed: restart and recovery", s10_sigkill),
    ("S11", "Protocol, errors, upgrade drain, in-process client", s11_protocol),
)


def environment() -> dict[str, Any]:
    def version(name: str) -> str | None:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return None

    info: dict[str, Any] = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "mcp": version("mcp"),
        "pywin32": version("pywin32"),
        "sqlite": sqlite3.sqlite_version,
        "cpus": os.cpu_count(),
        "load_at_start": os.getloadavg() if hasattr(os, "getloadavg") else None,
    }
    if WINDOWS:
        from daemon import in_job_object

        info["harness_in_job_object"] = in_job_object()
    return info


async def main(args: argparse.Namespace) -> int:
    root = Path(tempfile.mkdtemp(prefix="tct-poc6-")).resolve()
    wanted = set(args.only.split(",")) if args.only else None
    report: dict[str, Any] = {"environment": environment(), "scenarios": []}
    fallback = Path(f"/tmp/telcontar-{os.getuid()}") if not WINDOWS else None
    fallback_existed = bool(fallback and fallback.exists())
    try:
        for scenario, title, run in SCENARIOS:
            if wanted and scenario not in wanted:
                continue
            home = root / scenario.lower()
            home.mkdir()
            result = Result(scenario, title)
            os.environ["TCT_HOME"] = str(home)
            os.environ["TCT_IDLE_TIMEOUT"] = "60"  # a safety net against stray daemons
            started = time.monotonic()
            try:
                async with asyncio.timeout(240):
                    await run(home, result)
            except BaseException as exc:
                if isinstance(exc, KeyboardInterrupt):
                    raise
                result.data["status"] = "FAIL"
                result.data["error"] = traceback.format_exc()
            result.data["seconds"] = round(time.monotonic() - started, 1)
            if result.data["status"] == "FAIL":
                result.data["daemon_log_tail"] = log_text(home)[-3000:]
            for sub in (home, *[p for p in home.iterdir() if p.is_dir()]):
                await stop_daemon(sub)
            report["scenarios"].append(result.data)
            print(f"{scenario:4} {result.data['status']:7} {title}", flush=True)
            print(json.dumps(result.data, indent=2), flush=True)
    finally:
        if not WINDOWS:
            stray = leftovers(root)
            report["stray_processes_killed"] = len(stray)
            for pid in stray:
                hard_kill(pid)
            if fallback and not fallback_existed and fallback.exists():
                shutil.rmtree(fallback, ignore_errors=True)
        if hasattr(os, "getloadavg"):
            report["environment"]["load_at_end"] = os.getloadavg()
        out = Path(args.out) if args.out else HERE / ".cache" / f"results-{sys.platform}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        shutil.rmtree(root, ignore_errors=True)
    for item in report["scenarios"]:
        print(f"{item['id']:4} {item['status']:7} {item['title']}")
    print(f"results: {out}")
    return 1 if any(item["status"] == "FAIL" for item in report["scenarios"]) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma-separated scenario ids")
    parser.add_argument("--out", help="JSON results file")
    parser.add_argument("--helper", help=argparse.SUPPRESS)
    parser.add_argument("--home", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.helper:
        asyncio.run(helper(options.helper, Path(options.home)))
        sys.exit(0)
    sys.exit(asyncio.run(main(options)))
