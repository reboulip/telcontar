"""The one Typer ``app`` of ``tct`` and what every command shares.

A command module in ``telcontar/cli/commands/`` registers itself on ``app`` and calls ``run``;
adding a command means adding a file there. Every command goes through a ``KbClient`` (ADR-27).

Output: with ``--json`` the exact core result is printed on stdout (UTF-8, indented); an error
is then ``{"error": {code, message, hint, data?}}`` on stdout too, with the exit code set.
Without ``--json`` the result is rendered for a person and an error goes to stderr.

Exit codes: 0 success; 2 invalid argument (also Click usage errors); 3 something needs an
approval or a migration first; 4 budget exceeded; 1 any other error.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from rich.console import Console

from telcontar import __version__
from telcontar.core.client import KbClient, connect
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import user_home
from telcontar.core.ids import is_ulid

app = typer.Typer(no_args_is_help=True, help="Telcontar knowledge-management engine.")

JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]
KbOpt = Annotated[
    str | None,
    typer.Option("--kb", help="Base folder or base id (default: the current folder's base)."),
]

EXIT_CODES: dict[str, int] = {
    ErrorCode.invalid_argument: 2,
    ErrorCode.approval_required: 3,
    ErrorCode.plan_not_approved: 3,
    ErrorCode.migration_required: 3,
    ErrorCode.policy_locked: 3,
    ErrorCode.budget_exceeded: 4,
}


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"tct {__version__}")
        raise typer.Exit()


_in_process = False


@app.callback()
def _root(
    show_version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help="Show the version and exit."
        ),
    ] = False,
    in_process: Annotated[
        bool,
        typer.Option(
            "--in-process",
            envvar="TCT_IN_PROCESS",
            hidden=True,
            help="Run the core inside this process, without the daemon (tests, debugging).",
        ),
    ] = False,
) -> None:
    """Telcontar knowledge-management engine."""
    global _in_process
    _in_process = in_process


def make_client() -> KbClient:
    """The client of this process. Tests replace this one function to inject a fake clock."""
    return connect(user_home=user_home(), in_process=_in_process)


def console(*, stderr: bool = False) -> Console:
    """A new console per call (the test runner swaps stdout between calls)."""
    return Console(stderr=stderr, highlight=False)


def run(
    as_json: bool,
    work: Callable[[KbClient], Awaitable[dict[str, Any]]],
    render: Callable[[dict[str, Any]], None],
) -> None:
    """Run ``work`` against a client, then print its result (JSON or ``render``)."""

    async def go() -> dict[str, Any]:
        async with make_client() as client:
            return await work(client)

    try:
        result = asyncio.run(go())
    except TctError as exc:
        if as_json or not migrated(exc):
            fail(exc, as_json)
        try:
            result = asyncio.run(go())
        except TctError as again:
            fail(again, as_json)
    if as_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        render(result)


def migrated(error: TctError) -> bool:
    """A folder of telcontar 1.x: offer to migrate it now, to a person at a terminal. True once it is
    done, so that the caller tries again."""
    from telcontar.cli.commands import migrate, plan

    if error.code != ErrorCode.migration_required or not error.data or not plan.interactive():
        return False
    folder = str(error.data["path"])
    console(stderr=True).print(
        f"{folder} was organised by telcontar 1.x. telcontar 2 keeps what 1.x knew; it moves and "
        "deletes no document.",
        markup=False,
    )
    if not typer.confirm("Migrate it now?", default=True, err=True):
        return False
    migrate.migrate(Path(folder), dry_run=False, profile=None, yes=False, as_json=False)
    return True


def fail(error: TctError, as_json: bool) -> NoReturn:
    """Print an error the way the mode asks, and exit with its code."""
    if as_json:
        typer.echo(json.dumps({"error": error.to_dict()}, ensure_ascii=False, indent=2))
    else:
        console(stderr=True).print(f"[red]error[/red] {error.code}: {error.message}", markup=True)
        if error.hint:
            console(stderr=True).print(f"hint: {error.hint}", markup=False)
    raise typer.Exit(EXIT_CODES.get(str(error.code), 1))


async def open_kb(client: KbClient, kb: str | None) -> dict[str, Any]:
    """Open the base named by ``--kb`` (a folder or an id) or the one holding the current folder."""
    if kb is None:
        target = str(Path.cwd())
    elif Path(kb).exists():
        target = os.path.realpath(kb)
    else:
        target = kb  # a base id
    return await client.open_kb(target)


def base_relative(arg: str, root: str) -> str:
    """A document argument as the core wants it: an id stays; a path becomes base-relative POSIX.

    A path that is not under the base is passed on unchanged (the core then rejects it).
    """
    if is_ulid(arg.upper()):
        return arg
    try:
        return Path(os.path.realpath(arg)).relative_to(os.path.realpath(root)).as_posix()
    except ValueError:
        return arg


async def start_scan(client: KbClient, kb_id: str) -> str:
    """Start a scan of the base and return its job id. A scan that already runs (another terminal,
    or one the daemon resumed after a crash) is joined, not refused: no lock error reaches the user."""
    try:
        started = await client.call("kb.scan", {"kb": kb_id})
    except TctError as exc:
        running = (exc.data or {}).get("job_id")
        if exc.code == ErrorCode.job_running and isinstance(running, str):
            return running
        raise
    return str(started["job_id"])
