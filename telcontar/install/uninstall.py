"""Take telcontar back out of a runtime: remove exactly what ``manage.install`` wrote (and the
Explorer menu ``explorer.install`` wrote, and what ``tct setup`` recorded).

This is the second module of the package allowed to delete (with ``core/repository/purge.py``):
it removes telcontar's own files (a skill it copied, a config file it created, model files the
setup wizard downloaded), never a user document. A config file the user edited since the install is not restored from the backup: only
telcontar's entry is taken out of it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from telcontar.core.home import TctHome
from telcontar.core.inference import store
from telcontar.core.inference.manifest import load_manifest
from telcontar.core.userconfig import update_user_config
from telcontar.install import explorer
from telcontar.install.manage import (
    BEGIN,
    END,
    SKILLS_SOURCE,
    Result,
    read_manifest,
    sha,
    write_atomic,
    manifest_path,
)
from telcontar.install.runtimes import RUNTIMES, SERVER_NAME, InstallEnv


def _drop_block(raw: str) -> str:
    start = raw.find(BEGIN)
    stop = raw.find(END)
    if start < 0 or stop < start:
        return raw
    return (raw[:start].rstrip("\n") + "\n" + raw[stop + len(END) :].lstrip("\n")).lstrip("\n")


def _drop_json_entry(raw: str, containers: tuple[tuple[str, ...], ...]) -> tuple[str, bool]:
    """The text without telcontar's entry, and whether one was found. The entry may sit in the
    older shape's place, or where the user moved it."""
    data = json.loads(raw)
    found = False
    for container in containers:
        node: Any = data
        for key in container:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict) and SERVER_NAME in node:
            del node[SERVER_NAME]
            found = True
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n" if found else raw), found


def uninstall(runtime_id: str, home: TctHome, env: InstallEnv) -> Result:
    result = Result(runtime_id)
    manifest = read_manifest(home)
    record: dict[str, Any] | None = manifest.get(runtime_id)
    if not record:
        result.notes.append("nothing recorded: telcontar was not installed here by tct")
        return result
    runtime = RUNTIMES[runtime_id]
    # The manifest is a file on disk: nothing it names is trusted. Only the paths this runtime
    # uses on this machine, and backups under our own folder, are ever touched.
    if record.get("config") == str(runtime.config(env)) and isinstance(record.get("after"), str):
        config = runtime.config(env)
        current = config.read_bytes() if config.exists() else None
        backup = Path(str(record["backup"])) if record.get("backup") else None
        if backup is not None and not backup.resolve().is_relative_to(
            (home.root / "install" / "backups").resolve()
        ):
            backup = None
        if current is None:
            result.notes.append(f"{config} is gone already")
        elif sha(current) == record["after"] and backup is not None and backup.exists():
            write_atomic(config, backup.read_bytes())
            result.changes.append(f"restore {config} from its backup")
        elif sha(current) == record["after"] and record.get("created") is True:
            config.unlink()
            result.changes.append(f"remove {config}, which tct created")
        else:
            try:
                raw = current.decode("utf-8")
                if record.get("fmt") == "json":
                    new, found = _drop_json_entry(raw, runtime.containers())
                else:
                    new = _drop_block(raw)
                    found = new != raw
                if found:
                    write_atomic(config, new.encode("utf-8"))
                    result.changes.append(f"remove the {SERVER_NAME} entry from {config}")
                else:
                    result.notes.append(f"{config} changed and holds no {SERVER_NAME} entry")
            except (ValueError, KeyError, TypeError, AttributeError):
                result.notes.append(f"{config} changed and the entry was not found: left alone")
    elif record.get("config"):
        result.notes.append("the recorded config path is not this runtime's: left alone")
    allowed = set()
    if runtime.skills is not None and SKILLS_SOURCE.is_dir():
        allowed = {runtime.skills(env) / d.name / "SKILL.md" for d in SKILLS_SOURCE.iterdir()}
    skills = record.get("skills")
    for name, digest in (skills if isinstance(skills, dict) else {}).items():
        path = Path(name)
        if path not in allowed:
            result.notes.append(f"{path} is not a telcontar skill of this runtime: left alone")
            continue
        if not path.exists():
            continue
        if sha(path.read_bytes()) != digest:
            result.notes.append(f"{path} was edited: left alone")
            continue
        path.unlink()
        result.changes.append(f"remove the skill {path}")
        if not any(path.parent.iterdir()):
            path.parent.rmdir()
    del manifest[runtime_id]
    write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return result


def uninstall_setup(home: TctHome) -> Result:
    """Take out what ``tct setup`` recorded: its config keys, its keyring entries, the model
    files it downloaded. A base it created is left in place: it holds the user's documents."""
    result = Result("setup")
    manifest = read_manifest(home)
    record = manifest.get("setup")
    if not isinstance(record, dict) or not any(record.get(k) for k in record):
        result.notes.append("nothing recorded: tct setup changed nothing here")
        return result
    for name in record.get("config", []):
        *tables, leaf = str(name).split(".")
        change: dict[str, Any] = {leaf: None}
        for table in reversed(tables):
            change = {table: change}
        update_user_config(home, change)
        result.changes.append(f"remove {name} from {home.config_file}")
    from telcontar.agent import providers  # the keyring goes through the runtime's own seam

    keys = providers.make_keystore()
    for provider in record.get("keyring", []):
        if keys.delete(str(provider)):
            result.changes.append(f"remove the key of provider {provider} from the OS keyring")
    models = load_manifest()
    for key in record.get("models", []):
        entry = models.get(str(key))
        if entry is None:
            continue
        for file in entry.files:  # only the pinned files, inside the model's own folder
            path = store.file_path(home, entry, file)
            if path.is_file() and path.resolve().is_relative_to(home.models_dir.resolve()):
                path.unlink()
        result.changes.append(f"remove the files of {key} from {store.model_dir(home, entry)}")
    for root in record.get("bases", []):
        result.notes.append(f"{root}: the base stays, with your documents and its .tct folder")
    del manifest["setup"]
    write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return result


def uninstall_explorer(home: TctHome) -> Result:
    """Take the right-click menu out. A ``Telcontar`` key goes only while it holds exactly what
    ``tct install explorer`` recorded. The manifest is untrusted: only the menu's two root keys
    are ever removed, whatever key it names."""
    result = Result(explorer.TARGET)
    manifest = read_manifest(home)
    record = manifest.get(explorer.TARGET)
    keys = record.get("keys") if isinstance(record, dict) else None
    if not isinstance(keys, dict) or not keys:
        result.notes.append("nothing recorded: the right-click menu was not installed by tct")
        return result
    found = explorer.registry()
    for key in keys:
        if not any(explorer.under(key, root) for root in explorer.ROOTS):
            result.notes.append(f"HKCU\\{key} is not a key of the menu: left alone")
    for root in explorer.ROOTS:
        mine = {k: v for k, v in keys.items() if explorer.under(k, root)}
        if not mine:
            continue
        current = explorer.tree(found, root)
        if not current:
            result.notes.append(f"HKCU\\{root} is gone already")
        elif current == mine:
            found.delete_tree(explorer.HIVE, root)
            result.changes.append(f"remove HKCU\\{root}")
        else:
            result.notes.append(f"HKCU\\{root} was edited since the install: left alone")
    del manifest[explorer.TARGET]
    write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return result
