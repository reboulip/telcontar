"""Install telcontar into a runtime: the MCP entry, the skills, a backup and a manifest.

Every change is listed first (``plan``) and written second (``install``). The manifest
(``TCT_HOME/install/manifest.json``) records, per runtime, what was written and the hash of the
file afterwards, so ``uninstall`` can undo exactly that and refuse to touch a file the user
edited since. A second install changes nothing. Nothing is ever overwritten silently: an existing
skill file that differs is left alone and reported; one that is identical is recorded as ours.
"""

from __future__ import annotations

import hashlib
import json
import sys
import os
import shutil
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from telcontar.core.home import ENV_VAR, TctHome, ensure_private_dir
from telcontar.install.runtimes import RUNTIMES, SERVER_NAME, InstallEnv, Runtime

BEGIN = "# >>> telcontar (tct install) >>>"
END = "# <<< telcontar <<<"
SKILLS_SOURCE = Path(__file__).parents[1] / "plugin" / "skills"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Result:
    runtime: str
    changes: list[str] = field(default_factory=list)
    """What was (or, in a plan, would be) written, one line each."""
    notes: list[str] = field(default_factory=list)
    """What was left alone and why, and what the user can do instead."""
    snippet: str | None = None
    """An entry to paste by hand when the file could not be edited safely."""
    deny: list[str] = field(default_factory=list)

    @property
    def unchanged(self) -> bool:
        return not self.changes


def manifest_path(home: TctHome) -> Path:
    return home.root / "install" / "manifest.json"


def read_manifest(home: TctHome) -> dict[str, Any]:
    try:
        data = json.loads(manifest_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_atomic(path: Path, data: bytes) -> None:
    """Replace ``path`` with ``data`` through a temporary file. Follows a symlink (a dotfile
    manager's link keeps working) and keeps the file's permissions (``~/.claude.json`` is 0600)."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tct-tmp")
    tmp.write_bytes(
        data
    )  # shortcut: a failed write leaves `.tct-tmp` (no delete outside uninstall)
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


def _quoted(command: str) -> str:
    """A string that is valid in TOML and in YAML: a Windows path has backslashes and a colon."""
    return json.dumps(command)


def entry_text(runtime: Runtime, command: str) -> str:
    """The server entry as the runtime's file would hold it (for a plan, a snippet, a block)."""
    if runtime.fmt == "toml_vibe":
        return (
            f'{BEGIN}\n[[mcp_servers]]\nname = "{SERVER_NAME}"\ntransport = "stdio"\n'
            f'command = {_quoted(command)}\nargs = ["mcp"]\n{END}\n'
        )
    if runtime.fmt == "yaml_hermes":
        shown = _quoted(command) if any(c in command for c in ' :\\#"') else command
        return (
            f"{BEGIN}\nmcp_servers:\n  {SERVER_NAME}:\n    command: {shown}\n"
            f"    args: [mcp]\n{END}\n"
        )
    assert runtime.entry is not None
    nested: dict[str, Any] = {SERVER_NAME: runtime.entry(command)}
    for key in reversed(runtime.container):
        nested = {key: nested}
    return json.dumps(nested, indent=2)


def _json_edit(
    runtime: Runtime, raw: str, command: str, home: str | None = None
) -> tuple[str | None, str]:
    """The new file text, or ``None`` and the reason it cannot be edited safely."""
    assert runtime.entry is not None
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return None, "it is not plain JSON (comments?), so it was not edited"
    if not isinstance(data, dict):
        return None, "it is not a JSON object"
    container, build = runtime.shape(data)
    node = data
    for key in container:
        child = node.setdefault(key, {})
        if not isinstance(child, dict):
            return None, f"{key!r} is not an object"
        node = child
    entry = build(command)
    if home is not None:
        entry[runtime.env_key] = {ENV_VAR: home}
    if node.get(SERVER_NAME) == entry:
        return raw, ""
    node[SERVER_NAME] = entry
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n", ""


def _text_edit(
    runtime: Runtime, raw: str, command: str, home: str | None = None
) -> tuple[str | None, str]:
    # shortcut: a TOML/YAML entry does not carry TCT_HOME; add it when such a runtime needs it
    if BEGIN in raw:
        return (raw, "") if END in raw else (None, "a telcontar block is cut short")
    if runtime.fmt == "yaml_hermes" and any(
        line.lstrip("\"'").startswith("mcp_servers") and not line.startswith((" ", "#"))
        for line in raw.splitlines()
    ):
        return None, "it already has an mcp_servers section (YAML is not edited)"
    if raw and not raw.endswith("\n"):
        raw += "\n"
    new = raw + ("\n" if raw else "") + entry_text(runtime, command)
    try:
        if runtime.fmt == "toml_vibe":
            tomllib.loads(new)
        else:
            yaml.safe_load(new)
    except (tomllib.TOMLDecodeError, yaml.YAMLError):
        return None, "adding the entry would make the file invalid (an mcp_servers value exists?)"
    return new, ""


def _skills(runtime: Runtime, env: InstallEnv) -> list[tuple[Path, bytes]]:
    if runtime.skills is None or not SKILLS_SOURCE.is_dir():
        return []
    target = runtime.skills(env)
    return [
        (target / folder.name / "SKILL.md", (folder / "SKILL.md").read_bytes())
        for folder in sorted(SKILLS_SOURCE.iterdir())
        if (folder / "SKILL.md").is_file()
    ]


def install(
    runtime_id: str,
    home: TctHome,
    env: InstallEnv,
    *,
    command: str = "tct",
    dry_run: bool = False,
) -> Result:
    """Write the entry and the skills for one runtime (or only describe it with ``dry_run``)."""
    runtime = RUNTIMES[runtime_id]
    result = Result(runtime_id, deny=list(runtime.deny))
    manifest = read_manifest(home)
    record: dict[str, Any] = manifest.get(runtime_id, {})
    config = runtime.config(env)
    try:
        raw = config.read_bytes().decode("utf-8") if config.exists() else ""
    except (OSError, UnicodeDecodeError):
        result.notes.append(f"{config} could not be read as UTF-8 text: left alone")
        result.snippet = entry_text(runtime, command)
        return result
    edit = _json_edit if runtime.fmt == "json" else _text_edit
    new, why = edit(runtime, raw, command, env.tct_home)
    if new is None:
        result.snippet = entry_text(runtime, command)
        result.notes.append(f"{config} left alone: {why}. Add the entry below by hand.")
    elif new != raw:
        result.changes.append(f"write the {SERVER_NAME} server entry in {config}")
        if not dry_run:
            backup = None
            first = record.get("config") != str(config)  # a later install keeps the first backup
            if config.exists() and first:
                stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
                backup = home.root / "install" / "backups" / f"{runtime_id}-{stamp}.bak"
                ensure_private_dir(backup.parent)
                shutil.copy2(config, backup)
            write_atomic(config, new.encode("utf-8"))
            if record.get("config") == str(config):
                # installed before: the first backup (or the created flag) still tells what the
                # file was before telcontar, so only the hash after our write moves on
                record["after"] = sha(new.encode("utf-8"))
            else:
                record.update(
                    config=str(config),
                    backup=str(backup) if backup else None,
                    created=backup is None,
                    after=sha(new.encode("utf-8")),
                    fmt=runtime.fmt,
                )
    adopted = False
    if new is not None and new == raw and record.get("config") != str(config) and not dry_run:
        # The very entry is there, from an earlier install whose record is gone: ours now, so that
        # uninstall takes it out. No backup and not "created": only the entry goes.
        record.update(
            config=str(config), backup=None, created=False, after=sha(raw.encode()), fmt=runtime.fmt
        )
        adopted = True
    skills = record.setdefault("skills", {})
    for path, payload in _skills(runtime, env):
        if path.exists():
            current = path.read_bytes()
            if current == payload:
                # Already there, byte for byte (an earlier install whose record is gone): ours
                # now, so that uninstall removes it (found by the G5 run on the x86 PC).
                if not dry_run and skills.get(str(path)) != sha(current):
                    skills[str(path)] = sha(current)
                    adopted = True
                continue
            if skills.get(str(path)) != sha(current):
                result.notes.append(f"{path} exists and differs: left alone")
                continue
            result.changes.append(f"update the skill {path}")  # ours, unedited: a newer version
            if not dry_run:
                write_atomic(path, payload)
                skills[str(path)] = sha(payload)
            continue
        result.changes.append(f"copy the skill to {path}")
        if not dry_run:
            write_atomic(path, payload)
            skills[str(path)] = sha(payload)
    if not dry_run and (result.changes or adopted or runtime_id in manifest):
        manifest[runtime_id] = record
        write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return result


def refresh_skills(home: TctHome) -> list[str]:
    """After an update: the skills telcontar put in place and nobody edited since become those of
    this version, and a new skill joins them. The runtimes' config files are not touched. The
    daemon calls it at its start; returns the files written.

    shortcut: a skill this version no longer has stays (no delete outside uninstall)."""
    manifest = read_manifest(home)
    written = []
    for record in _runtimes(manifest).values():
        skills = record.get("skills") or {}
        if not skills or not SKILLS_SOURCE.is_dir():
            continue
        target = Path(next(iter(skills))).parents[1]
        for source in sorted(SKILLS_SOURCE.glob("*/SKILL.md")):
            path, payload = target / source.parent.name / "SKILL.md", source.read_bytes()
            known = skills.get(str(path))
            if path.exists():
                current = sha(path.read_bytes())
                if known != current or current == sha(payload):
                    continue  # the user's own, or already this version's
            elif known is not None:
                continue  # the user removed it
            write_atomic(path, payload)
            skills[str(path)] = sha(payload)
            written.append(str(path))
    if written:
        write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return written


def detect(env: InstallEnv) -> dict[str, bool]:
    return {rid: runtime.detected(env) for rid, runtime in RUNTIMES.items()}


def installed(home: TctHome) -> dict[str, dict[str, Any]]:
    return _runtimes(read_manifest(home))


def _runtimes(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {  # the manifest also holds the setup wizard's record
        rid: data for rid, data in manifest.items() if rid in RUNTIMES and isinstance(data, dict)
    }


__all__ = ["Result", "detect", "install", "installed", "refresh_skills"]


def tct_program() -> str:
    """The ``tct`` a runtime or Explorer starts, with its full path where one is found. The daemon
    runs as ``python -m telcontar``: its PATH may lack ``tct``, which is then beside its Python."""
    if getattr(sys, "frozen", False):
        return sys.executable
    beside = str(Path(sys.executable).parent)
    found = shutil.which("tct") or shutil.which("tct", path=beside)
    return os.path.abspath(found) if found else "tct"
