"""``tct install`` and ``tct uninstall``: connect telcontar to an AI runtime, or take it back."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict
from typing import Annotated

import typer

from telcontar.cli.app import JsonOpt, app, console, fail
from telcontar.cli.commands import plan
from telcontar.core.errors import TctError
from telcontar.core.home import TctHome
from telcontar.install import explorer
from telcontar.install.manage import Result, detect, install as install_runtime, installed
from telcontar.install.runtimes import RUNTIMES, InstallEnv
from telcontar.install.uninstall import (
    uninstall as uninstall_runtime,
    uninstall_all,
    uninstall_explorer,
    uninstall_setup,
)


def _show(result: Result, *, dry_run: bool, removing: bool = False) -> None:
    out = console()
    label = RUNTIMES[result.runtime].label if result.runtime in RUNTIMES else result.runtime
    if removing:
        if result.unchanged and not result.notes:
            out.print(f"{label}: nothing to remove", markup=False)
    elif result.unchanged and result.snippet is None:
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
    command = command or os.path.abspath(shutil.which("tct") or "tct")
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
        list[str] | None,
        typer.Argument(
            help="Runtime(s) to take telcontar out of; `setup`: what tct setup did; "
            "`explorer`: the Windows right-click menu."
        ),
    ] = None,
    everything: Annotated[
        bool,
        typer.Option(
            "--all",
            help="Stop the daemon and remove everything telcontar installed outside your "
            "documents: runtime entries and skills, setup changes, the right-click menu, keyring "
            "entries; then, if confirmed, the data folder.",
        ),
    ] = False,
    keep_data: Annotated[
        bool, typer.Option("--keep-data", help="With --all: keep the data folder, do not ask.")
    ] = False,
    remove_data: Annotated[
        bool,
        typer.Option(
            "--remove-data",
            help="With --all: remove the data folder (settings, base indexes, downloaded models) "
            "without asking. A base's .tct folder always stays.",
        ),
    ] = False,
    ui_level: Annotated[
        int, typer.Option(hidden=True, help="The MSI's UILevel: above 2, somebody is there.")
    ] = 0,
    as_json: JsonOpt = False,
) -> None:
    """Remove exactly what `tct install` wrote (a file you edited since is left as it is), or,
    with --all, everything telcontar installed. Run it before removing telcontar itself."""
    names = runtimes or []
    if everything == bool(names):
        raise typer.BadParameter("name the runtime(s), or use --all alone", param_hint="RUNTIME")
    if (keep_data or remove_data) and not everything:
        raise typer.BadParameter("--keep-data and --remove-data go with --all")
    if keep_data and remove_data:
        raise typer.BadParameter("choose --keep-data or --remove-data")
    unknown = [n for n in names if n not in RUNTIMES and n not in ("setup", explorer.TARGET)]
    if unknown:
        raise typer.BadParameter(f"unknown runtime {unknown[0]!r}", param_hint="RUNTIME")
    home = TctHome.from_env()
    env = InstallEnv.from_os()
    if everything:
        if not (keep_data or remove_data) and plan.interactive() and not as_json:
            remove_data = typer.confirm(
                f"Also remove the data folder {home.root} (settings, base indexes, downloaded "
                "models)? Your documents and their .tct folders stay.",
                default=False,
            )
        results = uninstall_all(
            home, env, remove_data=remove_data, ask=ui_level > 2 or plan.interactive()
        )
    else:
        special = {"setup": uninstall_setup, explorer.TARGET: uninstall_explorer}
        try:
            results = [
                special[name](home) if name in special else uninstall_runtime(name, home, env)
                for name in names
            ]
        except TctError as exc:
            fail(exc, as_json)
    if as_json:
        typer.echo(json.dumps({"results": [asdict(r) for r in results]}, indent=2))
        return
    for result in results:
        _show(result, dry_run=False, removing=True)
