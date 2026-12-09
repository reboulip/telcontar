"""``tct status``: file states, knowledge levels, reliability and what to do next."""

from __future__ import annotations

from typing import Annotated, Any

import typer
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from telcontar.cli.app import JsonOpt, KbOpt, app, base_relative, console, open_kb, run
from telcontar.core.client import KbClient


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{round(value * 100)} %"


def _table(out: Console, title: str, cells: dict[str, Any]) -> None:
    """One row of figures under their names, e.g. the levels L0-L4 side by side."""
    table = Table("", *cells, box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False)
    table.columns[0].style = "bold"
    for column in table.columns[1:]:
        column.justify = "right"
    table.add_row(title, *(str(value) for value in cells.values()))
    out.print(table)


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
        _table(out, "Files", {name: files[name] for name in file_columns})
        _table(out, "Knowledge", {**know["levels"], **know["markers"]})
        fields = {n: _percent(v) for n, v in rel["by_field"].items() if v is not None}
        _table(out, "Reliability", {"all": _percent(rel["base"]), **fields})
        for job in result["jobs"]:
            progress = job["progress"]
            shown = (
                f" {progress['done']}/{progress['total']}" if progress and progress["total"] else ""
            )
            out.print(Text(f"Job: {job['kind']} {job['state']}{shown}"))
        notes = {
            "no_markers": "README.md has no tct markers: add the two marker lines to let tct write the "
            "base identity in it (see docs), or ignore this.",
            "damaged": "README.md has damaged tct markers: tct does not touch it. Fix the markers.",
            "missing": "README.md was removed: tct does not recreate it. Put back an empty file with "
            "the two tct marker lines to start again.",
            "unreadable": "README.md cannot be read (not UTF-8, a link, or locked): tct does not touch it.",
        }
        if result.get("readme") in notes:
            out.print(Text(f"README: {notes[result['readme']]}"))
        for item in result["suggestions"]:
            arrow = f" → {item['command']}" if item["command"] else ""
            out.print(Text(f"Suggestion: {item['text']}{arrow}"))

    run(as_json, work, render)
