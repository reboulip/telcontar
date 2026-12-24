"""``tct install explorer``: the right-click menu of Windows Explorer, option A (Q-18).

Classic verbs under HKCU (no admin; Windows 11 shows them under "Show more options"), on a folder
and on a folder's background: a "Telcontar" submenu (with the icon of tct.exe) with four actions,
each a command line ``"<tct>" explorer <action> "%V"`` (the hidden ``tct explorer``). Explorer
starts the program itself, never through ``cmd.exe``: a folder name with ``&`` or ``%`` stays one
argument.

The rules of a runtime install (``manage.py``) hold: every key is listed before it is written, the
manifest records what was written (``manifest["explorer"]``), a second install changes nothing,
and a ``Telcontar`` key the manifest does not record belongs to someone else: it is left alone.
The labels follow the configured language at install time (the operating system's when none is
configured); a reinstall updates them.
"""

from __future__ import annotations

import json
import locale
import os
import sys
from pathlib import Path, PureWindowsPath

from telcontar.core import winregistry
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.userconfig import load_user_config
from telcontar.install.manage import Result, manifest_path, read_manifest, write_atomic

TARGET = "explorer"
HIVE: winregistry.Hive = "HKCU"
ROOTS = (
    r"Software\Classes\Directory\shell\Telcontar",
    r"Software\Classes\Directory\Background\shell\Telcontar",
)
ACTIONS = ("open", "discover", "ventilate", "agent")
LABELS = {
    "en": ("Open dashboard", "Discover this folder", "Ventilate new files", "Open in my agent"),
    "fr": (
        "Ouvrir le tableau de bord",
        "Découvrir ce dossier",
        "Classer les nouveaux fichiers",
        "Ouvrir dans mon agent",
    ),
    "de": (
        "Übersicht öffnen",
        "Diesen Ordner erkunden",
        "Neue Dateien ablegen",
        "In meinem Agenten öffnen",
    ),
}
Tree = dict[str, dict[str, winregistry.Value]]


def registry() -> winregistry.Registry:
    found = winregistry.make_registry()
    if found is None:
        raise TctError(
            ErrorCode.not_supported,
            "the right-click menu exists only in Windows Explorer",
            "Run `tct install explorer` on Windows.",
        )
    return found


def os_language() -> str:
    """The two-letter language of the operating system's interface ("" when unknown)."""
    if sys.platform == "win32":
        import ctypes

        code = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
    else:
        code = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    return code[:2].lower()


def keys(command: str, language: str) -> Tree:
    """Every key of the menu with its values, for both roots."""
    labels = dict(zip(ACTIONS, LABELS.get(language, LABELS["en"]), strict=True))
    wanted: Tree = {}
    for root in ROOTS:
        wanted[root] = {"MUIVerb": "Telcontar", "SubCommands": "", "Icon": f'"{command}",0'}
        for number, action in enumerate(ACTIONS, 1):
            verb = f"{root}\\shell\\{number:02d}-{action}"
            wanted[verb] = {"MUIVerb": labels[action]}
            wanted[f"{verb}\\command"] = {"": f'"{command}" explorer {action} "%V"'}
    return wanted


def under(key: str, root: str) -> bool:
    return key == root or key.startswith(root + "\\")


def tree(found: winregistry.Registry, root: str) -> Tree:
    """The keys at and under ``root`` that hold values, with their values."""
    values = found.values(HIVE, root)
    result: Tree = {root: values} if values else {}
    for child in found.subkeys(HIVE, root):
        result |= tree(found, f"{root}\\{child}")
    return result


def folder_arg(raw: str) -> str:
    """The folder Explorer passed as ``"%V"``. For a drive root, ``"D:\\"`` reaches the program as
    ``D:"`` (the backslash escapes the quote)."""
    raw = raw.rstrip('"')
    return raw + "\\" if len(raw) == 2 and raw[1] == ":" else raw


def install(
    home: TctHome, *, command: str, language: str | None = None, dry_run: bool = False
) -> Result:
    """Write the menu's keys (or only list them with ``dry_run``). ``language``: the one the setup is
    about to save; else the configured one."""
    if not (Path(command).is_absolute() or PureWindowsPath(command).is_absolute()):
        # Explorer resolves a bare name against the clicked folder, where anyone can plant a tct.exe.
        raise TctError(
            ErrorCode.invalid_argument,
            f"the menu needs the full path of tct, not {command!r}",
            hint="pass --command with the full path, or put tct on PATH",
        )
    found = registry()
    wanted = keys(command, language or load_user_config(home).language or os_language())
    result = Result(TARGET)
    manifest = read_manifest(home)
    record = manifest.get(TARGET)
    recorded = record.get("keys") if isinstance(record, dict) else None
    written: Tree = {}
    for root in ROOTS:
        if not (isinstance(recorded, dict) and root in recorded) and tree(found, root):
            result.notes.append(f"HKCU\\{root} exists and was not written by tct: left alone")
            continue
        for key, values in wanted.items():
            if not under(key, root):
                continue
            written[key] = values
            if all(found.get(HIVE, key, name) == value for name, value in values.items()):
                continue
            shown = ", ".join(
                f"{name or '(Default)'}={value or '""'}" for name, value in values.items()
            )
            result.changes.append(f"write HKCU\\{key}: {shown}")
            if not dry_run:
                for name, value in values.items():
                    found.set(HIVE, key, name, value)
    if not dry_run and result.changes:
        manifest[TARGET] = {"keys": written, "command": command}
        write_atomic(manifest_path(home), json.dumps(manifest, indent=2).encode("utf-8"))
    return result


__all__ = ["ACTIONS", "LABELS", "ROOTS", "folder_arg", "install", "keys", "registry", "tree"]
