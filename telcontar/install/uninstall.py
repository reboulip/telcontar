"""Take telcontar back out of a runtime: remove exactly what ``manage.install`` wrote.

This is the second module of the package allowed to delete (with ``core/repository/purge.py``):
it removes telcontar's own files (a skill it copied, a config file it created), never a user
document. A config file the user edited since the install is not restored from the backup: only
telcontar's entry is taken out of it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from telcontar.core.home import TctHome
from telcontar.install.manage import (
    BEGIN,
    END,
    Result,
    read_manifest,
    sha,
    write_atomic,
    manifest_path,
)
from telcontar.install.runtimes import RUNTIMES, SERVER_NAME


def _drop_block(raw: str) -> str:
    start = raw.find(BEGIN)
    stop = raw.find(END)
    if start < 0 or stop < start:
        return raw
    return (raw[:start].rstrip("\n") + "\n" + raw[stop + len(END) :].lstrip("\n")).lstrip("\n")


def _drop_json_entry(raw: str, container: tuple[str, ...]) -> str:
    data = json.loads(raw)
    node = data
    for key in container:
        node = node[key]
    node.pop(SERVER_NAME, None)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def uninstall(runtime_id: str, home: TctHome) -> Result:
    result = Result(runtime_id)
    manifest = read_manifest(home)
    record: dict[str, Any] | None = manifest.get(runtime_id)
    if not record:
        result.notes.append("nothing recorded: telcontar was not installed here by tct")
        return result
    if record.get("config"):
        config = Path(record["config"])
        current = config.read_bytes() if config.exists() else None
        backup = Path(record["backup"]) if record.get("backup") else None
        if current is None:
            result.notes.append(f"{config} is gone already")
        elif sha(current) == record["after"] and backup is not None and backup.exists():
            write_atomic(config, backup.read_bytes())
            result.changes.append(f"restore {config} from its backup")
        elif sha(current) == record["after"] and record.get("created"):
            config.unlink()
            result.changes.append(f"remove {config}, which tct created")
        else:
            try:
                raw = current.decode("utf-8")
                if record.get("fmt") == "json":
                    new = _drop_json_entry(raw, RUNTIMES[runtime_id].container)
                else:
                    new = _drop_block(raw)
                if new != raw:
                    write_atomic(config, new.encode("utf-8"))
                    result.changes.append(f"remove the {SERVER_NAME} entry from {config}")
            except (ValueError, KeyError, TypeError):
                result.notes.append(f"{config} changed and the entry was not found: left alone")
    for name, digest in record.get("skills", {}).items():
        path = Path(name)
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
