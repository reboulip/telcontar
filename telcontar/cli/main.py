"""Entry point of the ``tct`` command."""

import json
from typing import Annotated

import typer

from telcontar import __version__

app = typer.Typer(no_args_is_help=True, help="Telcontar knowledge-management engine.")


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"tct {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    show_version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help="Show the version and exit."
        ),
    ] = False,
) -> None:
    """Telcontar knowledge-management engine."""


@app.command()
def version(
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
) -> None:
    """Show the version."""
    if as_json:
        typer.echo(json.dumps({"name": "telcontar", "version": __version__}))
    else:
        typer.echo(f"tct {__version__}")


def main() -> None:
    app()
