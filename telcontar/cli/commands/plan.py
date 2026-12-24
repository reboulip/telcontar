"""``tct plan``: preview, approve and apply a plan. Approving is for a person at a terminal.

``tct plan approve`` asks on the terminal and has no ``--yes``: a script or a model that can run
shell commands cannot approve a plan by a flag. Without a terminal it refuses (exit code 3).
"""

from __future__ import annotations

import sys
from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError

plan_app = typer.Typer(no_args_is_help=True, help="Preview, approve and apply a plan.")
app.add_typer(plan_app, name="plan")

PlanArg = Annotated[str, typer.Argument(help="The plan id.")]


def interactive() -> bool:
    """Is a person at a terminal? Tests replace this one function."""
    return sys.stdin.isatty() and sys.stderr.isatty()


async def _preview(client: KbClient, kb: str | None, plan_id: str) -> tuple[str, dict[str, Any]]:
    kb_id = (await open_kb(client, kb))["kb_id"]
    shown = await client.call("plan.preview", {"kb": kb_id, "plan_id": plan_id, "limit": 200})
    return kb_id, shown


def _render_preview(shown: dict[str, Any], *, stderr: bool = False) -> None:
    out = console(stderr=stderr)
    counts = shown["counts"]
    ops = ", ".join(f"{name} {n}" for name, n in counts["ops"].items()) or "no operation"
    out.print(f"plan {shown['plan_id']} (revision {shown['revision']}): {ops}")
    if shown.get("title"):
        out.print(f"  title: {shown['title']}", markup=False)
    if shown.get("rationale"):
        out.print(f"  why: {shown['rationale']}", markup=False)
    for change in shown["changes"]:
        arrow = f"{change['from']} -> {change['to']}" if change.get("from") else str(change["to"])
        out.print(f"  {change['op']:<12} {change['outcome']:<8} {arrow}", markup=False)
    for check in shown["checks"]:
        out.print(f"  [{check['level']}] {check['code']}: {check['path']}", markup=False)
    if policy := shown.get("policy"):
        out.print(
            f"policy v{policy['version']}: {policy['deviations']} deviations, "
            f"{policy['below_threshold']} below the threshold"
        )
        if policy["sample"]:
            numbers = ", ".join(str(seq + 1) for seq in policy["sample"])
            out.print(f"  to check by hand after the apply: operations {numbers}")
    if shown.get("truncated"):
        out.print("  ... the list above is cut: the plan holds more operations than shown")
    out.print(
        f"errors: {counts['errors']}, warnings: {counts['warnings']}; "
        f"approval {'required' if shown['approval']['required'] else 'not required'} "
        f"(mode {shown['approval']['mode']})"
    )


@plan_app.command("preview")
def preview(plan_id: PlanArg, kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """Show what a plan would do, and the checks."""

    async def work(client: KbClient) -> dict[str, Any]:
        return (await _preview(client, kb, plan_id))[1]

    run(as_json, work, _render_preview)


@plan_app.command("approve")
def approve(plan_id: PlanArg, kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """Show the plan, then ask on the terminal whether to approve it. Needs a terminal."""

    async def work(client: KbClient) -> dict[str, Any]:
        if not interactive():
            raise TctError(
                ErrorCode.approval_required,
                "approving a plan needs a person at a terminal",
                "Run `tct plan approve` yourself in a terminal; it has no --yes flag.",
                {"plan_id": plan_id, "reason": "person_needed"},
            )
        kb_id, shown = await _preview(client, kb, plan_id)
        _render_preview(shown, stderr=True)
        if not typer.confirm("Approve this plan?", default=False, err=True):
            raise TctError(
                ErrorCode.plan_not_approved,
                f"plan {plan_id} was not approved",
                "It stays pending.",
                {"plan_id": plan_id, "reason": "declined"},
            )
        return await client.call(
            "plan.approve",
            {"kb": kb_id, "plan_id": plan_id, "confirm_token": shown["confirm_token"]},
        )

    run(
        as_json,
        work,
        lambda result: console().print(
            f"plan {result['plan_id']} approved. Apply it with: tct plan apply {result['plan_id']}",
            markup=False,
        ),
    )


@plan_app.command("apply")
def apply(plan_id: PlanArg, kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """Apply an approved plan and wait for the end. Undo it with `tct undo`."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id, shown = await _preview(client, kb, plan_id)
        started = await client.call(
            "plan.apply",
            {"kb": kb_id, "plan_id": plan_id, "confirm_token": shown["confirm_token"]},
        )
        if started["job_id"] is None:
            return {"plan_id": plan_id, "state": started["state"], "counts": None, "changes": []}
        job = await client.job_wait(started["job_id"])
        if job["state"] != "succeeded":
            error = job.get("error") or {}
            raise TctError(ErrorCode.internal, error.get("message", f"job {job['state']}"))
        return dict(job["result"])

    def render(result: dict[str, Any]) -> None:
        counts = result["counts"] or {}
        console().print(
            f"plan {result['plan_id']}: {result['state']}"
            + (
                f" ({counts['done']} done, {counts['skipped']} skipped, {counts['failed']} failed)"
                if counts
                else ""
            ),
            markup=False,
        )
        for change in result["changes"]:
            if change["outcome"] == "failed":
                console().print(
                    f"  failed: {change['op']} {change.get('from') or ''}: {change['reason']}",
                    markup=False,
                )

    run(as_json, work, render)


@plan_app.command("quarantine-1x")
def quarantine_1x(kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """Draft the plan that moves a migrated base's 1.x `_quarantine/` files into the trash."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        return await client.call("plan.migrate_quarantine", {"kb": kb_id})

    def render(result: dict[str, Any]) -> None:
        console().print(
            f"plan {result['plan_id']}: {result['op_count']} files from _quarantine/. "
            f"Next: tct plan preview {result['plan_id']}, then approve and apply it.",
            markup=False,
        )

    run(as_json, work, render)
