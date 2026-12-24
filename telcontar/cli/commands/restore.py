"""``tct restore``: put the files of a trash batch back."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def restore(
    batch: Annotated[str | None, typer.Argument(help="Trash batch to restore.")] = None,
    path: Annotated[
        str | None, typer.Option("--path", help="Restore only the entry with this path.")
    ] = None,
    list_batches: Annotated[bool, typer.Option("--list", help="List the batches.")] = False,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Restore trashed files to where they came from (a taken name gets a suffix)."""
    if batch is None and not list_batches:
        raise typer.BadParameter("name a batch, or use --list", param_hint="BATCH")

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        if list_batches:
            return await client.call("trash.list", {"kb": opened["kb_id"]})
        return await client.call(
            "trash.restore", {"kb": opened["kb_id"], "batch": batch, "path": path}
        )

    def render(result: dict[str, Any]) -> None:
        out = console()
        if "batches" in result:
            for item in result["batches"]:
                out.print(
                    f"{item['batch']}  {item['at'] or '-'}  {item['reason'] or '-'}  {item['entries']} file(s)"
                )
            return
        for item in result["restored"]:
            out.print(f"{item['original']} -> {item['to']}")
        out.print(f"{len(result['restored'])} restored, {result['skipped']} skipped")

    run(as_json, work, render)
