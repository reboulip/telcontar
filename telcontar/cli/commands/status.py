"""``tct status``: file states, knowledge levels, reliability and what to do next."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from rich import box
from rich.columns import Columns
from rich.table import Table
from rich.text import Text

from telcontar.cli.app import JsonOpt, KbOpt, app, base_relative, console, open_kb, run
from telcontar.core.client import KbClient


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{round(value * 100)} %"


TROUBLE = {"missing", "failed", "stale", "quarantined"}


def _figures(cells: dict[str, Any]) -> Columns:
    """``new 8   unchanged 130``, lined up: what is zero is dim, what asks for a look is yellow."""
    shown = []
    for name, value in cells.items():
        empty = value in (0, "0 %", "n/a")
        style = "dim" if empty else "bold yellow" if name in TROUBLE else "bold"
        shown.append(Text.assemble((f"{name} ", "dim" if empty else ""), (str(value), style)))
    return Columns(shown, padding=(0, 3))


@app.command()
def status(
    kb: KbOpt = None,
    path: Annotated[str | None, typer.Option(help="Only this folder (and below).")] = None,
    state: Annotated[
        list[str] | None,
        typer.Option(
            "--state",
            help="A file state, duplicate, a level (L0-L4) or a marker (stale, failed, excluded, "
            "quarantined). Repeat to match any.",
        ),
    ] = None,
    type_: Annotated[str | None, typer.Option("--type", help="Only this document type.")] = None,
    as_json: JsonOpt = False,
) -> None:
    """Show the state of the base."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        folder = None if path is None else base_relative(path, opened["root"])
        return await client.call(
            "kb.status",
            {"kb": opened["kb_id"], "path": folder, "state": state or [], "type": type_},
        )

    def render(result: dict[str, Any]) -> None:
        out = console()
        files, know, rel = result["files"], result["knowledge"], result["reliability"]
        info = result["kb"]
        out.print(
            Text.assemble(
                ("Base « ", "bold"),
                (info["name"], "bold"),
                (" »", "bold"),
                f"  profile {info['profile']}, {result['documents']['tracked']} documents tracked",
            )
        )
        file_columns = ("new", "unchanged", "modified", "moved", "missing", "ignored", "duplicate")
        fields = {n: _percent(v) for n, v in rel["by_field"].items() if v is not None}
        table = Table(box=box.ROUNDED, show_header=False, show_lines=True, width=min(out.width, 88))
        table.add_column(style="bold cyan", no_wrap=True)
        table.add_column(ratio=1)
        table.add_row("Files", _figures({name: files[name] for name in file_columns}))
        table.add_row("Knowledge", _figures({**know["levels"], **know["markers"]}))
        table.add_row("Reliability", _figures({"all": _percent(rel["base"]), **fields}))
        out.print(table)
        for job in result["jobs"]:
            progress = job["progress"]
            shown = (
                f" {progress['done']}/{progress['total']}" if progress and progress["total"] else ""
            )
            out.print(Text(f"Job: {job['kind']} {job['state']}{shown}"))
        if result.get("readme_hint"):
            # soft_wrap: the hint holds two lines to copy, a hard wrap would break them
            out.print(Text(f"README: {result['readme_hint']}"), soft_wrap=True)
        for item in result["suggestions"]:
            arrow = f" → {item['command']}" if item["command"] else ""
            out.print(Text(f"Suggestion: {item['text']}{arrow}"))

    run(as_json, work, render)
