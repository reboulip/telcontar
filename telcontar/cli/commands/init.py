"""``tct init``: make a folder a base."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, app, console, run
from telcontar.core.client import KbClient


@app.command()
def init(
    directory: Annotated[Path, typer.Argument(help="The folder to turn into a base.")] = Path("."),
    name: Annotated[
        str | None, typer.Option(help="Name of the base (default: the folder name).")
    ] = None,
    profile: Annotated[str, typer.Option(help="Profile id.")] = "generic",
    portable: Annotated[bool, typer.Option(help="Keep the local index next to the base.")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Create a base in an existing folder, or report the base already there."""
    root = os.path.realpath(directory)

    async def work(client: KbClient) -> dict[str, Any]:
        params: dict[str, Any] = {"path": root, "profile": profile, "portable": portable}
        if name is not None:
            params["name"] = name
        return await client.call("kb.init", params)

    def render(result: dict[str, Any]) -> None:
        verb = "created" if result["created"] else "already a base"
        console().print(f"{verb}: {result['name']} ({result['root']}), profile {result['profile']}")

    run(as_json, work, render)
