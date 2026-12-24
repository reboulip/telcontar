"""``tct check``: the health of a base and what to do about each finding."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


@app.command()
def check(
    limit: Annotated[int, typer.Option(help="Items listed per finding.", min=1, max=500)] = 10,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Check the health of the base: duplicates, old versions, contradictions, filing, names."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("kb.check", {"kb": opened["kb_id"], "limit": limit})

    def render(result: dict[str, Any]) -> None:
        out = console()
        for found in result["findings"]:
            label = found["kind"].replace("_", " ")
            said = found["reason"].replace("_", " ") if found["status"] == "not_checked" else ""
            state = f"not checked ({said})" if said else str(found["count"])
            out.print(f"\n{label}: {state}", markup=False, style="bold")
            for item in found["items"]:
                extra = " - ".join(x for x in (item["detail"], item["expected"]) if x)
                out.print(
                    f"  {item['path'] or item['ref']}" + (f"  ({extra})" if extra else ""),
                    markup=False,
                )
            if found["truncated"]:
                out.print("  ...", markup=False)
            if found["status"] == "found" and found["command"]:
                out.print(f"  -> {found['command']}", markup=False)

    run(as_json, work, render)
