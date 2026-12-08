"""``tct models``: list, pull and verify the tier-0 model weights (ADR-14).

Like ``tct profile``, this command needs no base and no daemon: it reads the packaged manifest and
the local store under ``<TCT_HOME>/models``. Weights are never part of the package: ``pull``
downloads them (from Hugging Face or from ``[models] mirror``) and checks every file against the
pinned SHA-256.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

import typer

from telcontar.cli.app import JsonOpt, app, console, fail
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.inference import hardware, store
from telcontar.core.inference.manifest import ModelEntry, load_manifest
from telcontar.core.userconfig import load_user_config

models_app = typer.Typer(no_args_is_help=True, help="Manage the local (tier-0) models.")
app.add_typer(models_app, name="models")

KeysArg = Annotated[
    list[str] | None, typer.Argument(help="Model keys (default: every model of the manifest).")
]


def _chosen(keys: list[str] | None) -> list[ModelEntry]:
    manifest = load_manifest()
    wanted = keys or list(manifest)
    unknown = [key for key in wanted if key not in manifest]
    if unknown:
        raise TctError(
            ErrorCode.invalid_argument,
            f"unknown model: {', '.join(unknown)}",
            f"The models of this version are: {', '.join(manifest)}.",
        )
    return [manifest[key] for key in wanted]


def _row(home: TctHome, entry: ModelEntry) -> dict[str, Any]:
    return {
        "key": entry.key,
        "tasks": entry.tasks,
        "licence": entry.licence,
        "publisher": entry.publisher,
        "base_model": entry.base_model,
        "base_publisher": entry.base_publisher,
        "chinese_origin": entry.chinese_origin,
        "size_mb": entry.size_mb,
        "ram_mb": entry.ram_mb,
        "docs_per_s": entry.docs_per_s,
        "producer": entry.producer,
        "installed": store.installed(home, entry),
    }


def _emit(as_json: bool, data: Any) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


@models_app.command("list")
def list_models(as_json: JsonOpt = False) -> None:
    """The models of this version: licence, origin, size and whether they are installed."""
    home = TctHome.from_env()
    rows = [_row(home, entry) for entry in load_manifest().values()]
    if as_json:
        return _emit(True, {"models": rows, "missing_extras": store.extras_missing()})
    out = console()
    for row in rows:
        state = "installed" if row["installed"] else "not installed"
        out.print(f"{row['key']}  [{state}]  {row['size_mb']} MB", markup=False)
        out.print(
            f"  tasks: {', '.join(row['tasks'])}; licence {row['licence']}; "
            f"{row['publisher']} (base: {row['base_model']}, {row['base_publisher']})",
            markup=False,
        )
    if missing := store.extras_missing():
        out.print(f"the local extra is not installed (missing: {', '.join(missing)})", markup=False)


@models_app.command("pull")
def pull(
    keys: KeysArg = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would be downloaded.")
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Download the weights that are missing and check their SHA-256."""
    home = TctHome.from_env()
    try:
        entries = _chosen(keys)
        mirror = load_user_config(home).models.mirror
        facts = hardware.detect(home.models_dir)
        plan = [
            {
                **_row(home, e),
                "download_mb": round(
                    sum(f.size for f in e.files if f.path in store.missing_files(home, e)) / 1e6, 1
                ),
            }
            for e in entries
        ]
        if not dry_run:
            for entry in entries:
                store.pull(
                    home,
                    entry,
                    mirror,
                    None if as_json else (lambda line: console().print(line, markup=False)),
                )
    except TctError as exc:
        fail(exc, as_json)
    data: dict[str, Any] = {
        "dry_run": dry_run,
        "source": mirror or store.DEFAULT_SOURCE,
        "hardware": {
            "ram_mb": facts.ram_mb,
            "avx2": facts.avx2,
            "disk_free_mb": facts.disk_free_mb,
            "gpu": facts.gpu,
        },
        "models": [{**row, "installed": row["installed"] or not dry_run} for row in plan],
    }
    if as_json:
        return _emit(True, data)
    out = console()
    for row in data["models"]:
        out.print(
            f"{row['key']}: {'would download' if dry_run else 'ready'} "
            f"{row['download_mb']} MB; licence {row['licence']}; {row['publisher']}; "
            f"base {row['base_model']} ({row['base_publisher']})",
            markup=False,
        )
    ram = facts.ram_mb
    if ram is not None and ram < 2 * max(e.ram_mb for e in entries):
        out.print(f"warning: {ram} MB of RAM is low for these models", markup=False)


@models_app.command("verify")
def verify(keys: KeysArg = None, as_json: JsonOpt = False) -> None:
    """Re-hash the installed files. Exit 1 when one is missing or differs from the pinned bytes."""
    home = TctHome.from_env()
    try:
        entries = _chosen(keys)
    except TctError as exc:
        fail(exc, as_json)
    results = {
        entry.key: [
            {"path": path, "problem": problem} for path, problem in store.verify(home, entry)
        ]
        for entry in entries
    }
    bad = any(results.values())
    if as_json:
        _emit(True, {"ok": not bad, "models": results})
    else:
        out = console()
        for key, problems in results.items():
            out.print(f"{key}: {'ok' if not problems else 'PROBLEM'}", markup=False)
            for item in problems:
                out.print(f"  {item['path']}: {item['problem']}", markup=False)
    if bad:
        raise typer.Exit(1)
