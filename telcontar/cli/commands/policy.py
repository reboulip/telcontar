"""``tct policy``: read, approve and revoke the approval policy. Approving is for a person."""

from __future__ import annotations

import json
from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.cli.commands import plan as plan_cli
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError

policy_app = typer.Typer(no_args_is_help=True, help="Read, approve and revoke the approval policy.")
app.add_typer(policy_app, name="policy")

RULES = (
    "structure",
    "naming",
    "trash_criteria",
    "quarantine_criteria",
    "archive_criteria",
    "thresholds",
    "control_sample",
)


def _render(shown: dict[str, Any], *, stderr: bool = False) -> None:
    out = console(stderr=stderr)
    if not shown["version"]:
        out.print(f"no policy yet. {shown['note']}")
        return
    policy = shown["policy"]
    in_force = "in force" if shown["approved"] == shown["version"] else policy["status"]
    out.print(f"policy v{shown['version']} ({in_force}), approval mode {shown['mode']}")
    out.print(f"  why: {policy['rationale']}", markup=False)
    for name in RULES:
        out.print(f"  {name}: {json.dumps(policy[name], ensure_ascii=False)}", markup=False)
    out.print(shown["note"])
    for problem in shown["problems"]:
        out.print(f"  [problem] {problem}", markup=False)


@policy_app.command("show")
def show(
    version: Annotated[int | None, typer.Option("--version")] = None,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Show the policy in force, or the newest one."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        return await client.call("kb.policy", {"kb": kb_id, "version": version})

    run(as_json, work, _render)


@policy_app.command("approve")
def approve(
    version: Annotated[int | None, typer.Option("--version", help="Default: the newest.")] = None,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Show a proposed policy, then ask on the terminal whether to approve it."""

    async def work(client: KbClient) -> dict[str, Any]:
        if not plan_cli.interactive():
            raise TctError(
                ErrorCode.approval_required,
                "approving a policy needs a person at a terminal",
                "Run `tct policy approve` yourself in a terminal; it has no --yes flag.",
                {"reason": "person_needed"},
            )
        kb_id = (await open_kb(client, kb))["kb_id"]
        listed = await client.call("kb.policy", {"kb": kb_id})
        proposed = [v["version"] for v in listed["versions"] if v["status"] == "proposed"]
        wanted = version or max(proposed, default=0)
        if not wanted:
            raise TctError(ErrorCode.invalid_argument, "there is no proposed policy to approve")
        shown = await client.call("kb.policy", {"kb": kb_id, "version": wanted})
        _render(shown, stderr=True)
        if not typer.confirm("Approve this policy?", default=False, err=True):
            raise TctError(ErrorCode.approval_required, "not approved", "It stays a proposal.")
        wire = {"kb": kb_id, "version": wanted, "digest": shown["digest"]}
        return await client.call("policy.approve", wire)

    run(as_json, work, lambda r: console().print(f"policy v{r['version']} is in force"))


@policy_app.command("revoke")
def revoke(kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """Stop applying the policy: every plan waits for you again."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        return await client.call("policy.revoke", {"kb": kb_id})

    run(
        as_json,
        work,
        lambda r: console().print("revoked" if r["revoked"] else "no policy was in force"),
    )
