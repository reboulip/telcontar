"""``tct contradictions``: list the contradictions between knowledge units, and resolve them.

Resolving is for a person at a terminal: it asks, and has no ``--yes``. Without a terminal it
refuses (exit code 3), like ``tct plan approve``.
"""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.cli.commands import plan
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError

contradictions_app = typer.Typer(
    help="List the contradictions between knowledge units, and resolve them."
)
app.add_typer(contradictions_app, name="contradictions")

IdArg = Annotated[str, typer.Argument(help="The contradiction id (see `tct contradictions`).")]


def _render(result: dict[str, Any]) -> None:
    out = console()
    if not result["items"]:
        out.print("no contradictions", markup=False)
        return
    for item in result["items"]:
        # the bundle view and `tct check` show only these: they change which document to read
        mark = "  (changes which document to read)" if item.get("matters") else ""
        out.print(f"{item['id']}  [{item['status']}]{mark}", markup=False, style="bold")
        out.print(f"  why: {item['why']}", markup=False)
        for ku in item["kus"]:
            out.print(
                f"  {ku['id']} ({ku['type']}, {ku['validity']}): {ku['statement']}", markup=False
            )
        if item["proposed"]:
            out.print(f"  proposed: {item['proposed']}", markup=False)
        if item["resolution"]:
            out.print(f"  resolved: {item['resolution']}", markup=False)
    if result["truncated"]:
        out.print(f"... {result['count']} in all; the list is cut")


@contradictions_app.callback(invoke_without_command=True)
def list_contradictions(
    ctx: typer.Context,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
    all_: Annotated[bool, typer.Option("--all", help="Include the resolved ones.")] = False,
) -> None:
    """List the open contradictions (all of them with --all). Those that change which document
    to read are marked: the bundle view and `tct check` show only them."""
    if ctx.invoked_subcommand is not None:
        return

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        status = "all" if all_ else "open"
        return await client.call("contradiction.list", {"kb": opened["kb_id"], "status": status})

    run(as_json, work, _render)


@contradictions_app.command("resolve")
def resolve(
    contradiction_id: IdArg,
    winner: Annotated[str | None, typer.Option(help="The unit that stays in force.")] = None,
    keep_both: Annotated[bool, typer.Option(help="Both units stay valid.")] = False,
    justification: Annotated[
        str | None, typer.Option(help="Why. Asked on the terminal when absent.")
    ] = None,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Resolve one contradiction: --winner KU (the other becomes replaced) or --keep-both."""

    async def work(client: KbClient) -> dict[str, Any]:
        if not plan.interactive():
            raise TctError(
                ErrorCode.approval_required,
                "resolving a contradiction needs a person at a terminal",
                "Run `tct contradictions resolve` yourself in a terminal; it has no --yes flag.",
                {"id": contradiction_id, "reason": "person_needed"},
            )
        if keep_both == (winner is not None):
            raise TctError(
                ErrorCode.invalid_argument,
                "give exactly one of --winner KU and --keep-both",
                "Run `tct contradictions` to see the two units.",
            )
        why = justification or typer.prompt("Why", err=True)
        outcome = "both_valid" if keep_both else "winner"
        if not typer.confirm(f"Resolve {contradiction_id} ({outcome})?", default=False, err=True):
            raise TctError(
                ErrorCode.approval_required,
                f"{contradiction_id} was not resolved",
                "It stays open.",
                {"id": contradiction_id, "reason": "declined"},
            )
        opened = await open_kb(client, kb)
        return await client.call(
            "contradiction.resolve",
            {
                "kb": opened["kb_id"],
                "id": contradiction_id,
                "outcome": outcome,
                **({"winner": winner} if winner else {}),
                "justification": why,
            },
        )

    run(
        as_json,
        work,
        lambda r: console().print(f"{r['id']} resolved ({r['outcome']})", markup=False),
    )
