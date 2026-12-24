"""``tct ventilate``: place the documents with the rules and the local models, then apply what
needs no one. It never approves: what waits for you stays a previewed plan (exit code 3).

With ``--llm`` the embedded runtime places the documents the local stages left undecided, after
the estimate is shown and agreed to (``--yes`` without a terminal)."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.cli.commands.analyze import YesOpt, finished, serve, served_lines
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError

RATIONALE = "File the documents in their categories (tct ventilate)."


async def _job(client: KbClient, job_id: str) -> dict[str, Any]:
    return await finished(client, job_id, "Run `tct ventilate` again.")


def _changes(result: dict[str, Any]) -> str:
    renames = f", {result['renames']} renames" if result["renames"] else ""
    return f"{result['moves']} moves{renames}"


def _report(result: dict[str, Any]) -> None:
    out = console()
    if found := result.get("calibration"):
        out.print(f"calibration on {found['validated']} validated documents:")
        for stage, threshold in found["thresholds"].items():
            state = "uncalibrated" if threshold is None else f"from {threshold}"
            out.print(f"  {stage}: {state} ({found['decisions'][stage]} decisions)")
        return
    counts = result["counts"]
    stages = ", ".join(
        f"{n} {name}" for name, n in counts.items() if name in result["stages"] and n
    )
    out.print(f"{counts['documents']} documents: {counts['decided']} decided ({stages or '-'})")
    out.print(f"{counts.get('undecided', 0)} undecided")
    if counts.get("classify_tokens"):
        out.print(f"local classifier: {counts['classify_tokens']} tokens")
    if plan := result.get("plan_id"):
        out.print(f"plan {plan}: {result['state']}, {_changes(result)}")
    else:
        out.print("nothing to move")
    if result.get("remaining"):
        out.print(
            f"{result['remaining']} documents left: run `tct ventilate` again after this plan"
        )


@app.command()
def ventilate(
    path: Annotated[
        str | None, typer.Option("--path", help="Only the documents under this folder.")
    ] = None,
    calibrate: Annotated[
        bool,
        typer.Option("--calibrate", help="Measure the confidence each stage can be trusted from."),
    ] = False,
    llm: Annotated[
        bool,
        typer.Option("--llm", help="Have the embedded runtime place the undecided documents."),
    ] = False,
    yes: YesOpt = False,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Place the documents in the taxonomy and apply the plan when the approval mode allows it."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        wire: dict[str, Any] = {"kb": kb_id, "calibrate": calibrate}
        if path is not None:
            wire["selection"] = {"path_prefix": path}
        started = await client.call("placement.suggest", wire)
        done = await _job(client, started["job_id"])
        if calibrate:
            return done
        result = {**done, "stages": ["rules", "neighbours", "classifier", "llm", "human"]}
        if llm and done["counts"].get("undecided"):
            selection = {**wire.get("selection", {}), "placement_run": done["run_id"]}
            started = await client.call(
                "kb.analyze", {"kb": kb_id, "selection": selection, "embedded": True}
            )
            prepared = await _job(client, started["job_id"])
            result["served"] = await serve(client, kb_id, prepared, yes, done["run_id"])
            left = await client.call(
                "placement.page",
                {"kb": kb_id, "run_id": done["run_id"], "undecided_only": True, "limit": 1},
            )
            counts = result["counts"] = dict(done["counts"])  # the run's counts are frozen
            placed = counts["undecided"] - left["total"]
            counts |= {"undecided": left["total"], "llm": counts.get("llm", 0) + placed}
            counts["decided"] = counts.get("decided", 0) + placed
        try:
            made = await client.call(
                "placement.plan", {"kb": kb_id, "run_id": done["run_id"], "rationale": RATIONALE}
            )
        except TctError as exc:
            if exc.data and exc.data.get("reason") == "nothing_to_do":
                return result
            raise
        plan_id, result["remaining"] = made["plan_id"], made["remaining"]
        shown = await client.call("plan.preview", {"kb": kb_id, "plan_id": plan_id, "limit": 5000})
        result |= {
            "plan_id": plan_id,
            "state": shown["state"],
            "moves": shown["counts"]["ops"].get("move", 0),
            "renames": shown["counts"]["ops"].get("rename", 0),
        }
        if shown["approval"]["required"] or not shown["ok"]:
            raise TctError(
                ErrorCode.approval_required,
                f"{_changes(result)} wait for you in plan {plan_id}",
                f"Read it with `tct plan preview {plan_id}`, then `tct plan approve {plan_id}` and "
                f"`tct plan apply {plan_id}`.",
                {"plan_id": plan_id, "reason": "person_needed", "counts": done["counts"]},
            )
        started = await client.call(
            "plan.apply",
            {"kb": kb_id, "plan_id": plan_id, "confirm_token": shown["confirm_token"]},
        )
        if started.get("job_id"):
            result["state"] = (await _job(client, started["job_id"]))["state"]
        if policy := shown.get("policy"):
            result["check_by_hand"] = [seq + 1 for seq in policy["sample"]]
        return result

    def render(result: dict[str, Any]) -> None:
        for line in served_lines(result["served"]) if result.get("served") else []:
            console().print(line, markup=False)
        _report(result)
        if result.get("check_by_hand"):
            numbers = ", ".join(map(str, result["check_by_hand"]))
            console().print(f"check by hand: operations {numbers} of the plan")
        if result.get("state") == "applied":
            console().print("Undo with `tct undo`.")

    run(as_json, work, render)
