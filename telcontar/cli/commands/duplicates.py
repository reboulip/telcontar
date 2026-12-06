"""``tct duplicates``: the files that share their exact content, grouped."""

from __future__ import annotations

from typing import Any

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient

PAGE = 500


def _plural(count: int, one: str, many: str | None = None) -> str:
    return one if count == 1 else many or one + "s"


@app.command()
def duplicates(kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """List the identical files (same bytes), one group per content, from the latest scan."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        groups: dict[str, list[str]] = {}
        cursor = None
        while True:  # shortcut: reads every page of doc.list; a dedicated query comes with Phase 31
            page = await client.call(
                "doc.list", {"kb": opened["kb_id"], "limit": PAGE, "cursor": cursor}
            )
            for item in page["items"]:
                if item["duplicate"]:
                    groups.setdefault(item["content_id"], []).append(item["path"])
            cursor = page["next_cursor"]
            if cursor is None:
                break
        ordered = sorted(groups.items(), key=lambda g: (-len(g[1]), sorted(g[1])[0]))
        return {
            "groups": [{"content_id": cid, "paths": sorted(paths)} for cid, paths in ordered],
            "files": sum(len(paths) for paths in groups.values()),
        }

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
                out.print(f"  {path}", markup=False)

    run(as_json, work, render)
