"""Start the stdio server. ``tct mcp`` reaches this without loading the Typer app (startup budget)."""

import os
from pathlib import Path

LANGUAGES = ("en", "fr", "de")


def resolve_language(lang: str | None, kb: str | None) -> str:
    """The language of the server: ``--lang``, else ``lang`` in the base's ``kb.toml``, else
    ``language`` in the user's ``config.toml``, else English. The protocol does not negotiate a
    language, so it is chosen once, at start. Only ``tomllib`` is used (the startup budget)."""
    import tomllib

    from telcontar.core.home import TctHome

    def read(path: Path, key: str) -> str | None:
        try:
            value = tomllib.loads(path.read_text(encoding="utf-8")).get(key)
        except (OSError, ValueError):
            return None
        return value if value in LANGUAGES else None

    if lang is not None:
        return lang
    try:  # a deleted working folder or an unreadable parent must not stop the server at start
        start = Path(kb) if kb is not None and Path(kb).exists() else Path.cwd()
        for folder in (start, *start.parents):
            if (toml := folder / ".tct" / "kb.toml").is_file():
                if found := read(toml, "lang"):
                    return found
                break
    except OSError:
        pass
    return read(TctHome.from_env().config_file, "language") or "en"


def run(lang: str | None = None, kb: str | None = None) -> None:
    """Run the MCP server on stdio until the host closes it."""
    from telcontar.core.client import KbClient, connect
    from telcontar.core.home import user_home
    from telcontar.mcp.server import build_server

    async def factory(client_name: str) -> KbClient:
        return connect(user_home=user_home(), client=f"mcp:{client_name}")

    if kb is not None and Path(kb).exists():
        kb = os.path.realpath(kb)  # the daemon refuses a relative path
    build_server(factory, resolve_language(lang, kb), kb).run("stdio")


def main(argv: list[str]) -> None:
    """The arguments of ``tct mcp`` (the same as the Typer command's)."""
    import argparse

    parser = argparse.ArgumentParser(prog="tct mcp", description="Run the MCP server on stdio.")
    parser.add_argument(
        "--lang",
        choices=LANGUAGES,
        help="language of the instructions (default: the base, then the user setting, then en)",
    )
    parser.add_argument(
        "--kb", help="base used when a call names none (default: the current folder's)"
    )
    args = parser.parse_args(argv)
    run(args.lang, args.kb)
