"""``tct ventilate``: place the documents with the rules and the local models, then apply what
needs no one. New files also take the names of the approved naming convention, and the registers
exported before are completed. It never approves: what waits for you stays a previewed plan (exit
code 3).

With ``--llm`` the embedded runtime places the documents the local stages left undecided, after
the estimate is shown and agreed to (``--yes`` without a terminal)."""

from __future__ import annotations

from pathlib import PurePosixPath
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


async def _follow_up(client: KbClient, kb_id: str, fresh: int) -> dict[str, Any]:
    """What the new documents add to the registers, once the files have their place and name."""
    done = await client.call("kb.export", {"kb": kb_id, "refresh": True})
    return {"registers": done["files"], "not_analysed": fresh}


def _follow_up_lines(result: dict[str, Any]) -> list[str]:
    lines = []
    for item in result["registers"]:
        what = f"{item['path']}: new or changed lines: {item['added']}"
        if item["outcome"] == "busy":
            lines.append(f"{item['path']}: open in another program, not completed")
        elif not item["added"]:
            continue
        elif item["outcome"] == "edited":
            lines.append(f"{what}, not written: you edited this file, add them by hand")
        elif item["outcome"] == "outdated":
            folder = PurePosixPath(item["path"]).parent
            lines.append(f'{what}, not written: run `tct export {item["name"]} --to "{folder}"`')
        else:
            lines.append(what)
    if fresh := result["not_analysed"]:
        lines.append(
            f"new documents not analysed: {fresh}. Their names and the registers may lack "
            "something: run `tct analyze`, then `tct ventilate` again."
        )
    return lines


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
        out.print("nothing to move or rename")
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
    """Place the documents in the taxonomy, give new files their conventional names, complete the
    exported registers. The plan runs when the approval mode allows it."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        wire: dict[str, Any] = {"kb": kb_id, "calibrate": calibrate}
        if path is not None:
            wire["selection"] = {"path_prefix": path}
        known = (await client.call("kb.status", {"kb": kb_id, "state": ["new"]}))["knowledge"]
        unread = known["levels"]["L0"] + known["levels"]["L1"] - known["markers"]["failed"]
        fresh = max(0, unread)  # a failed one has no text to read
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
                return result | await _follow_up(client, kb_id, fresh)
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
            more = await _follow_up(client, kb_id, fresh)
            if not as_json:
                for line in _follow_up_lines(more):
                    console(stderr=True).print(line, markup=False)
            raise TctError(
                ErrorCode.approval_required,
                f"{_changes(result)} wait for you in plan {plan_id}",
                f"Read it with `tct plan preview {plan_id}`, then `tct plan approve {plan_id}` and "
                f"`tct plan apply {plan_id}`.",
                {"plan_id": plan_id, "reason": "person_needed", "counts": done["counts"], **more},
            )
        started = await client.call(
            "plan.apply",
            {"kb": kb_id, "plan_id": plan_id, "confirm_token": shown["confirm_token"]},
        )
        if started.get("job_id"):
            result["state"] = (await _job(client, started["job_id"]))["state"]
        if policy := shown.get("policy"):
            result["check_by_hand"] = [seq + 1 for seq in policy["sample"]]
        return result | await _follow_up(client, kb_id, fresh)

    def render(result: dict[str, Any]) -> None:
        for line in served_lines(result["served"]) if result.get("served") else []:
            console().print(line, markup=False)
        _report(result)
        for line in _follow_up_lines(result) if "registers" in result else []:
            console().print(line, markup=False)
        if result.get("check_by_hand"):
            numbers = ", ".join(map(str, result["check_by_hand"]))
            console().print(f"check by hand: operations {numbers} of the plan")
        if result.get("state") == "applied":
            console().print("Undo with `tct undo`.")

    run(as_json, work, render)
