"""``tct analyze``: prepare an analysis (local stages, estimate, worklist) and print its worklist id.

Without ``--run`` it never serves the worklist: a runtime does that with the
``tct-analyse-document`` skill (``analyze`` with the worklist id, ``doc_text``,
``doc_set_metadata``). With ``--run`` the embedded runtime serves it as a job, after the estimate
is shown and agreed to: at a terminal, or with ``--yes`` (scheduled tasks, right-click).
"""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.cli.commands import plan
from telcontar.core import budget
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError

RunOpt = Annotated[
    bool, typer.Option("--run", help="Serve it now with the embedded runtime (a paid model).")
]
YesOpt = Annotated[
    bool, typer.Option("--yes", help="Agree to the estimate without a question (scheduled tasks).")
]


async def finished(client: KbClient, job_id: str, again: str) -> dict[str, Any]:
    status = await client.job_wait(job_id)
    if status["state"] != "succeeded":
        error = status.get("error") or {}
        raise TctError(
            ErrorCode(error["code"])
            if error.get("code") in list(ErrorCode)
            else ErrorCode.internal,
            str(error.get("message") or f"the job ended {status['state']}"),
            str(error.get("hint") or again),
        )
    return dict(status["result"])


def _price(rows: list[dict[str, Any]], tokens_in: int, tokens_out: int) -> float | None:
    active = next((r for r in rows if r["active"]), None)
    if active is None or None in (active["price_input_per_m"], active["price_output_per_m"]):
        return None
    price = budget.Price(
        input_per_m=active["price_input_per_m"], output_per_m=active["price_output_per_m"]
    )
    return round(budget.cost(price, tokens_in, tokens_out), 4)


async def serve(
    client: KbClient, kb_id: str, prepared: dict[str, Any], yes: bool, run_id: str | None = None
) -> dict[str, Any] | None:
    """Show the estimate, get the user's agreement, then serve the worklist and wait. ``None``
    when there is nothing to serve."""
    if not prepared["items"]:
        return None
    estimate = budget.Estimate.model_validate(prepared["estimate"])
    expected = budget.runtime_tokens(estimate, str(prepared["depth"]))
    listed = await client.call("runtime.providers", {})
    price = _price(listed["providers"], expected - estimate.output_tokens, estimate.output_tokens)
    typer.echo(
        f"the model will read {prepared['items']} documents: about {expected} tokens with its "
        f"instructions ({estimate.input_tokens} of document text)"
        + (f", about {price} USD at your price" if price is not None else " (no price set)")
        + "; it stops at twice that, or at the cap of the base",
        err=True,
    )
    if not yes:
        if not plan.interactive():
            raise TctError(
                ErrorCode.approval_required,
                "running the model needs your agreement",
                "Run the command at a terminal, or add --yes (a scheduled task).",
                {"reason": "confirmation_needed"},
            )
        if not typer.confirm("Run the model now?", default=False, err=True):
            raise TctError(
                ErrorCode.approval_required,
                "the model was not run",
                "Nothing was sent. The worklist stays ready.",
                {"reason": "declined", "worklist_id": prepared["worklist_id"]},
            )
    wire = {
        "kb": kb_id,
        "worklist_id": prepared["worklist_id"],
        "budget_tokens": max(1, expected),
        "run_id": run_id,
    }
    started = await client.call("runtime.serve", wire)
    return await finished(client, started["job_id"], "Run the command again: it continues.")


def served_lines(report: dict[str, Any]) -> list[str]:
    price = report["price_usd"]
    lines = [
        f"the model read {report['items']} documents in {report['batches']} batches: "
        f"{report['input_tokens']} tokens in, {report['output_tokens']} out"
        + (f", about {price} USD at your price" if price is not None else "")
    ]
    if report.get("failed"):
        lines.append(
            f"{report['failed']} documents could not be finished: the next run tries again"
        )
    if report["stopped"] == "limit":
        lines.append(
            f"stopped at {report['limit_tokens']} tokens; {report['remaining']} documents left: "
            "run the command again to go on"
        )
    elif report["stopped"] == "error":
        lines.append(
            f"stopped: the provider kept refusing; {report['remaining']} documents left: "
            "run the command again later"
        )
    elif report["stopped"] == "cancelled":
        lines.append(
            f"stopped by you; {report['remaining']} documents left: run the command again to go on"
        )
    return lines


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
    run_it: RunOpt = False,
    yes: YesOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Prepare the model pass of an analysis and print the worklist id and the estimate; with
    --run, have the embedded runtime do it."""
    params: dict[str, Any] = {"depth": depth, "model": model}
    if reproduce_by is not None:
        params["selection"] = {"reproduce_by": reproduce_by}

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        started = await client.call("kb.analyze", {"kb": kb_id, **params})
        again = "Run `tct analyze` again: it resumes where it stopped."
        prepared = await finished(client, started["job_id"], again)
        if run_it:
            prepared["served"] = await serve(client, kb_id, prepared, yes)
        return prepared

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
        if not run_it:
            console().print("A runtime serves it with the tct-analyse-document skill.")
        for line in served_lines(result["served"]) if result.get("served") else []:
            console().print(line, markup=False)

    run(as_json, work, render)
