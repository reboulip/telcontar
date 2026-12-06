"""``tct migrate``: bring a folder organised by telcontar 1.x into 2.x.

It calls ``kb.migrate``, then scans (the file axis is reconciled by the scan, not by the
migration), then offers to copy the 1.x model settings and key to a 2.x provider entry. The key
copy is here, not in the core, because only the CLI and the agent may touch the keyring. It only
reads the 1.x entry and leaves it as it was.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

import typer

from telcontar.cli.app import JsonOpt, app, console, run
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome, legacy_1x_config_dir
from telcontar.core.safety.keystore import PROVIDER_ID, KeyStore
from telcontar.core.userconfig import load_user_config, update_user_config


def make_keystore() -> KeyStore:
    """The key store of this process. Tests replace this one function."""
    return KeyStore()


def provider_id(base_url: str) -> str:
    """A provider id from the host of the 1.x endpoint: ``azure``, ``mammouth`` or a name made of
    the host."""
    host = (urlparse(base_url).hostname or "").lower()
    for known in ("azure", "mammouth", "openai"):
        if known in host:
            return known
    name = "".join(ch if ch.isalnum() else "-" for ch in host).strip("-")[:62]
    return name if PROVIDER_ID.match(name) else "openai-compatible"


def read_1x_settings(directory: Path) -> dict[str, str]:
    """The ``KEY=value`` lines of the 1.x ``config.env`` (upper-case keys); empty if absent."""
    try:
        text = (directory / "config.env").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            found[key.strip().upper()] = value.strip()
    return found


def copy_model_key(
    home: TctHome, directory: Path, accept: Callable[[str], bool]
) -> dict[str, Any] | None:
    """Offer to copy the 1.x endpoint, model and key to ``[providers.<id>]``. ``None`` when 1.x had
    no endpoint. Otherwise ``{"provider", "copied", "reason"}``; nothing is copied without
    ``accept`` saying yes, over an existing 2.x entry, or when the 1.x key cannot be read."""
    settings = read_1x_settings(directory)
    base_url = settings.get("LLM_BASE_URL", "")
    if not base_url:
        return None
    pid = provider_id(base_url)
    outcome: dict[str, Any] = {"provider": pid, "copied": False, "reason": ""}
    providers = (load_user_config(home).model_extra or {}).get("providers")
    store = make_keystore()
    try:
        if isinstance(providers, dict) and pid in providers or store.has(pid):
            outcome["reason"] = "a 2.x entry for this provider already exists"
            return outcome
        secret = store.read_legacy_1x()
        if secret is None:
            outcome["reason"] = "no 1.x key found"
            return outcome
        if not accept(f"Copy the 1.x model settings and key to the 2.x provider '{pid}'?"):
            outcome["reason"] = "not confirmed"
            return outcome
        store.set(pid, secret)
    except TctError as exc:
        outcome["reason"] = exc.message
        return outcome
    entry = {
        "base_url": base_url,
        "model": settings.get("LLM_MODEL", ""),
        "api": "chat_completions",
    }
    if settings.get("LLM_API_VERSION"):
        entry["api_version"] = settings["LLM_API_VERSION"]
    update_user_config(home, {"providers": {pid: {k: v for k, v in entry.items() if v}}})
    outcome["copied"] = True
    return outcome


@app.command()
def migrate(
    directory: Annotated[Path, typer.Argument(help="The folder 1.x organised.")] = Path("."),
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show what would happen.")] = False,
    profile: Annotated[
        str | None, typer.Option(help="Built-in profile id (default: the one that fits best).")
    ] = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Copy the 1.x model key without asking.")
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Migrate the 1.x state (`.organizer/`) of a folder to a 2.x base. Nothing is deleted."""
    root = os.path.realpath(directory)

    async def work(client: KbClient) -> dict[str, Any]:
        result: dict[str, Any] = await client.call(
            "kb.migrate", {"path": root, "dry_run": dry_run, "profile": profile}
        )
        result["scan"] = None
        result["model_key"] = None
        if dry_run or result["status"] == "nothing_to_do":
            return result
        opened = await client.open_kb(root)
        started = await client.call("kb.scan", {"kb": opened["kb_id"]})
        status = await client.job_wait(started["job_id"])
        if status["state"] != "succeeded":
            error = status.get("error") or {}
            raise TctError(
                ErrorCode.internal,
                str(error.get("message") or f"the scan ended {status['state']}"),
                "The migration is done. Run `tct scan` to finish.",
            )
        result["scan"] = status["result"]["counts"]
        legacy_dir = legacy_1x_config_dir()
        if (
            as_json and not yes
        ):  # nobody can answer a prompt: say how to copy, only if 1.x had a key
            if read_1x_settings(legacy_dir).get("LLM_BASE_URL"):
                result["model_key"] = {"copied": False, "reason": "pass --yes to copy it"}
        else:
            accept = (lambda _: True) if yes else (lambda prompt: typer.confirm(prompt))
            result["model_key"] = copy_model_key(TctHome.from_env(), legacy_dir, accept)
        return result

    def render(result: dict[str, Any]) -> None:
        out = console()
        counts = result["counts"]
        head = {"preview": "would migrate", "nothing_to_do": "already migrated"}.get(
            result["status"], result["status"]
        )
        shown = ", ".join(f"{n} {name.replace('_', ' ')}" for name, n in counts.items() if n)
        out.print(f"{head}: {shown or 'nothing'} (profile {result['profile']})", markup=False)
        for problem in result["problems"]:
            out.print(f"  problem: {problem}", markup=False)
        if result["quarantine_moves"]:
            out.print(
                f"  {len(result['quarantine_moves'])} files in _quarantine/ will be proposed for the "
                "trash once plans exist (not moved now).",
                markup=False,
            )
        if result["renamed_to"]:
            out.print(f"  the 1.x folder is now {result['renamed_to']}", markup=False)
        if result["scan"]:
            scanned = ", ".join(f"{n} {name}" for name, n in result["scan"].items() if n)
            out.print(f"  scan: {scanned or 'no document'}", markup=False)
        key = result["model_key"]
        if key and key["copied"]:
            out.print(
                f"  copied the 1.x model settings and key to provider {key['provider']}",
                markup=False,
            )
        elif key and key["reason"]:
            out.print(f"  model key not copied: {key['reason']}", markup=False)

    run(as_json, work, render)
