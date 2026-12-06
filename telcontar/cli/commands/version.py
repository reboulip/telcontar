"""``tct version``."""

import json

import typer

from telcontar import __version__
from telcontar.cli.app import JsonOpt, app


@app.command()
def version(as_json: JsonOpt = False) -> None:
    """Show the version."""
    if as_json:
        typer.echo(json.dumps({"name": "telcontar", "version": __version__}))
    else:
        typer.echo(f"tct {__version__}")
