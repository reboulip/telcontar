"""``tct taxonomy``: read the taxonomy and validate a draft. Validating is for a person."""

from __future__ import annotations

from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.cli.commands import plan as plan_cli
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError

taxonomy_app = typer.Typer(no_args_is_help=True, help="Read and validate the taxonomy.")
app.add_typer(taxonomy_app, name="taxonomy")


def _render(shown: dict[str, Any], *, stderr: bool = False) -> None:
    out = console(stderr=stderr)
    if not shown["version"]:
        out.print(f"no taxonomy yet. Templates of the profile: {', '.join(shown['templates'])}")
        return
    out.print(f"taxonomy v{shown['version']} ({shown['status']})")
    taxonomy, counts = shown["taxonomy"], {c["id"]: c for c in shown["summary"]["by_category"]}
    for category in taxonomy["categories"]:
        count = counts[category["id"]]
        out.print(
            f"  {count['path']}  [{category['id']}] {count['placed']} placed, "
            f"{count['in_place']} in place",
            markup=False,
        )
    total = shown["summary"]
    out.print(
        f"{total['documents']} documents: {total['placed']} placed, {total['misplaced']} misplaced, "
        f"{total['unplaced']} unplaced, {total['outside']} outside"
    )
    for problem in shown["problems"]:
        out.print(f"  [problem] {problem}", markup=False)


@taxonomy_app.command("show")
def show(
    version: Annotated[int | None, typer.Option("--version", help="Default: the latest.")] = None,
    kb: KbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Show the categories, the documents in each and the gaps with the disk."""

    async def work(client: KbClient) -> dict[str, Any]:
        kb_id = (await open_kb(client, kb))["kb_id"]
        return await client.call("kb.taxonomy", {"kb": kb_id, "version": version})

    run(as_json, work, _render)


@taxonomy_app.command("validate")
def validate(kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """Validate the latest draft, after a question on the terminal. Needs a terminal."""

    async def work(client: KbClient) -> dict[str, Any]:
        if not plan_cli.interactive():
            raise TctError(
                ErrorCode.approval_required,
                "validating a taxonomy needs a person at a terminal",
                "Run `tct taxonomy validate` yourself in a terminal; it has no --yes flag.",
                {"reason": "person_needed"},
            )
        kb_id = (await open_kb(client, kb))["kb_id"]
        shown = await client.call("kb.taxonomy", {"kb": kb_id})
        if not shown["version"]:
            raise TctError(ErrorCode.invalid_argument, "there is no taxonomy to validate yet")
        _render(shown, stderr=True)
        console(stderr=True).print(
            "Validating also puts its policy in force: sure filings then run without asking you"
            " (the default policy sends nothing to the trash; `tct undo` puts a change back)."
        )
        if not typer.confirm("Validate this taxonomy?", default=False, err=True):
            raise TctError(ErrorCode.approval_required, "not validated", "It stays a draft.")
        return await client.call(
            "taxonomy.save",
            {
                "kb": kb_id,
                "version": shown["version"],
                "updated_at": shown["taxonomy"]["updated_at"],  # what was shown, nothing newer
                "status": "validated",
            },
        )

    run(
        as_json,
        work,
        lambda r: console().print(
            f"taxonomy v{r['version']} is {r['status']}"
            + (f"; policy v{r['policy']} in force" if r.get("policy") else "")
        ),
    )
