"""``tct app``: open the local app, in a window where pywebview is installed (Windows), else in the
browser. The URL holds a boot code (60 s, used once): it is printed only to a person at a
terminal, never in ``--json`` output or a log, so a script or a model running shell commands
cannot pick it up.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import webbrowser
from typing import Annotated

import typer

from telcontar.cli import app as cli
from telcontar.cli.app import (
    JsonOpt,
    KbOpt,
    app,
    console,
    fail,
    make_client,
    migrated,
    open_kb,
)
from telcontar.cli.commands.plan import interactive
from telcontar.core.errors import ErrorCode, TctError


def window_possible() -> bool:
    """A pywebview window on Windows, where the user installed it. Tests replace this one function."""
    return sys.platform == "win32" and importlib.util.find_spec("webview") is not None


def open_window(url: str) -> None:
    """A pywebview window (blocks until it is closed). Tests replace this one function."""
    webview = importlib.import_module("webview")  # optional: only where the user installed it
    webview.create_window("telcontar", url, width=1280, height=860, text_select=True)
    webview.start()


def open_browser(url: str) -> bool:
    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        return False  # a console browser would take over this terminal
    return webbrowser.open(url)


async def _url(kb: str | None, screen: str = "dashboard", *, offer: bool = False) -> str:
    """The app's link, on a base if there is one. ``offer``: a 1.x folder is an error to answer."""
    async with make_client() as client:
        url = str((await client.call("app.link", {}))["url"])
        try:
            kb_id = (await open_kb(client, kb))["kb_id"]
        except TctError as exc:
            if kb is not None or (exc.code == ErrorCode.migration_required and offer):
                raise
            return url  # not in a base: the app starts on its list of bases
    return f"{url}#/{kb_id}/{screen}"


def show(url: str, *, browser: bool = False) -> str | None:
    """Open ``url`` in a window where possible, else in the browser. How it opened, or ``None``."""
    if not browser and window_possible():
        try:
            open_window(url)
            return "window"
        except Exception as exc:  # a missing WebView2 runtime, a broken install
            console(stderr=True).print(f"no window ({type(exc).__name__}): using the browser")
    return "browser" if open_browser(url) else None


@app.command("app")
def open_app(
    kb: KbOpt = None,
    browser: Annotated[
        bool, typer.Option("--browser", help="Use the browser even where a window is possible.")
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Open the local app (bases, plans, reviews, settings)."""
    if cli._in_process:
        fail(
            TctError(
                ErrorCode.not_supported,
                "the app needs the daemon",
                "Run `tct app` without --in-process.",
            ),
            as_json,
        )
    try:
        try:
            url = asyncio.run(_url(kb, offer=interactive() and not as_json))
        except TctError as exc:
            if as_json:
                raise
            if not migrated(exc) and (kb is not None or exc.code != ErrorCode.migration_required):
                raise
            url = asyncio.run(_url(kb))
    except TctError as exc:
        fail(exc, as_json)
    how = show(url, browser=browser)
    if interactive():
        console(stderr=True).print(
            f"{'Opened' if how else 'Open this link'} (it works once, for one minute): {url}",
            markup=False,
            soft_wrap=True,
        )
    if as_json:
        typer.echo(json.dumps({"opened": how is not None, "how": how}))
    elif how is None and not interactive():
        console(stderr=True).print("could not open the app: run `tct app` in a terminal")
        raise typer.Exit(1)
