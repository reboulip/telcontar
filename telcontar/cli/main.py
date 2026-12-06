"""Entry point of the ``tct`` command."""

import sys

from telcontar.cli import commands
from telcontar.cli.app import app

commands.discover()

__all__ = ["app", "main"]


def main() -> None:
    # Paths and titles are not always ASCII: never let a legacy Windows code page break the output.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    app()


def legacy_main() -> None:
    """The ``telcontar`` command, kept as an alias of ``tct`` until 3.0."""
    print(
        "telcontar: this command is now 'tct'; the 'telcontar' alias goes away in 3.0.",
        file=sys.stderr,
    )
    main()
