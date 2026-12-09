"""``tct sample``: the next round of documents a discovery should read.

The CLI is for a person who wants to see what discovery picks, or to read along while a model works.
The model's own calls are ``discovery_sample`` and ``discovery_save`` on the MCP server.
"""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def sample(
    kb: KbOpt = None,
    session: Annotated[
        str | None, typer.Option("--session", help="Resume this session (default: the open one).")
    ] = None,
    as_json: JsonOpt = False,
) -> None:
    """Show the next round of documents for the discovery session (opens one if none is open)."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("discovery.sample", {"kb": opened["kb_id"], "session_id": session})

    def render(result: dict[str, Any]) -> None:
        out = console()
        again = " (resumed: not read yet)" if result["resumed"] else ""
        out.print(
            f"Session {result['session_id']}, round {result['round']}{again}: "
            f"{len(result['picks'])} documents of {result['population']}",
            markup=False,
            style="bold",
        )
        for pick in result["picks"]:
            out.print(f"  {pick['path']}  [{pick['reason']}: {pick['detail']}]", markup=False)
        covered = [z for z in result["zones"] if z["read"]]
        out.print(f"Zones read: {len(covered)}/{len(result['zones'])}", markup=False)
        stop = result["stop"]
        if stop["uncovered"]:
            out.print("Not read yet: " + ", ".join(stop["uncovered"][:10]), markup=False)
        out.print(
            f"Stop: covered={stop['zones_covered']} stable={stop['stable']} "
            f"agreed={stop['agreed']} -> {'done' if stop['done'] else 'keep going'}",
            markup=False,
        )

    run(as_json, work, render)
