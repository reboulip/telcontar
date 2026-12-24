"""``tct rebuild``: recreate the local index and the knowledge graph from the records."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def rebuild(
    index: Annotated[
        bool, typer.Option("--index", help="Rebuild the local index (state.db).")
    ] = False,
    graph: Annotated[bool, typer.Option("--graph", help="Rebuild the knowledge graph.")] = False,
    everything: Annotated[bool, typer.Option("--all", help="Rebuild both.")] = False,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Rebuild the local index, the knowledge graph, or both, from the records of the base."""
    if not (index or graph or everything):  # a rebuild costs time: ask for it by name
        raise typer.BadParameter(
            "say what to rebuild: --index, --graph or --all", param_hint="--all"
        )
    scope = "all" if everything or (index and graph) else "graph" if graph else "index"

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("kb.rebuild", {"kb": opened["kb_id"], "scope": scope})

    def render(result: dict[str, Any]) -> None:
        if result["documents"] is not None:
            console().print(
                f"index rebuilt: {result['documents']} documents, {result['contents']} contents "
                f"({result['shards_replayed']} record files read)"
            )
        if result["nodes"] is not None:
            console().print(
                f"graph rebuilt: {result['nodes']} nodes, {result['relations']} relations"
                + (f" ({result['skipped']} records skipped)" if result["skipped"] else "")
            )

    run(as_json, work, render)
