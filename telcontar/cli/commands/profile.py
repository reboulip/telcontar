"""``tct profile convert``: turn a 1.x TOML profile into the 2.x Markdown format.

This command does not use a ``KbClient``: it reads one file and writes text. It needs no base,
no state and no daemon (the exception to "every command goes through a client", on purpose).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated

import typer

from telcontar.cli.app import JsonOpt, app, fail
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles import convert_toml, parse_document
from telcontar.core.repository.jsonl import write_atomic

profile_app = typer.Typer(no_args_is_help=True, help="Work with domain profiles.")
app.add_typer(profile_app, name="profile")


@profile_app.command("convert")
def convert(
    toml: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="A 1.x profile (profiles/*.toml).")
    ],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Write here (never overwrites).")
    ] = None,
    as_json: JsonOpt = False,
) -> None:
    """Convert a 1.x TOML profile to a Markdown profile (stdout, or --output)."""
    try:
        text = convert_toml(toml)
        if output is not None:
            if output.exists():
                raise TctError(
                    ErrorCode.path_exists,
                    f"{output} already exists",
                    "Choose another --output path; a profile is never overwritten.",
                )
            write_atomic(output, text.encode("utf-8"))
    except TctError as exc:
        fail(exc, as_json)
    doc = parse_document(text, toml.name)[0]
    if as_json:
        typer.echo(
            json.dumps(
                {"id": doc.id, "version": doc.version, "markdown": text},
                ensure_ascii=False,
                indent=2,
            )
        )
    elif output is not None:
        typer.echo(f"wrote {os.fspath(output)} (profile {doc.id})")
    else:
        typer.echo(text, nl=False)
