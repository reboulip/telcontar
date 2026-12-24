"""``tct allow-folders``: let telcontar write in the folders that Windows protects against ransomware."""

from __future__ import annotations

import asyncio
import os
from typing import Annotated, Any

import typer

from telcontar.cli import app as cli
from telcontar.cli.app import app, console, fail
from telcontar.cli.commands import app as app_cli
from telcontar.core.errors import TctError
from telcontar.core.home import TctHome
from telcontar.install import folders
from telcontar.install.manage import Result
from telcontar.install.uninstall import stop_daemon


async def _add(params: dict[str, Any]) -> str:
    async with cli.make_client() as client:
        root = str((await client.call("kb.init", params))["root"])
        kb_id = (await client.open_kb(root))["kb_id"]
        await client.call("kb.scan", {"kb": kb_id})  # the app's dashboard shows its end
        return root


@app.command("allow-folders")
def allow_folders(
    path: Annotated[str | None, typer.Argument(hidden=True)] = None,
    name: Annotated[str | None, typer.Option(hidden=True)] = None,
    profile: Annotated[str | None, typer.Option(hidden=True)] = None,
    reopen: Annotated[
        bool, typer.Option("--reopen", hidden=True, help="For the app: allowed already, go on.")
    ] = False,
) -> None:
    """Let telcontar write in Documents, Desktop and Pictures when Windows protects them against
    ransomware. Windows asks for an administrator."""
    home = TctHome.from_env()
    if not reopen:
        try:
            folders.allow(home)
        except TctError as exc:
            fail(exc, as_json=False)
    stop_daemon(home, Result("daemon"))  # Defender reads the permission when a program starts
    if not reopen:
        console().print("allowed: telcontar can now write in the protected folders")
        return
    root = None
    if path is not None:
        given = {"path": os.path.abspath(path), "name": name, "profile": profile}
        try:
            root = asyncio.run(_add({key: value for key, value in given.items() if value}))
        except TctError:
            root = None  # the app opens on its bases, where the user sees it is not there
    app_cli.show(asyncio.run(app_cli._url(root)))
