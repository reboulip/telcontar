"""``tct export``: the decisions log, glossary, actors, chronology, index and manifest."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def export(
    names: Annotated[
        list[str] | None,
        typer.Argument(
            help="decisions, glossary, actors, chronology (the default), index, manifest."
        ),
    ] = None,
    to: Annotated[
        str | None,
        typer.Option(
            "--to",
            help="A folder of the base, written by a plan you approve. Files there are scanned "
            "like any document.",
        ),
    ] = None,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Export registers into .tct/notes/registers/, or into a folder of the base by a plan."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call(
            "kb.export", {"kb": opened["kb_id"], "registers": names or None, "folder": to}
        )

    def render(result: dict[str, Any]) -> None:
        out = console()
        for item in result["files"]:
            out.print(f"{item['outcome']:10} {item['path']}", markup=False)
        if any(item["outcome"] == "edited" for item in result["files"]):
            out.print("edited files were changed by hand and are left as they are", markup=False)
        if plan_id := result.get("plan_id"):
            out.print(
                f"plan {plan_id} drafted: tct plan approve {plan_id}, "
                f"then tct plan apply {plan_id}",
                markup=False,
            )

    run(as_json, work, render)
