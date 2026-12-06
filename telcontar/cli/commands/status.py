"""``tct status``: file states, knowledge levels, reliability and what to do next."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, base_relative, console, open_kb, run
from telcontar.core.client import KbClient


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{round(value * 100)} %"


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
        out.print(
            f"Base « {result['kb']['name']} » · profile {result['kb']['profile']} · "
            f"{result['documents']['tracked']} documents tracked",
            markup=False,
        )
        out.print(
            "Files      : "
            + " · ".join(f"{files[s]} {s}" for s in ("new", "modified", "moved", "missing"))
            + f" · {files['duplicate']} duplicates",
            markup=False,
        )
        levels = " · ".join(f"{name} {count}" for name, count in know["levels"].items())
        out.print(
            f"Knowledge  : {levels} · {know['markers']['stale']} stale · "
            f"{know['markers']['failed']} failed",
            markup=False,
        )
        fields = " · ".join(
            f"{n} {_percent(v)}" for n, v in rel["by_field"].items() if v is not None
        )
        out.print(f"Reliability: {_percent(rel['base'])} ({fields})", markup=False)
        for job in result["jobs"]:
            out.print(f"Job        : {job['kind']} {job['state']}", markup=False)
        for item in result["suggestions"]:
            arrow = f" → {item['command']}" if item["command"] else ""
            out.print(f"Suggestion : {item['text']}{arrow}", markup=False)

    run(as_json, work, render)
