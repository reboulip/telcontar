"""Entry point of the ``tct`` command."""

import sys
from typing import Any

__all__ = ["main"]  # ``app`` is also importable (see ``__getattr__``)


def __getattr__(name: str) -> Any:
    """``app`` is built on first use: ``tct mcp`` must not pay for Typer and every command module."""
    if name == "app":
        from telcontar.cli import commands
        from telcontar.cli.app import app

        commands.discover()
        return app
    raise AttributeError(name)


def main() -> None:
    # Paths and titles are not always ASCII: never let a legacy Windows code page break the output.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    if sys.argv[1:2] == [
        "mcp"
    ]:  # the MCP host starts this: answer its handshake as fast as possible
        from telcontar.mcp.run import main as run_mcp

        run_mcp(sys.argv[2:])
        return
    if sys.argv[1:] == ["_read-files"]:  # the daemon starts this, see core/extraction/process.py
        from telcontar.core.extraction.process import serve

        serve()
        return
    _app(sys.argv[1:2])()


def _app(command: list[str]) -> Any:
    """The app with the one module this command needs: importing them all takes twice as long."""
    from importlib import import_module

    from telcontar.cli import commands

    module = commands.module_of(command[0]) if command else None
    if module is None:  # no command, an option first, a typing error: Typer needs every name
        return __getattr__("app")
    import_module(f"{commands.__name__}.{module}")
    from telcontar.cli.app import app

    return app


def legacy_main() -> None:
    """The ``telcontar`` command, kept as an alias of ``tct`` until 3.0."""
    print(
        "telcontar: this command is now 'tct'; the 'telcontar' alias goes away in 3.0.",
        file=sys.stderr,
    )
    main()
