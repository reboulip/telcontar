"""``tct undo``: take back the last applied plan (or the one named)."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def undo(
    plan_id: Annotated[
        str | None, typer.Argument(help="Plan id (default: the last applied).")
    ] = None,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Undo an applied plan: files go back, nothing is deleted."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("plan.undo", {"kb": opened["kb_id"], "plan_id": plan_id})

    def render(result: dict[str, Any]) -> None:
        counts = result["counts"]
        console().print(
            f"plan {result['plan_id']} undone: {counts['reverted']} reverted, "
            f"{counts['kept']} left as they are"
        )

    run(as_json, work, render)
