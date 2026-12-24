"""``tct show``: everything the base knows of one document."""

from __future__ import annotations

import json
from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, base_relative, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def show(
    document: Annotated[str, typer.Argument(help="A document id, or a path to the file.")],
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Show one document: state, level, versions, locations and fields with their provenance."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        ref = base_relative(document, opened["root"])
        return await client.call("doc.get", {"kb": opened["kb_id"], "doc": ref})

    def render(result: dict[str, Any]) -> None:
        out = console()
        out.print(f"{result['path']}  [{result['state']}, {result['level']}]", markup=False)
        out.print(
            f"id {result['doc_id']}  content {result['content_id']}  {result['size']} bytes",
            markup=False,
        )
        for name, value in result["fields"].items():
            shown = json.dumps(value["value"], ensure_ascii=False)
            out.print(
                f"  {name}: {shown}  ({value['source']}, {value['confidence']}, from {value['owner']})",
                markup=False,
            )
        for place in result["locations"]:
            out.print(
                f"  location: {place['path']}"
                + (f" until {place['until']}" if place["until"] else ""),
                markup=False,
            )
        for old in result["versions"]:
            out.print(f"  earlier content: {old['content_id']} until {old['until']}", markup=False)
        for other in result["same_content"]:
            out.print(f"  same content: {other}", markup=False)
        failed = result["markers"]["failed"]
        if failed:
            out.print(f"  failed: {failed['reason']}", markup=False)

    run(as_json, work, render)
