"""``tct analyze``: prepare an analysis (local stages, estimate, worklist) and print its worklist id.

It never serves the worklist: a runtime does that with the ``tct-analyse-document`` skill
(``analyze`` with the worklist id, ``doc_text``, ``doc_set_metadata``).
"""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError


@app.command()
def analyze(
    kb: KbOpt = None,
    depth: Annotated[
        str, typer.Option("--depth", help="L2: an excerpt of each document. L3: all of it.")
    ] = "L2",
    reproduce_by: Annotated[
        str | None,
        typer.Option(
            "--reproduce-by", help="Produce again the fields of this producer (`*` allowed)."
        ),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Model id of the runtime, to price the estimate.")
    ] = None,
    as_json: JsonOpt = False,
) -> None:
    """Prepare the model pass of an analysis and print the worklist id and the estimate."""
    params: dict[str, Any] = {"depth": depth, "model": model}
    if reproduce_by is not None:
        params["selection"] = {"reproduce_by": reproduce_by}

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        started = await client.call("kb.analyze", {"kb": opened["kb_id"], **params})
        status = await client.job_wait(started["job_id"])
        if status["state"] != "succeeded":
            error = status.get("error") or {}
            raise TctError(
                ErrorCode(error["code"])
                if error.get("code") in list(ErrorCode)
                else ErrorCode.internal,
                str(error.get("message") or f"the analysis ended {status['state']}"),
                str(error.get("hint") or "Run `tct analyze` again: it resumes where it stopped."),
            )
        return dict(status["result"])

    def render(result: dict[str, Any]) -> None:
        estimate, counts = result["estimate"], result["counts"]
        price = estimate["price_usd"]
        console().print(
            f"worklist {result['worklist_id']}: {result['items']} documents at {result['depth']}, "
            f"{result['batches']} batches"
        )
        console().print(
            f"estimate: {estimate['input_tokens']} tokens in, {estimate['output_tokens']} out"
            + (f", about {price} USD" if price is not None else " (no price known for this model)")
            + f"; local CPU {result['local_cpu_minutes']} min"
        )
        left_out = ", ".join(f"{n} {name}" for name, n in counts.items() if n)
        if left_out:
            console().print(f"left out: {left_out}")
        for warning in result["warnings"]:
            console().print(f"warning: {warning}", markup=False)
        console().print("A runtime serves it with the tct-analyse-document skill.")

    run(as_json, work, render)
