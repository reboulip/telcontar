"""``tct rename``: rename the documents by the naming convention of the base. With ``--pattern`` it
first proposes a convention, which only a person at a terminal approves."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.cli.commands import plan as plan_cli
from telcontar.cli.commands.analyze import finished
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError

ASIDE = {
    "missing_field": "a field of the pattern is missing",
    "not_sure": "a field is not sure enough",
    "invalid_name": "the new name is not valid on every system",
}


async def _convention(client: KbClient, kb_id: str, pattern: str) -> None:
    """Put the convention in force, unless it is already."""
    current = await client.call("kb.policy", {"kb": kb_id})
    if current["approved"]:
        there = await client.call("kb.policy", {"kb": kb_id, "version": current["approved"]})
        if ((there["policy"] or {}).get("naming") or {}).get("pattern") == pattern:
            return
    if not plan_cli.interactive():
        raise TctError(
            ErrorCode.approval_required,
            "approving a naming convention needs a person at a terminal",
            "Run this command yourself in a terminal; it has no --yes flag.",
            {"reason": "person_needed"},
        )
    rules = {"naming": {"pattern": pattern}}
    rationale = "Rename the documents by one convention (tct rename)."
    made = await client.call(
        "policy.propose", {"kb": kb_id, "policy": rules, "rationale": rationale}
    )
    err = console(stderr=True)
    err.print(f"naming convention: {pattern}", markup=False)
    for example in made["examples"]:
        err.print(f"  {example['path']} -> {example['name']}", markup=False)
    sure = made["rename_min_confidence"]
    err.print(f"{made['to_rename']} documents to rename (each field sure at {sure:.0%} or more)")
    _aside(made["left_aside"], stderr=True)
    err.print("Later documents that follow it are renamed without asking you, in most modes.")
    if not typer.confirm("Approve this naming convention?", default=False, err=True):
        raise TctError(ErrorCode.approval_required, "not approved", "It stays a proposal.")
    await client.call(
        "policy.approve", {"kb": kb_id, "version": made["version"], "digest": made["digest"]}
    )


def _aside(left: dict[str, int], *, stderr: bool = False) -> None:
    for reason, count in left.items():
        console(stderr=stderr).print(f"{count} left as they are: {ASIDE[reason]}")


@app.command()
def rename(
    pattern: Annotated[
        str | None,
        typer.Option("--pattern", help='A new convention, such as "{date:%Y-%m-%d} {title}".'),
    ] = None,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Rename all the documents of the base by its naming convention. Undo it with `tct undo`."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        if pattern is not None:
            await _convention(client, kb_id, pattern)
        result = await client.call("naming.apply", {"kb": kb_id})
        plan_id = result["plan_id"]
        if result["approval_required"]:
            raise TctError(
                ErrorCode.approval_required,
                f"{result['renames']} renames wait for you in plan {plan_id}",
                f"Read it with `tct plan preview {plan_id}`, then `tct plan approve {plan_id}` and "
                f"`tct plan apply {plan_id}`.",
                {"plan_id": plan_id, "reason": "person_needed"},
            )
        if result["job_id"]:
            done = await finished(client, result["job_id"], "Run `tct rename` again.")
            result |= {"state": done["state"], "counts": done["counts"]}
        return result

    def render(result: dict[str, Any]) -> None:
        out = console()
        if counts := result.get("counts"):
            out.print(f"{counts['done']} documents renamed ({result['pattern']})", markup=False)
            if counts["failed"] or counts["skipped"]:
                out.print(f"{counts['failed']} failed, {counts['skipped']} skipped")
        else:
            out.print("nothing to rename")
        _aside(result["left_aside"])
        if result["least_sure"]:
            out.print("the least sure, to check:")
            for name in result["least_sure"]:
                line = f"  {name['path']} -> {name['name']} ({name['confidence']:.0%})"
                out.print(line, markup=False)
        if result["remaining"]:
            out.print(f"{result['remaining']} documents left: run `tct rename` again")
        if result.get("counts"):
            out.print(f"Undo with `tct undo {result['plan_id']}`.")

    run(as_json, work, render)
