"""Start the stdio server. ``tct mcp`` reaches this without loading the Typer app (startup budget)."""

import os
from pathlib import Path

LANGUAGES = ("en", "fr", "de")


def run(lang: str = "en", kb: str | None = None) -> None:
    """Run the MCP server on stdio until the host closes it."""
    from telcontar.core.client import KbClient, connect
    from telcontar.core.home import user_home
    from telcontar.mcp.server import build_server

    async def factory(client_name: str) -> KbClient:
        return connect(user_home=user_home(), client=f"mcp:{client_name}")

    if kb is not None and Path(kb).exists():
        kb = os.path.realpath(kb)  # the daemon refuses a relative path
    build_server(factory, lang, kb).run("stdio")


def main(argv: list[str]) -> None:
    """The arguments of ``tct mcp`` (the same as the Typer command's)."""
    import argparse

    parser = argparse.ArgumentParser(prog="tct mcp", description="Run the MCP server on stdio.")
    parser.add_argument(
        "--lang", choices=LANGUAGES, default="en", help="language of the instructions"
    )
    parser.add_argument(
        "--kb", help="base used when a call names none (default: the current folder's)"
    )
    args = parser.parse_args(argv)
    run(args.lang, args.kb)
