"""``tct log``: the history of the base."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from rich.table import Table

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def log(
    kb: KbOpt = None,
    since: Annotated[
        str | None, typer.Option(help="A date, a date-time with zone, or an event id.")
    ] = None,
    until: Annotated[str | None, typer.Option(help="A date or a date-time with zone.")] = None,
    kind: Annotated[
        list[str] | None, typer.Option(help="Keep only this kind (repeatable).")
    ] = None,
    limit: Annotated[int, typer.Option(min=1, max=500)] = 50,
    cursor: Annotated[str | None, typer.Option(help="`next_cursor` of the previous page.")] = None,
    oldest_first: Annotated[bool, typer.Option("--oldest-first")] = False,
    as_json: JsonOpt = False,
) -> None:
    """List the events of the base history, newest first."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        params: dict[str, Any] = {
            "kb": opened["kb_id"],
            "limit": limit,
            "order": "asc" if oldest_first else "desc",
        }
        for key, value in (("since", since), ("until", until), ("kinds", kind), ("cursor", cursor)):
            if value is not None:
                params[key] = value
        return await client.call("kb.log", params)

    def render(result: dict[str, Any]) -> None:
        table = Table("when", "kind", "by", "what", "id")
        for event in result["events"]:
            table.add_row(event["at"], event["kind"], event["actor"], event["summary"], event["id"])
        console().print(table)
        if result["next_cursor"]:
            console().print(f"more: --cursor {result['next_cursor']}", markup=False)

    run(as_json, work, render)
