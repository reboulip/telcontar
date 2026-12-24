"""``tct explorer ACTION FOLDER`` (hidden): what the Windows right-click menu runs.

``tct install explorer`` writes the verbs. No action calls a model, so a click costs no model money:
``discover`` opens the dialogue screen on the discovery journey (the user sends), ``ventilate``
runs the local stages only (on a base with no taxonomy yet it opens the taxonomy journey instead).
The console Explorer opened waits for Enter after a result to read and
after any error: it would otherwise close before the user has seen it.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from typing import Annotated

import typer

from telcontar.cli import app as cli
from telcontar.cli.app import EXIT_CODES, app, base_relative, console, fail, open_kb
from telcontar.cli.commands import app as app_cli
from telcontar.cli.commands.plan import interactive
from telcontar.cli.commands.scan import scan
from telcontar.cli.commands.ventilate import ventilate
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.install.explorer import folder_arg
from telcontar.install.manage import installed

AGENTS = (  # "Open in my agent": the first one connected to telcontar and found on PATH
    ("claude-code", ["claude"]),
    ("opencode", ["opencode"]),
    ("vscode", ["code", "."]),  # `.` and a cwd: no folder name reaches code.cmd's batch parsing
    ("hermes", ["hermes"]),
    ("vibe", ["vibe"]),
)


def launch(argv: list[str], cwd: str) -> None:
    """Start an agent in ``cwd``, in this console. Tests replace this one function."""
    subprocess.run(argv, cwd=cwd, check=False)


def _pause() -> None:
    if interactive():
        input("Press Enter to close")


async def _base(folder: str, *, create: bool) -> str:
    """The root of the base that holds ``folder``; with ``create``, the folder becomes a base when
    none holds it."""
    async with cli.make_client() as client:
        try:
            return str((await open_kb(client, folder))["root"])
        except TctError as exc:
            if exc.code != ErrorCode.kb_not_found:
                raise
            if not create:
                hint = 'Use "Discover this folder" first: it makes the folder a base.'
                raise TctError(exc.code, exc.message, hint) from exc
        made = await client.call("kb.init", {"path": folder})
        console().print(f"created the base {made['name']} ({made['root']})", markup=False)
        return str(made["root"])


def _app(folder: str, screen: str) -> None:
    try:
        url = asyncio.run(app_cli._url(folder, screen))
    except TctError:
        url = asyncio.run(app_cli._url(None))  # not in a base: the app's list of bases
    if app_cli.show(url) is None:
        if interactive():
            console(stderr=True).print(
                f"Open this link (it works once, for one minute): {url}",
                markup=False,
                soft_wrap=True,
            )
        raise typer.Exit(1)


def _open(folder: str) -> None:
    _app(folder, "dashboard")


def _discover(folder: str) -> None:
    root = asyncio.run(_base(folder, create=True))
    scan(kb=root)
    _app(root, "dialogue/discover")


async def _has_taxonomy(root: str) -> bool:
    async with cli.make_client() as client:
        kb_id = (await open_kb(client, root))["kb_id"]
        return bool((await client.call("kb.taxonomy", {"kb": kb_id, "limit": 1}))["version"])


def _ventilate(folder: str) -> None:
    root = asyncio.run(_base(folder, create=False))
    scan(kb=root)
    if not asyncio.run(_has_taxonomy(root)):  # nothing to file into: the agent builds one first
        console().print(
            "This base has no taxonomy yet, so there is nothing to file into. The app opens on "
            "the taxonomy journey: ask your agent to build one.",
            markup=False,
        )
        _app(root, "dialogue/taxonomy")
        return
    inside = base_relative(folder, root)
    try:
        ventilate(path=None if inside == "." else inside, kb=root)
    except typer.Exit as stop:
        if stop.exit_code == EXIT_CODES[ErrorCode.approval_required]:  # a plan waits for the person
            _app(root, "plans")
        raise


def _agent(folder: str) -> None:
    # Explorer starts the verb in the clicked folder; on Windows `which` would look there first.
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    connected = installed(TctHome.from_env())
    for runtime, (program, *args) in AGENTS:
        found = shutil.which(program) if runtime in connected else None
        if found:
            launch([found, *args], folder)
            return
    raise TctError(
        ErrorCode.not_supported,
        "no agent connected to telcontar was found",
        "Connect one first, for example with `tct install claude-code`.",
    )


RUN = {"open": _open, "discover": _discover, "ventilate": _ventilate, "agent": _agent}


@app.command("explorer", hidden=True)
def explorer_action(
    action: Annotated[str, typer.Argument(help=f"One of: {', '.join(RUN)}.")],
    folder: Annotated[str, typer.Argument(help='The folder, as Explorer passes "%V".')],
) -> None:
    """Run one action of the Windows right-click menu on a folder (`tct install explorer`)."""
    if action not in RUN:
        raise typer.BadParameter(f"choose from: {', '.join(RUN)}", param_hint="ACTION")
    try:
        try:
            RUN[action](folder_arg(folder))
        except TctError as exc:
            fail(exc, as_json=False)  # prints it, then exits with its code
    except typer.Exit:
        _pause()
        raise
    except Exception as exc:  # the console closes with the process: show the error first
        console(stderr=True).print(f"error: {type(exc).__name__}: {exc}", markup=False)
        _pause()
        raise typer.Exit(1) from exc
    if action in ("discover", "ventilate"):
        _pause()
