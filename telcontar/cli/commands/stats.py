"""``tct stats``: an inventory of the base, with no model."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from rich.table import Table

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def stats(
    kb: KbOpt = None,
    depth: Annotated[int, typer.Option(min=1, max=8, help="Folder levels to group by.")] = 1,
    as_json: JsonOpt = False,
) -> None:
    """Count the documents by state, format, folder, year and metadata coverage."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("kb.stats", {"kb": opened["kb_id"], "depth": depth})

    def render(result: dict[str, Any]) -> None:
        out = console()
        out.print(
            f"{result['documents']} documents, {result['contents']} distinct contents, "
            f"{result['size_bytes']} bytes, {result['duplicates']} duplicates",
            markup=False,
        )
        for title, rows in (
            ("state", result["by_state"]),
            ("format", result["formats"]),
            ("year", result["years"]),
            ("field", result["coverage"]),
        ):
            table = Table(title, "documents")
            for key, count in rows.items():
                table.add_row(str(key), str(count))
            out.print(table)
        folders = Table("folder", "documents")
        for folder in result["folders"]:
            folders.add_row(folder["path"], str(folder["documents"]))
        out.print(folders)

    run(as_json, work, render)
