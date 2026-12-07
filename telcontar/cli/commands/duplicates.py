"""``tct duplicates``: the files that share their exact content, grouped."""

from __future__ import annotations

from typing import Any

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient


def _plural(count: int, one: str, many: str | None = None) -> str:
    return one if count == 1 else many or one + "s"


@app.command()
def duplicates(kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """List the identical files (same bytes), one group per content, from the latest scan."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        return await client.call("kb.duplicates", {"kb": opened["kb_id"]})

    def render(result: dict[str, Any]) -> None:
        out = console()
        found = result["groups"]
        if not found:
            out.print("no duplicates", markup=False)
            return
        extra = result["files"] - len(found)
        out.print(
            f"{len(found)} {_plural(len(found), 'group')} of identical files, "
            f"{result['files']} files ({extra} extra {_plural(extra, 'copy', 'copies')})",
            markup=False,
        )
        for group in found:
            out.print(
                f"\n{group['content_id'][:19]}  {len(group['paths'])} copies",
                markup=False,
                style="bold",
            )
            for path in group["paths"]:
                keep = "  (keep)" if path == group["canonical"]["path"] else ""
                out.print(f"  {path}{keep}", markup=False)

    run(as_json, work, render)
