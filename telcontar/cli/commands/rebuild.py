"""``tct rebuild``: recreate the local index from the records."""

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
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Rebuild the local index of the base from its records."""
    if not index:  # only one thing can be rebuilt today; ask for it by name
        raise typer.BadParameter("say what to rebuild: --index", param_hint="--index")

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("kb.rebuild", {"kb": opened["kb_id"], "scope": "index"})

    def render(result: dict[str, Any]) -> None:
        console().print(
            f"index rebuilt: {result['documents']} documents, {result['contents']} contents "
            f"({result['shards_replayed']} record files read)"
        )

    run(as_json, work, render)
