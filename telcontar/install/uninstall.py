"""Take telcontar back out of a runtime: remove exactly what ``manage.install`` wrote (and the
Explorer menu ``explorer.install`` wrote, and what ``tct setup`` recorded); ``uninstall_all`` does
every target, then the local data dir when asked (AM7).

This is the second module of the package allowed to delete (with ``core/repository/purge.py``):
it removes telcontar's own files (a skill it copied, a config file it created, model files the
setup wizard downloaded, the known entries of its data dir), never a user document. A config file
the user edited since the install is not restored from the backup: only telcontar's entry is taken
out of it.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome, legacy_1x_config_dir, user_home
from telcontar.core.inference import store
from telcontar.core.inference.manifest import load_manifest
from telcontar.core.locks import FileLock
from telcontar.core.userconfig import load_user_config, update_user_config
from telcontar.daemon.endpoint import resolve
from telcontar.install import explorer, folders
from telcontar.install.manage import (
    BEGIN,
    END,
    SKILLS_SOURCE,
    Result,
    installed,
    read_manifest,
    sha,
    write_atomic,
    manifest_path,
)
from telcontar.install.runtimes import RUNTIMES, SERVER_NAME, InstallEnv, Runtime

DATA_ENTRIES = ("config.toml", "config.toml.tmp", "kbs", "models", "daemon", "install", "updates")
"""Everything telcontar writes at the top of its data dir (``.tmp``: a write cut short).
``--remove-data`` removes these, then the folder only if nothing else is left in it."""
STOP_WAIT = 10.0
"""Seconds to wait for a stopped daemon to exit: ``daemon.stop`` answers before the process ends."""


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


def _drop_entry(raw: str, runtime: Runtime) -> tuple[str, bool]:
    """The config text without telcontar's entry, and whether one was found."""
    if runtime.fmt == "json":
        return _drop_json_entry(raw, runtime.containers())
    new = _drop_block(raw)
    return new, new != raw


def _clean_backup(backup: Path, runtime: Runtime) -> bool:
    """The backup holds no telcontar entry. One taken over an earlier install (whose record is
    gone) holds that install's entry: restoring it would put telcontar back (G5, ARM64 laptop)."""
    try:
        return not _drop_entry(backup.read_bytes().decode("utf-8"), runtime)[1]
    except (ValueError, KeyError, TypeError, AttributeError):
        return True  # not a text we understand: the user's own bytes, as they were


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
        elif (
            sha(current) == record["after"]
            and backup is not None
            and backup.exists()
            and _clean_backup(backup, runtime)
        ):
            write_atomic(config, backup.read_bytes())
            result.changes.append(f"restore {config} from its backup")
        elif sha(current) == record["after"] and record.get("created") is True:
            config.unlink()
            result.changes.append(f"remove {config}, which tct created")
        else:
            try:
                new, found = _drop_entry(current.decode("utf-8"), runtime)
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
    made = {
        str(n).removeprefix("providers.")
        for n in record.get("config", [])
        if str(n).startswith("providers.")
    }
    made |= {str(i) for i in record.get("keyring", [])}
    for name in record.get("config", []):
        if name == "runtime.provider" and load_user_config(home).runtime.provider not in made:
            result.notes.append(
                "runtime.provider is not one setup made, or changed since: left alone"
            )
            continue
        *tables, leaf = str(name).split(".")
        change: dict[str, Any] = {leaf: None}
        for table in reversed(tables):
            change = {table: change}
        update_user_config(home, change)
        result.changes.append(f"remove {name} from {home.config_file}")
    _delete_keys(record.get("keyring", []), result)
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
        elif all(mine.get(key) == values for key, values in current.items()):
            # nothing foreign in it: also the rest of a menu a failed removal cut short
            found.delete_tree(explorer.HIVE, root)
            result.changes.append(f"remove HKCU\\{root}")
        else:
            result.notes.append(f"HKCU\\{root} was edited since the install: left alone")
    del manifest[explorer.TARGET]
    write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return result


def _delete_keys(provider_ids: Iterable[object], result: Result) -> Result:
    """Remove telcontar's keyring entry of each provider. The 1.x entry is never named here, and
    the key store refuses it anyway."""
    from telcontar.agent import providers  # the keyring goes through the runtime's own seam

    keys = providers.make_keystore()
    for provider in provider_ids:
        try:
            if keys.delete(str(provider)):
                result.changes.append(f"remove the key of provider {provider} from the OS keyring")
        except TctError as exc:
            if exc.code != ErrorCode.keyring_unavailable:
                result.notes.append(f"provider {provider}: {exc.message}")
                continue
            result.notes.append(
                "the OS keyring is not available: if it holds entries named "
                "telcontar.provider.<id>, remove them by hand"
            )
            break
    return result


async def _send_stop(home: TctHome) -> int | None:
    """Ask the daemon of ``home`` to stop. Return its pid, ``None`` when none answered."""
    from telcontar.daemon.client import DaemonClient

    async with DaemonClient(home, autostart=False, client="cli") as client:
        try:
            info = await client.connect()
        except TctError:
            return None  # one that holds daemon.lock without answering shows in _daemon_gone
        await client.call("daemon.stop")
    return int(info["pid"])


def _daemon_gone(home: TctHome) -> bool:
    """No daemon of ``home`` is left. A daemon takes ``daemon.lock`` before it serves and keeps it
    until its process ends, so a free lock also means that none answers."""
    path = resolve(home).daemon_lock
    if not path.exists():
        return True
    lock = FileLock(path)
    try:
        if not lock.try_acquire():
            return False
    except OSError:
        return False
    lock.release()
    return True


def stop_daemon(home: TctHome, result: Result) -> bool:
    """Stop the daemon of ``home`` and wait for its process to end (``daemon.stop`` answers first).
    Return whether none is left."""
    from telcontar.daemon.spawn import pid_alive

    pid = None
    try:
        pid = asyncio.run(_send_stop(home))
        if pid is not None:
            result.changes.append("stop the daemon")
    except (TctError, OSError) as exc:
        result.notes.append(f"the daemon did not take the stop request: {exc}")
    deadline = time.monotonic() + STOP_WAIT
    # The process too: it frees the lock first, and Windows refuses to delete its open log file.
    while not _daemon_gone(home) or (pid is not None and pid_alive(pid)):
        if time.monotonic() >= deadline:
            result.notes.append(
                f"a daemon still runs after {STOP_WAIT:g} s: close your AI apps, run "
                "`tct daemon --stop`, then `tct uninstall --all` again"
            )
            return False
        time.sleep(0.1)
    if not result.changes:
        result.notes.append("no daemon was running")
    return True


def _remove_socket(home: TctHome, *, daemon_gone: bool) -> Result:
    """The fallback socket of this home (``/tmp/telcontar-<uid>/<digest>.sock``, POSIX), and the
    folder only when it is then empty: every home of the user shares it."""
    result = Result("socket")
    address = Path(resolve(home).address)
    if sys.platform == "win32" or address.is_relative_to(home.root):
        result.notes.append("none outside the data folder")  # a named pipe, or daemon/daemon.sock
        return result
    if not daemon_gone:
        result.notes.append(f"{address} stays: the daemon still uses it")
        return result
    if address.is_socket():
        address.unlink()
        result.changes.append(f"remove {address}")
    try:
        address.parent.rmdir()  # refused while another home's socket is in it
        result.changes.append(f"remove {address.parent}")
    except OSError:
        pass
    if not result.changes:
        result.notes.append(f"none left in {address.parent}")
    return result


def _data_refusal(root: Path) -> str | None:
    real = root.resolve()
    if user_home().resolve().is_relative_to(real):
        return "it is your home folder or holds it"
    if real.is_relative_to(legacy_1x_config_dir().resolve()):
        return "it is the telcontar 1.x folder"
    if ".tct" in real.parts or any((folder / ".tct").exists() for folder in (real, *real.parents)):
        return "it is inside a base, or is a base's .tct folder, or holds one"
    return None


def _remove_data(home: TctHome, *, remove: bool, blocked: str | None) -> Result:
    """The known entries of the data dir, then the folder only when nothing else is in it."""
    result = Result("data")
    root = home.root
    if not remove:
        result.notes.append(
            f"kept {root} (settings, base indexes, downloaded models): "
            "`tct uninstall --all --remove-data` removes it"
        )
        return result
    why = blocked or _data_refusal(root)
    if why:
        result.notes.append(f"{root} was not removed: {why}")
        return result
    if not root.exists():
        result.notes.append(f"{root} is gone already")
        return result
    for name in DATA_ENTRIES:
        path = root / name
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.is_symlink() or path.exists():
                path.unlink()  # a file, or a link (never followed)
            else:
                continue
        except OSError as exc:
            result.notes.append(f"{path} could not be removed: {exc}")
            continue
        result.changes.append(f"remove {path}")
    try:
        root.rmdir()  # refused while anything is left in it
        result.changes.append(f"remove {root}")
    except OSError:
        others = sorted(p.name for p in root.iterdir() if p.name not in DATA_ENTRIES)
        if others:
            result.notes.append(f"{root} stays: telcontar did not write {', '.join(others)}")
    return result


def _base_hints(home: TctHome) -> Result:
    """How to remove each known base's ``.tct`` by hand, from ``kbs/*/kb.json`` (no daemon
    needed). Nothing is deleted: a ``.tct`` folder sits beside the user's documents."""
    result = Result("bases")
    roots: dict[str, None] = {}
    for info in sorted(home.kbs_dir.glob("*/kb.json")):
        try:
            data = json.loads(info.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found = data.get("roots") if isinstance(data, dict) else None
        roots |= {r: None for r in found if isinstance(r, str)} if isinstance(found, list) else {}
    for root in roots:
        state = Path(root) / ".tct"
        if state.is_dir():
            result.notes.append(f"{root}: delete {state} by hand to remove its state")
    if not result.notes:
        result.notes.append("no base with a .tct folder found")
    return result


def uninstall_all(
    home: TctHome, env: InstallEnv, *, remove_data: bool, ask: bool = False
) -> list[Result]:
    """``tct uninstall --all`` (AM7): one result per target, in this order: the daemon, each
    installed runtime, the setup record, the Explorer menu, the permission in the protected folders
    (``ask``: somebody can answer Windows), the keyring, the fallback socket, the
    data dir (only with ``remove_data``) and the hints for the bases' ``.tct`` folders.

    Never touched: HKLM, ``%ProgramData%`` and the machine policy (an administrator's), the 1.x
    ``~/.telcontar`` folder and keyring entry, documents, ``.tct`` folders and their trash. A target
    that fails is reported and keeps the data dir, whose install record a second run needs."""
    failed: list[str] = []

    def guarded(target: str, action: Callable[..., Result], *args: Any) -> Result:
        try:
            return action(*args)
        except (TctError, OSError) as exc:
            failed.append(target)
            return Result(target, notes=[f"failed: {exc}"])

    daemon = Result("daemon")
    gone = stop_daemon(home, daemon)
    hints = _base_hints(home)  # read first: kbs/ may go with the data
    keyring = Result("keyring")
    record = read_manifest(home).get("setup")
    provider_ids = list(record.get("keyring", [])) if isinstance(record, dict) else []
    try:
        provider_ids += sorted(load_user_config(home).providers)
    except TctError as exc:
        keyring.notes.append(f"the providers of {home.config_file} were not read: {exc.message}")
    results = [daemon]
    results += [guarded(rid, uninstall, rid, home, env) for rid in installed(home)]
    results.append(guarded("setup", uninstall_setup, home))
    results.append(guarded(explorer.TARGET, uninstall_explorer, home))
    if folders.TARGET in read_manifest(home):
        results.append(guarded(folders.TARGET, folders.disallow, home, ask))
    results.append(guarded("keyring", _delete_keys, dict.fromkeys(provider_ids), keyring))
    if provider_ids and not remove_data:
        keyring.notes.append(
            "the providers stay in config.toml without their keys: enter a key again in Settings"
        )
    if not _daemon_gone(home):  # an AI app's `tct mcp` may have started it again meanwhile
        if gone:
            daemon.notes.append("a daemon started again during the uninstall (an AI app is open?)")
        gone = stop_daemon(home, daemon)
    else:
        gone = True
    blocked = None
    if not gone:
        blocked = "a daemon still runs and uses it"
    elif failed:
        blocked = (
            f"{', '.join(failed)} failed: run `tct uninstall --all` again, it needs this folder"
        )
    results.append(_remove_socket(home, daemon_gone=gone))
    results.append(_remove_data(home, remove=remove_data, blocked=blocked))
    results.append(hints)
    return results
