"""``tct update``: look for a newer release and install it (an MSI install), or say how."""

from __future__ import annotations

import json
from typing import Annotated

import typer

from telcontar import __version__
from telcontar.cli.app import JsonOpt, app, console, fail
from telcontar.cli.commands import plan
from telcontar.core.errors import TctError
from telcontar.core.home import TctHome
from telcontar.install import update as updates


@app.command("update")
def update(
    check: Annotated[bool, typer.Option("--check", help="Only say if there is one.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Install it without a question.")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Look for a newer version of telcontar on GitHub, and install it."""
    out = console()
    started = False
    try:
        release, how = updates.newest(), updates.how_installed()
        if release is not None and not as_json:
            out.print(f"version {release.version} is out (this is {__version__}): {release.url}")
        if release is not None and not check and how == "msi" and release.msi_url:
            question = "Install it now? telcontar stops, then the app opens again."
            if yes or (
                not as_json and plan.interactive() and typer.confirm(question, default=False)
            ):
                home = TctHome.from_env()
                updates.start(home, updates.download(home, release, lambda _done, _total: None))
                started = True
    except TctError as exc:
        fail(exc, as_json)
    if as_json:
        latest = release.version if release else None
        typer.echo(
            json.dumps({"current": __version__, "latest": latest, "how": how, "started": started})
        )
    elif release is None:
        out.print(f"tct {__version__} is up to date")
    elif started:
        out.print("the installer is running: this version stops in a few seconds")
    elif how == "uv":
        out.print(f"run: tct daemon --stop, then {updates.UV_COMMAND}")
