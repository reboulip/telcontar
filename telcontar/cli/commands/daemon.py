"""``tct daemon``: run, start in the background, inspect or stop the local daemon.

Facades start the daemon on demand, so a person rarely runs this. ``--home`` and ``--user-home`` are
the arguments a launch passes to the daemon it starts (a launch through WMI inherits no
environment).
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, app, console, fail
from telcontar.core.errors import TctError
from telcontar.core.home import TctHome


async def _ask(home: TctHome, method: str, *, start: bool = False) -> dict[str, Any]:
    from telcontar.daemon.client import DaemonClient

    async with DaemonClient(home, autostart=start, client="cli") as client:
        try:
            await client.connect()
        except TctError as exc:
            if not start and "no daemon is running" in exc.message:
                return {"running": False}
            raise
        result = await client.call(method)
        return {"running": True, **result}


def _stop_all(home: TctHome) -> int:
    """What the MSI runs before it replaces or removes the program: stop the daemon, wait for its
    end, then end every other process of this packaged program (a ``tct mcp`` an AI app started,
    an app window). One left would hold its files, and Windows would ask for a restart."""
    from telcontar.install.manage import Result
    from telcontar.install.uninstall import stop_daemon

    stop_daemon(home, Result("daemon"))
    if sys.platform == "win32" and getattr(sys, "frozen", False):  # else it would be any Python
        from telcontar.daemon import _win32

        for _ in range(5):  # one that sees the daemon gone may start another
            if not _win32.end_others(sys.executable):
                break
            time.sleep(0.5)
    return 0


@app.command()
def daemon(
    status: Annotated[bool, typer.Option("--status", help="Show whether the daemon runs.")] = False,
    stop: Annotated[
        bool, typer.Option("--stop", help="Stop the daemon (jobs resume later).")
    ] = False,
    stop_all: Annotated[
        bool, typer.Option("--stop-all", hidden=True, help="For the MSI: see _stop_all.")
    ] = False,
    detach: Annotated[bool, typer.Option("--detach", help="Start it in the background.")] = False,
    idle_timeout: Annotated[
        float | None, typer.Option(help="Seconds idle before it stops (default: config.toml).")
    ] = None,
    home: Annotated[Path | None, typer.Option(hidden=True)] = None,
    user_home: Annotated[Path | None, typer.Option(hidden=True)] = None,
    as_json: JsonOpt = False,
) -> None:
    """Run the local daemon in the foreground, or start, inspect or stop it."""
    tct_home = TctHome(home.resolve()) if home is not None else TctHome.from_env()
    if stop_all:
        raise typer.Exit(_stop_all(tct_home))
    if not (status or stop or detach):
        from telcontar.daemon.server import run

        raise typer.Exit(run(tct_home, user_home=user_home, idle_timeout=idle_timeout))
    try:
        result = asyncio.run(
            _ask(
                tct_home,
                "daemon.stop" if stop else "daemon.status",
                start=detach,
            )
        )
    except TctError as exc:
        fail(exc, as_json)
    if as_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    elif not result["running"]:
        console().print("no daemon is running")
    elif stop:
        console().print(f"daemon stopping ({result['interrupted']} job(s) interrupted)")
    else:
        console().print(
            f"daemon running: pid {result['pid']}, {result['clients']} client(s), "
            f"{result['active_jobs']} job(s), {result['open_kbs']} base(s) open"
        )
        console().print(f"log: {tct_home.log_file}", markup=False)
