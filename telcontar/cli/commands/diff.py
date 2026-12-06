"""``tct diff``: what changed since a date, an event or a scan."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def diff(
    since: Annotated[
        str, typer.Argument(help="A date, a date-time with zone, an event id or a scan id.")
    ],
    kb: KbOpt = None,
    limit: Annotated[int, typer.Option(min=1, max=5000)] = 200,
    as_json: JsonOpt = False,
) -> None:
    """List the documents new, modified, moved or missing since a point in time."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("kb.diff", {"kb": opened["kb_id"], "since": since, "limit": limit})

    def render(result: dict[str, Any]) -> None:
        out = console()
        out.print(f"since {result['since']}", markup=False)
        for label in ("new", "modified", "missing"):
            for path in result[label]:
                out.print(f"  {label}: {path}", markup=False)
        for move in result["moved"]:
            out.print(f"  moved: {move['from']} -> {move['to']}", markup=False)
        if result["truncated"]:
            out.print("  (list cut: raise --limit)", markup=False)

    run(as_json, work, render)
