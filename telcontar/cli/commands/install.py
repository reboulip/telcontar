"""``tct install`` and ``tct uninstall``: connect telcontar to an AI runtime, or take it back."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from typing import Annotated

import typer

from telcontar.cli.app import JsonOpt, app, console, fail
from telcontar.core.errors import TctError
from telcontar.core.home import TctHome
from telcontar.install import explorer
from telcontar.install.manage import Result, detect, install as install_runtime, installed
from telcontar.install.runtimes import RUNTIMES, InstallEnv
from telcontar.install.uninstall import (
    uninstall as uninstall_runtime,
    uninstall_explorer,
    uninstall_setup,
)


def _show(result: Result, *, dry_run: bool) -> None:
    out = console()
    label = RUNTIMES[result.runtime].label if result.runtime in RUNTIMES else result.runtime
    if result.unchanged and result.snippet is None:
        out.print(f"{label}: already set up, nothing to change", markup=False)
    for change in result.changes:
        out.print(f"{label}: {'would ' if dry_run else ''}{change}", markup=False)
    for note in result.notes:
        out.print(f"{label}: {note}", markup=False)
    if result.snippet:
        out.print(result.snippet, markup=False)
    if result.deny:
        out.print(
            f"{label}: telcontar never deletes, but a shell can. To block it, add deny rules "
            f"({RUNTIMES[result.runtime].deny_where}): {', '.join(result.deny)}",
            markup=False,
        )


@app.command(name="install")
def install_command(
    runtimes: Annotated[
        list[str] | None,
        typer.Argument(
            help=f"Runtime(s): {', '.join(RUNTIMES)}; `explorer`: the Windows right-click menu. "
            "Default with --list: all runtimes."
        ),
    ] = None,
    list_only: Annotated[
        bool, typer.Option("--list", help="Show the runtimes found and the ones set up.")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show the changes, write none.")
    ] = False,
    command: Annotated[
        str | None,
        typer.Option(
            "--command",
            help="The program the runtime starts. Default: the full path of this `tct`, "
            "because a runtime started outside your terminal may not find `tct` on its PATH.",
        ),
    ] = None,
    as_json: JsonOpt = False,
) -> None:
    """Add the telcontar MCP server and skills to an AI runtime (user scope, with a backup)."""
    env, home = InstallEnv.from_os(), TctHome.from_env()
    if list_only:
        found, done = detect(env), installed(home)
        rows = [
            {"runtime": rid, "label": r.label, "found": found[rid], "installed": rid in done}
            for rid, r in RUNTIMES.items()
        ]
        if as_json:
            typer.echo(json.dumps({"runtimes": rows}, indent=2))
            return
        for row in rows:
            state = "installed" if row["installed"] else ("found" if row["found"] else "-")
            console().print(f"{row['runtime']:<15} {row['label']:<15} {state}", markup=False)
        return
    names = runtimes or []
    unknown = [n for n in names if n not in RUNTIMES and n != explorer.TARGET]
    if not names or unknown:
        raise typer.BadParameter(
            f"choose from: {', '.join(RUNTIMES)}, {explorer.TARGET}"
            + (f" (not {unknown[0]!r})" if unknown else ""),
            param_hint="RUNTIME",
        )
    command = command or shutil.which("tct") or "tct"
    try:
        results = [
            explorer.install(home, command=command, dry_run=dry_run)
            if name == explorer.TARGET
            else install_runtime(name, home, env, command=command, dry_run=dry_run)
            # the menu first: off Windows it is refused before any runtime is touched
            for name in sorted(names, key=lambda n: n != explorer.TARGET)
        ]
    except TctError as exc:
        fail(exc, as_json)
    if as_json:
        typer.echo(json.dumps({"results": [asdict(r) for r in results]}, indent=2))
        return
    for result in results:
        _show(result, dry_run=dry_run)


@app.command()
def uninstall(
    runtimes: Annotated[
        list[str],
        typer.Argument(
            help="Runtime(s) to take telcontar out of; `setup`: what tct setup did; "
            "`explorer`: the Windows right-click menu."
        ),
    ],
    as_json: JsonOpt = False,
) -> None:
    """Remove exactly what `tct install` wrote (a file you edited since is left as it is)."""
    unknown = [n for n in runtimes if n not in RUNTIMES and n not in ("setup", explorer.TARGET)]
    if unknown:
        raise typer.BadParameter(f"unknown runtime {unknown[0]!r}", param_hint="RUNTIME")
    home = TctHome.from_env()
    env = InstallEnv.from_os()
    special = {"setup": uninstall_setup, explorer.TARGET: uninstall_explorer}
    try:
        results = [
            special[name](home) if name in special else uninstall_runtime(name, home, env)
            for name in runtimes
        ]
    except TctError as exc:
        fail(exc, as_json)
    if as_json:
        typer.echo(json.dumps({"results": [asdict(r) for r in results]}, indent=2))
        return
    for result in results:
        _show(result, dry_run=False)
