"""``tct setup``: set telcontar up step by step (AL5a, INT-06).

Language, AI runtimes, model access, local models, a first base, then a final check. It lists every
change it would make before it makes one: at a terminal it asks first (default no); with
``--answers`` (a silent install) the file is the agreement. ``tct uninstall setup`` takes it back.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import ValidationError

from telcontar.cli.app import JsonOpt, app, console, fail, make_client
from telcontar.cli.commands import plan
from telcontar.core import winregistry
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.profiles.loader import builtin_ids
from telcontar.core.repository.kbtoml import DEFAULT_PROFILE
from telcontar.core.userconfig import load_user_config
from telcontar.install import explorer
from telcontar.install.manage import installed, read_manifest, tct_program
from telcontar.install.runtimes import RUNTIMES, InstallEnv
from telcontar.install.setup import (
    Answers,
    Setup,
    Step,
    model_facts,
    provider_1x,
    read_answers,
    run,
)

PROFILES = builtin_ids()


def _key_from_env(answers: Answers) -> str | None:
    name = answers.provider.key_env if answers.provider else None
    if not name:
        return None
    key = os.environ.get(name, "").strip()
    if not key:
        raise TctError(
            ErrorCode.invalid_argument,
            f"the variable {name} named by key_env is not set",
            "Set it in the environment of `tct setup`.",
        )
    return key


def _ask(home: TctHome, env: InstallEnv) -> tuple[Answers, str | None]:
    """The questions of the wizard, at a terminal. A default adapts to this machine."""
    config, done = load_user_config(home), installed(home)
    out: dict[str, Any] = {
        "language": typer.prompt("Language (en, fr, de)", default=config.language or "en")
    }
    out["runtimes"] = [
        rid
        for rid, runtime in RUNTIMES.items()
        if runtime.detected(env)
        and rid not in done
        and typer.confirm(f"Connect telcontar to {runtime.label}?", default=True)
    ]
    if winregistry.make_registry() is not None and explorer.TARGET not in read_manifest(home):
        out["explorer"] = typer.confirm(
            "Add the Telcontar menu to the right-click of folders in Windows Explorer?",
            default=True,
        )
    key = None
    old = provider_1x(home)
    if old:
        console().print(f"telcontar 1.x used {old.model} at {old.base_url}", markup=False)
    if typer.confirm(
        "Use a model of your own for runs and the app's conversations (an OpenAI-compatible endpoint)?",
        default=config.runtime.provider is not None or old is not None,
    ):
        provider: dict[str, Any] = {
            "id": typer.prompt(
                "Provider name", default=config.runtime.provider or (old.id if old else "default")
            ),
            "base_url": typer.prompt(
                "Base URL (https, or http to localhost)", default=old.base_url if old else None
            ),
            "model": typer.prompt("Model", default=old.model if old else None),
        }
        if old and provider["base_url"] == old.base_url:
            provider["api_version"] = old.api_version
        kept = "take the one of 1.x" if old else "keep the stored one"
        key = typer.prompt(f"Key (hidden; empty: {kept})", default="", hide_input=True).strip()
        for side in ("input", "output"):
            price = typer.prompt(
                f"Your price per million {side} tokens, USD (empty: none)", default=""
            )
            try:
                provider[f"price_{side}_per_m"] = float(price) if price.strip() else None
            except ValueError:
                raise TctError(ErrorCode.invalid_argument, f"{price!r} is not a price") from None
        out["provider"] = provider
    lines, fits = model_facts(home)
    for line in lines:
        console().print(line, markup=False)
    out["models"] = [
        name
        for name, ok in fits.items()
        if typer.confirm(f"Download the local model {name}?", default=ok)
    ]
    base = typer.prompt("Folder of a first base (empty: none)", default="").strip()
    if base:
        out["base"] = base
        out["profile"] = typer.prompt(f"Profile ({', '.join(PROFILES)})", default=DEFAULT_PROFILE)
    try:
        return Answers.model_validate(out), key or None
    except ValidationError as exc:
        raise TctError(ErrorCode.invalid_argument, str(exc.errors()[0]["msg"])) from None


def _show(steps: list[Step], *, would: bool) -> None:
    out = console()
    for step in steps:
        for change in step.changes:
            out.print(f"{step.name}: {'would ' if would else ''}{change}", markup=False)
        for note in step.notes:
            out.print(f"{step.name}: {note}", markup=False)


async def _apply(setup: Setup) -> list[Step]:
    if setup.answers.base is None:
        return await run(setup, apply=True)
    async with make_client() as client:
        return await run(setup, apply=True, client=client)


@app.command()
def setup(
    answers: Annotated[
        Path | None,
        typer.Option(
            "--answers",
            help="An answer file (TOML) for a silent install: language, runtimes, explorer, provider "
            "(the key in the variable key_env), models, base, profile, check.",
        ),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="List the changes, make none.")
    ] = False,
    command: Annotated[
        str | None,
        typer.Option("--command", help="The program a runtime starts (default: this `tct`)."),
    ] = None,
    as_json: JsonOpt = False,
) -> None:
    """Set telcontar up: language, AI runtimes, model access, local models, a first base, a check."""

    home, env = TctHome.from_env(), InstallEnv.from_os()
    try:
        if answers is not None:
            chosen = read_answers(answers)
            if chosen.provider is None:  # an upgrade from 1.x keeps its model; the plan lists it
                chosen = chosen.model_copy(update={"provider": provider_1x(home)})
            key = _key_from_env(chosen)
        elif plan.interactive() and not as_json:
            chosen, key = _ask(home, env)
        else:
            raise TctError(
                ErrorCode.invalid_argument,
                "tct setup asks its questions at a terminal",
                "Run it at a terminal, or pass --answers file.toml.",
            )
        where = Path(chosen.base or "")
        if chosen.base and not where.is_absolute() and where.parts[:1] != ("~",):
            chosen = chosen.model_copy(update={"base": str(where.resolve())})
        program = command or tct_program()
        wizard = Setup(chosen, home, env, program, key)
        steps = asyncio.run(run(wizard, apply=False))
        changes = [change for step in steps for change in step.changes]
        if not as_json:
            _show(steps, would=True)
            if not changes:
                console().print("nothing to change", markup=False)
        if dry_run:
            if as_json:
                typer.echo(json.dumps({"plan": [asdict(s) for s in steps]}, indent=2))
            return
        if answers is None and changes and not typer.confirm("Make these changes?", default=False):
            raise TctError(
                ErrorCode.approval_required,
                "nothing was changed",
                "Run `tct setup` again when you are ready.",
                {"reason": "declined"},
            )
        done = asyncio.run(_apply(wizard))
    except TctError as exc:
        fail(exc, as_json)
    if as_json:
        typer.echo(
            json.dumps(
                {"plan": [asdict(s) for s in steps], "done": [asdict(s) for s in done]}, indent=2
            )
        )
        return
    _show([Step(s.name, [], s.notes) for s in done if s.name in ("base", "check")], would=False)
