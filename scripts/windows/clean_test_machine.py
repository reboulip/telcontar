# /// script
# requires-python = ">=3.12"
# ///
"""Take every trace of the acceptance runs (G0 to G5) off a Windows PC, for a fresh start.

    uv run --no-project clean_test_machine.py            # lists what it would do, changes nothing
    uv run --no-project clean_test_machine.py --apply    # asks, then does it

Maintainer tool, standard library only: it knows the folders of the test books, which `tct
uninstall` must not. Runtime config files are copied to `telcontar-clean-backup-<date>` in the user
folder first; only telcontar's own entry leaves them. A test folder whose git copy holds changes or
commits that exist nowhere else is kept, unless `--force`. Bases outside the test folders are named,
never touched. The 1.x (its folder and its key) stays, unless `--with-1x`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

BEGIN, END = "# >>> telcontar (tct install) >>>", "# <<< telcontar <<<"
SKILLS = [
    f"tct-{name}"
    for name in (
        "analyse-document bundles capitalise check dialogue discover taxonomy ventilate".split()
    )
]
BOOKS = [f"g{n}" for n in range(6)]
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
MENU = [rf"Software\Classes\Directory\{where}shell\Telcontar" for where in ("", "Background\\")]
OPEN_APPS = {"claude.exe", "opencode.exe", "vibe.exe", "hermes.exe"}


class Plan:
    """What to do, in order: a line to show and the act behind it."""

    def __init__(self) -> None:
        self.acts: list[tuple[str, Callable[[], object]]] = []
        self.notes: list[str] = []

    def add(self, line: str, act: Callable[[], object]) -> None:
        self.acts.append((line, act))


def run(*args: str) -> str:
    done = subprocess.run(args, capture_output=True, text=True, errors="replace", check=False)
    return done.stdout


# -- files -----------------------------------------------------------------------------------


def long(path: Path) -> str:
    """node_modules and .venv go past 260 characters."""
    return "\\\\?\\" + str(path) if sys.platform == "win32" else str(path)


def remove(path: Path) -> None:
    def writable(function: Callable[..., Any], name: str, _error: BaseException) -> None:
        os.chmod(name, stat.S_IWRITE)  # git's object files are read-only
        function(name)

    if path.is_symlink() or path.is_junction():
        raise OSError("it is a link: remove it by hand")
    if path.is_dir():
        shutil.rmtree(long(path), onexc=writable)  # never follows a link inside
    else:
        path.unlink(missing_ok=True)


def unsaved(folder: Path) -> list[str]:
    """Git copies under a test folder with work that is nowhere else."""
    found = []
    for repo in {folder, *(p for p in folder.iterdir() if p.is_dir())}:
        if not (repo / ".git").exists():
            continue
        git = ("git", "-C", str(repo))
        if not shutil.which("git"):
            found.append(f"{repo}: git is not there to check it")
        elif changed := run(*git, "status", "--porcelain").splitlines():
            found.append(f"{repo}: {len(changed)} changed or new files, e.g. {changed[0].strip()}")
        elif ahead := run(*git, "log", "--branches", "--not", "--remotes", "--oneline"):
            found.append(f"{repo}: {len(ahead.splitlines())} commits not pushed")
        elif run(*git, "stash", "list"):
            found.append(f"{repo}: a git stash")
    return found


# -- runtime configs -------------------------------------------------------------------------


def without_entry(text: str, *, is_json: bool) -> str | None:
    """The config without telcontar's server, or ``None`` when it holds none."""
    if not is_json:
        start, stop = text.find(BEGIN), text.find(END)
        if start < 0 or stop < start:
            return None
        line = "\r\n" if "\r\n" in text else "\n"
        before, after = text[:start].rstrip("\r\n"), text[stop + len(END) :].lstrip("\r\n")
        return (before + line if before else "") + after
    data = json.loads(text)
    mcp = data.get("mcp")
    tables = [data.get("mcpServers"), data.get("servers"), mcp]
    tables.append(mcp.get("servers") if isinstance(mcp, dict) else None)
    projects = data.get("projects")  # Claude Code keeps servers per project too
    if isinstance(projects, dict):
        tables += [p.get("mcpServers") for p in projects.values() if isinstance(p, dict)]
    found = [t for t in tables if isinstance(t, dict) and "telcontar" in t]
    for table in found:
        del table["telcontar"]
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n" if found else None


def configs(home: Path, roaming: Path, local: Path) -> Iterator[Path]:
    yield home / ".claude.json"
    yield roaming / "Claude" / "claude_desktop_config.json"
    yield from local.glob("Claude-Data/claude_*/claude_desktop_config.json")
    yield from local.glob("Packages/Claude_*/LocalCache/Roaming/Claude/claude_desktop_config.json")
    yield home / ".config" / "opencode" / "opencode.json"
    yield roaming / "Code" / "User" / "mcp.json"
    yield home / ".vibe" / "config.toml"
    yield home / ".hermes" / "config.yaml"


def plan_configs(plan: Plan, home: Path, roaming: Path, local: Path) -> None:
    backups = home / f"telcontar-clean-backup-{time.strftime('%Y%m%d-%H%M%S')}"
    for index, path in enumerate(configs(home, roaming, local)):
        if not path.is_file():
            continue
        is_json = path.suffix == ".json"
        try:
            if without_entry(path.read_bytes().decode("utf-8"), is_json=is_json) is None:
                continue
        except (ValueError, AttributeError) as error:
            plan.notes.append(f"{path} was not understood ({error}): look at it by hand")
            continue

        def edit(path: Path = path, is_json: bool = is_json, index: int = index) -> None:
            raw = path.read_bytes()  # again: the runtime may have written it meanwhile
            new = without_entry(raw.decode("utf-8"), is_json=is_json)
            if new is None:
                return
            backups.mkdir(exist_ok=True)
            shutil.copy2(path, backups / f"{index}-{path.name}")
            temporary = path.with_name(path.name + ".clean-tmp")
            temporary.write_bytes(new.encode("utf-8"))
            os.replace(temporary, path)

        plan.add(f"take telcontar out of {path} (copy kept in {backups.name})", edit)


# -- Windows: registry, packages, credentials, processes ---------------------------------------


def registry() -> Any:
    if sys.platform != "win32":
        return None
    import winreg

    return winreg


def subkeys(reg: Any, hive: Any, path: str) -> list[str]:
    try:
        with reg.OpenKey(hive, path) as key:
            return [reg.EnumKey(key, n) for n in range(reg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def value(reg: Any, hive: Any, path: str, name: str) -> Any:
    try:
        with reg.OpenKey(hive, path) as key:
            return reg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def delete_tree(reg: Any, hive: Any, path: str) -> None:
    for name in subkeys(reg, hive, path):
        delete_tree(reg, hive, f"{path}\\{name}")
    reg.DeleteKey(hive, path)


def exists(reg: Any, hive: Any, path: str) -> bool:
    try:
        reg.OpenKey(hive, path).Close()
    except OSError:
        return False
    return True


def msiexec(code: str) -> None:
    done = subprocess.run(["msiexec", "/x", code, "/passive", "/norestart"], check=False)
    if done.returncode not in (0, 1605, 3010):  # 1605: gone already; 3010: a restart finishes it
        raise OSError(f"msiexec answered {done.returncode}")


def plan_packages(plan: Plan, reg: Any) -> None:
    for hive in (reg.HKEY_CURRENT_USER, reg.HKEY_LOCAL_MACHINE):
        for code in subkeys(reg, hive, UNINSTALL):
            name = str(value(reg, hive, f"{UNINSTALL}\\{code}", "DisplayName") or "")
            if name.lower().startswith("telcontar") and re.fullmatch(r"\{[0-9A-Fa-f-]{36}\}", code):
                plan.add(f"uninstall {name} {code}", lambda code=code: msiexec(code))


def plan_registry(plan: Plan, reg: Any, ours: Callable[[str], bool]) -> None:
    user = reg.HKEY_CURRENT_USER
    for path in [*MENU, r"Software\Telcontar"]:
        if exists(reg, user, path):  # the package may take it out itself, just before
            plan.add(
                f"remove HKCU\\{path}",
                lambda path=path: exists(reg, user, path) and delete_tree(reg, user, path),
            )
    for name in ("TCT_HOME", "TCT_IDLE_TIMEOUT", "TCT_TEST_MODELS"):
        if value(reg, user, "Environment", name) is not None:
            plan.add(f"remove the user variable {name}", lambda name=name: unset(reg, name))
    if any(ours(part) for part in str(value(reg, user, "Environment", "Path") or "").split(";")):
        plan.add("take the test folders out of the user PATH", lambda: clean_path(reg, ours))
    if exists(reg, reg.HKEY_LOCAL_MACHINE, r"Software\Policies\telcontar"):
        plan.notes.append(
            "HKLM\\Software\\Policies\\telcontar is still there. As an administrator: "
            'reg delete "HKLM\\Software\\Policies\\telcontar" /f'
        )


def unset(reg: Any, name: str) -> None:
    with reg.OpenKey(reg.HKEY_CURRENT_USER, "Environment", 0, reg.KEY_SET_VALUE) as key:
        reg.DeleteValue(key, name)


def clean_path(reg: Any, ours: Callable[[str], bool]) -> None:
    access = reg.KEY_READ | reg.KEY_SET_VALUE
    with reg.OpenKey(reg.HKEY_CURRENT_USER, "Environment", 0, access) as key:
        old, kind = reg.QueryValueEx(key, "Path")  # the kind too: %VARIABLES% must stay ones
        kept = ";".join(part for part in old.split(";") if not ours(part))
        reg.SetValueEx(key, "Path", 0, kind, kept)


def credentials(listing: str, *, with_1x: bool) -> list[str]:
    """The targets of telcontar in ``cmdkey /list``, whose words follow the Windows language."""
    found = []
    for target in re.findall(r"target=(\S+)", listing):
        service = target.rpartition("@")[2]  # keyring writes `service` or `user@service`
        if service.startswith("telcontar.provider.") or (with_1x and service == "telcontar"):
            found.append(target)
    return found


def forget(target: str) -> None:
    run("cmdkey", f"/delete:{target}")
    if target in credentials(run("cmdkey", "/list"), with_1x=True):
        raise OSError("cmdkey did not remove it")


def processes() -> list[dict[str, Any]]:
    query = "Get-CimInstance Win32_Process | Select-Object ProcessId,Name,ExecutablePath"
    text = run("powershell", "-NoProfile", "-Command", f"{query} | ConvertTo-Json -Compress")
    try:
        return list(json.loads(text))
    except ValueError:
        return []


# -- the whole -------------------------------------------------------------------------------


def make_plan(options: argparse.Namespace, environ: dict[str, str], reg: Any) -> Plan:
    home = Path(environ["USERPROFILE"])
    roaming, local = Path(environ["APPDATA"]), Path(environ["LOCALAPPDATA"])
    temporary, public = Path(environ["TEMP"]), Path(environ.get("PUBLIC", r"C:\Users\Public"))
    plan = Plan()
    data, program = local / "telcontar", local / "Programs" / "Telcontar"
    books = [home / name for name in BOOKS if name not in options.keep and (home / name).is_dir()]
    for folder in list(books):
        for why in unsaved(folder):
            plan.notes.append(why)
            if not options.force and folder in books:
                books.remove(folder)
                plan.notes.append(f"{folder} is kept because of that (--force removes it too)")
    roots = [*books, program]

    def ours(text: str) -> bool:
        path = Path(os.path.expandvars(text.strip().strip('"')))
        return bool(text.strip()) and any(path.is_relative_to(root) for root in roots)

    if reg is not None:
        for row in processes():
            if ours(row.get("ExecutablePath") or "") and row["ProcessId"] != os.getpid():
                pid = str(row["ProcessId"])
                line = f"stop {row['Name']} ({pid}), {row['ExecutablePath']}"
                plan.add(line, lambda pid=pid: run("taskkill", "/PID", pid, "/T", "/F"))
        plan_packages(plan, reg)  # first: it takes its own integrations out
    plan_configs(plan, home, roaming, local)
    for where in (".claude", ".config/opencode", ".hermes"):
        for name in SKILLS:
            if (skill := home / where / "skills" / name).is_dir():
                plan.add(f"remove the skill {skill}", lambda skill=skill: remove(skill))
    if reg is not None:
        plan_registry(plan, reg, ours)
        for target in credentials(run("cmdkey", "/list"), with_1x=options.with_1x):
            plan.add(f"remove the credential {target}", lambda target=target: forget(target))
    for base in outside_bases([data, *(b / "home" for b in books)], books):
        plan.notes.append(f"{base} is a base outside the test folders: its .tct folder stays")
    leftovers = [
        *books,
        data,
        program,
        *(temporary / n for n in ("g0-claude", "g0-opencode", "tct-poc6", "li-req.txt")),
        public / "probe_pipe.ps1",
        *([home / ".telcontar"] if options.with_1x else []),
    ]
    for path in leftovers:
        if path.exists():
            plan.add(f"remove {path}", lambda path=path: remove(path))
    policy = Path(environ.get("PROGRAMDATA", r"C:\ProgramData")) / "telcontar"
    if policy.exists():
        plan.notes.append(f"{policy} (a machine policy) is still there: remove it as administrator")
    for found in sorted((home / "Downloads").glob("*telcontar*")):
        plan.notes.append(f"{found} is a download: yours to sort")
    return plan


def outside_bases(homes: list[Path], books: list[Path]) -> list[str]:
    found: dict[str, None] = {}
    for info in (path for home in homes for path in home.glob("kbs/*/kb.json")):
        try:
            roots = json.loads(info.read_text(encoding="utf-8")).get("roots") or []
        except (OSError, ValueError, AttributeError):
            continue
        for root in roots:
            if (Path(root) / ".tct").is_dir() and not any(
                Path(root).is_relative_to(book) for book in books
            ):
                found[root] = None
    return list(found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clean a PC after the G0 to G5 acceptance runs.")
    parser.add_argument("--apply", action="store_true", help="do it, after one question")
    parser.add_argument("--keep", nargs="*", default=[], choices=BOOKS, help="test folders to keep")
    parser.add_argument("--with-1x", action="store_true", help="also the 1.x folder and its key")
    parser.add_argument("--force", action="store_true", help="also a git copy with unsaved work")
    options = parser.parse_args(argv)
    reg = registry()
    if reg is None:
        print("This script is for Windows.")
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a console that cannot write an accent
    plan = make_plan(options, dict(os.environ), reg)
    for line, _act in plan.acts:
        print("-", line)
    if not plan.acts:
        print("Nothing to clean.")
    for note in plan.notes:
        print("!", note)
    if not options.apply or not plan.acts:
        if plan.acts:
            print("\nNothing was changed. Run again with --apply to do it.")
        return 0
    running = {str(row["Name"]) for row in processes() if str(row["Name"]).lower() in OPEN_APPS}
    if running:  # they write their config again when they close
        print(f"\nClose these first, then run again: {', '.join(sorted(running))}")
        return 1
    if input("\nType yes to do all of this: ").strip().lower() != "yes":
        print("Nothing was changed.")
        return 1
    return carry_out(plan)


def carry_out(plan: Plan) -> int:
    """Each act on its own: one that fails does not stop the others. Run again to finish."""
    failed = 0
    for line, act in plan.acts:
        try:
            act()
            print("done  ", line)
        except (OSError, ValueError) as error:
            failed += 1
            print("FAILED", line, "->", error)
    print("\nAll clean." if not failed else f"\n{failed} left: read above, then run it again.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
