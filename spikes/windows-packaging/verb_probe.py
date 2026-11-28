"""POC-7 probe, frozen with PyInstaller and run from INSIDE the MSIX package.

It does what ``tct install explorer`` and ``tct install <runtime>`` would do from
a packaged build: add a per-user Explorer verb and write config files. The
caller (install_check.ps1, outside the package) then looks at what is visible.

    tct-probe info | write | read | cleanup   [--out report.json]
    tct-probe clicked <folder>                (what the Explorer verb runs)
"""

import argparse
import ctypes
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

if sys.platform != "win32":
    sys.exit("verb_probe runs on Windows only")

import winreg

VERB_KEYS = (
    r"Software\Classes\Directory\shell\TelcontarPoc",
    r"Software\Classes\Directory\Background\shell\TelcontarPoc",
)
NO_PACKAGE = 15700  # APPMODEL_ERROR_NO_PACKAGE
INSUFFICIENT_BUFFER = 122


def package_full_name() -> str | None:
    """The identity Windows gave this process, or None outside a package."""
    kernel32 = ctypes.windll.kernel32
    length = ctypes.c_uint32(0)
    code = kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
    if code == NO_PACKAGE:
        return None
    if code != INSUFFICIENT_BUFFER:
        return f"error {code}"
    buffer = ctypes.create_unicode_buffer(length.value)
    code = kernel32.GetCurrentPackageFullName(ctypes.byref(length), buffer)
    return buffer.value if code == 0 else f"error {code}"


def paths() -> dict[str, Path]:
    appdata = Path(os.environ["APPDATA"])
    local = Path(os.environ["LOCALAPPDATA"])
    home = Path(os.environ["USERPROFILE"])
    return {
        "appdata_modify_existing": appdata / "TelcontarPocCfg" / "existing.json",
        "appdata_new_in_existing_dir": appdata / "TelcontarPocCfg" / "new-in-existing-dir.json",
        "appdata_new_dir": appdata / "TelcontarPocNew" / "new.json",
        "localappdata_new_dir": local / "TelcontarPocNew" / "new.json",
        "userprofile_new_dir": home / ".telcontar-poc" / "new.json",
    }


def attempt(action: Callable[[], object]) -> dict[str, object]:
    try:
        return {"ok": True, "value": action()}
    except OSError as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def add_verb(key: str) -> str:
    alias = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WindowsApps" / "tct-probe.exe"
    command = f'"{alias}" clicked "%V"'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
        winreg.SetValueEx(handle, "MUIVerb", 0, winreg.REG_SZ, "Telcontar POC")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\command") as handle:
        winreg.SetValueEx(handle, "", 0, winreg.REG_SZ, command)
    return command


def read_verb(key: str) -> str:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + r"\command") as handle:
        return winreg.QueryValueEx(handle, "")[0]


def delete_verb(key: str) -> None:
    for sub in (key + r"\command", key):
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)


def write_file(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"written_by": "package probe"}) + "\n", encoding="utf-8")
    return str(path)


def read_file(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def report(mode: str) -> dict[str, object]:
    data: dict[str, object] = {
        "mode": mode,
        "package_full_name": package_full_name(),
        "executable": sys.executable,
    }
    if mode == "write":
        data["verbs_written"] = {k: attempt(lambda k=k: add_verb(k)) for k in VERB_KEYS}
        data["files_written"] = {n: attempt(lambda p=p: write_file(p)) for n, p in paths().items()}
    if mode in ("write", "read"):
        data["verbs_seen_inside"] = {k: attempt(lambda k=k: read_verb(k)) for k in VERB_KEYS}
        data["files_seen_inside"] = {
            n: attempt(lambda p=p: read_file(p)) for n, p in paths().items()
        }
    if mode == "cleanup":
        data["verbs_deleted"] = {k: attempt(lambda k=k: delete_verb(k)) for k in VERB_KEYS}
        data["files_deleted"] = {n: attempt(lambda p=p: p.unlink()) for n, p in paths().items()}
    return data


def main() -> None:
    parser = argparse.ArgumentParser(prog="tct-probe")
    parser.add_argument("mode", choices=["info", "write", "read", "cleanup", "clicked"])
    parser.add_argument("folder", nargs="?")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    if args.mode == "clicked":
        line = f"verb clicked on: {args.folder} (package: {package_full_name()})"
        with open(Path(os.environ["USERPROFILE"]) / "telcontar-poc-clicked.txt", "a") as log:
            log.write(line + "\n")
        print(line)
        input("Press Enter to close.")
        return

    text = json.dumps(report(args.mode), indent=2)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
