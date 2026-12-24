"""``tct purge``: delete trash batches for good. The only command that deletes."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def purge(
    batches: Annotated[list[str] | None, typer.Argument(help="Trash batches to delete.")] = None,
    older_than_days: Annotated[
        int | None, typer.Option("--older-than-days", min=0, help="Every batch older than N days.")
    ] = None,
    list_batches: Annotated[bool, typer.Option("--list", help="List the batches only.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask for confirmation.")] = False,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Delete trash batches for good (this cannot be undone)."""
    if not (batches or older_than_days is not None or list_batches):
        raise typer.BadParameter("name batches, or use --older-than-days or --list")

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        kb_id = opened["kb_id"]
        listing = await client.call("trash.list", {"kb": kb_id, "older_than_days": older_than_days})
        if list_batches:
            return listing
        chosen = list(batches or []) + [b["batch"] for b in listing["batches"] if not batches]
        if not chosen:
            return {"purged": [], "files": 0}
        if not yes and not typer.confirm(
            f"Delete {len(chosen)} trash batch(es) for good?", err=True
        ):
            raise typer.Exit(1)
        return await client.call("trash.purge", {"kb": kb_id, "batches": chosen})

    def render(result: dict[str, Any]) -> None:
        out = console()
        if "batches" in result:
            for item in result["batches"]:
                out.print(
                    f"{item['batch']}  {item['at'] or '-'}  {item['reason'] or '-'}  {item['entries']} file(s)"
                )
            return
        out.print(f"purged {len(result['purged'])} batch(es), {result['files']} file(s)")

    run(as_json, work, render)
