"""``tct mcp``: the MCP server on stdio, for an MCP host (Claude Desktop, Claude Code, opencode).

The host starts this process. It relays every call to the daemon and keeps no state. Nothing is
printed on stdout except the protocol: logs go to stderr. ``cli.main`` runs ``telcontar.mcp.run``
directly for the real call, so the server starts without loading this Typer app; this command
keeps ``tct --help`` honest and gives the same options.
"""

from __future__ import annotations

from typing import Annotated

import typer

from telcontar.cli.app import app


@app.command()
def mcp(
    lang: Annotated[
        str | None,
        typer.Option(
            help="Language of the server texts: en, fr or de (default: the base, the user setting, en)."
        ),
    ] = None,
    kb: Annotated[
        str | None,
        typer.Option(help="Base used when a call names none (default: the current folder's base)."),
    ] = None,
) -> None:
    """Run the MCP server on stdio."""
    from telcontar.mcp.run import LANGUAGES, run

    if lang is not None and lang not in LANGUAGES:
        raise typer.BadParameter(f"choose one of {', '.join(LANGUAGES)}", param_hint="--lang")
    run(lang, kb)
