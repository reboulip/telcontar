"""``scripts/windows/clean_test_machine.py``: it removes what the test books made, and only that.
The file part runs anywhere; the registry part runs on Windows (CI), on keys of its own."""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "windows" / "clean_test_machine.py"


@pytest.fixture
def clean() -> ModuleType:
    spec = importlib.util.spec_from_file_location("clean_test_machine", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def options(**more: Any) -> argparse.Namespace:
    return argparse.Namespace(**{"keep": [], "with_1x": False, "force": False, **more})


@pytest.fixture
def pc(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "me"
    places = {
        "USERPROFILE": home,
        "APPDATA": home / "AppData" / "Roaming",
        "LOCALAPPDATA": home / "AppData" / "Local",
        "TEMP": home / "AppData" / "Local" / "Temp",
        "PUBLIC": tmp_path / "Public",
        "PROGRAMDATA": tmp_path / "ProgramData",
    }
    for place in places.values():
        place.mkdir(parents=True, exist_ok=True)
    return {name: str(place) for name, place in places.items()}


def test_only_what_the_books_made_goes(
    clean: ModuleType, pc: dict[str, str], tmp_path: Path
) -> None:
    home = Path(pc["USERPROFILE"])
    server = {"telcontar": {"command": "tct"}, "other": {"command": "x"}}
    claude = {
        "Projects": 1,
        "projects": {"C:/a": {"mcpServers": dict(server)}, "c:/a": {"note": "telcontar"}},
        "mcpServers": server,
    }
    write(home / ".claude.json", json.dumps(claude))
    desktop = write(
        Path(pc["LOCALAPPDATA"]) / "Claude-Data" / "claude_1" / "claude_desktop_config.json",
        json.dumps({"mcpServers": server, "accent": "é"}),
    )
    opencode = write(
        home / ".config" / "opencode" / "opencode.json", json.dumps({"mcp": {"servers": server}})
    )
    vibe = write(
        home / ".vibe" / "config.toml",
        f"a = 1\n\n{clean.BEGIN}\n[[mcp_servers]]\n{clean.END}\nb = 2\n",
    )
    vscode = write(Path(pc["APPDATA"]) / "Code" / "User" / "mcp.json", "{ // mine\n}")
    gone = [
        write(home / ".claude" / "skills" / "tct-check" / "SKILL.md", "old"),
        write(home / "g3" / "sirh-M" / "a.txt", "synthetic"),
        write(home / "g5" / "base" / ".tct" / "kb.toml", ""),
        write(Path(pc["LOCALAPPDATA"]) / "telcontar" / "config.toml", ""),
        write(Path(pc["PUBLIC"]) / "probe_pipe.ps1", ""),
    ]
    stays = [
        write(home / ".claude" / "skills" / "tct-mine" / "SKILL.md", "the user's own"),
        write(home / "g6" / "a.txt", "not a test book"),
        write(home / "g4" / "a.txt", "asked to keep"),
        write(home / ".telcontar" / "settings.toml", "1.x"),
        write(home / "Documents" / "real" / ".tct" / "kb.toml", ""),
    ]
    kb = {"roots": [str(home / "Documents" / "real"), str(home / "g5" / "base")]}
    write(Path(pc["LOCALAPPDATA"]) / "telcontar" / "kbs" / "K" / "kb.json", json.dumps(kb))

    plan = clean.make_plan(options(keep=["g4"]), pc, None)
    assert all(path.exists() for path in gone)  # a plan changes nothing
    notes = "\n".join(plan.notes)
    assert str(home / "Documents" / "real") in notes and str(vscode) in notes
    assert str(home / "g5" / "base") not in notes

    assert clean.carry_out(plan) == 0
    assert not any(path.exists() for path in gone) and all(path.exists() for path in stays)
    after = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
    assert list(after["mcpServers"]) == list(after["projects"]["C:/a"]["mcpServers"]) == ["other"]
    assert after["projects"]["c:/a"] == {"note": "telcontar"} and after["Projects"] == 1
    assert "é" in desktop.read_text(encoding="utf-8")
    assert "telcontar" not in opencode.read_text(encoding="utf-8")
    assert vibe.read_text(encoding="utf-8") == "a = 1\nb = 2\n"
    [backups] = home.glob("telcontar-clean-backup-*")
    assert len(list(backups.iterdir())) == 4
    assert clean.make_plan(options(keep=["g4"]), pc, None).acts == []  # a second run finds nothing


@pytest.mark.parametrize("line", ["\n", "\r\n"])
def test_a_marked_block_leaves_no_blank_line(clean: ModuleType, line: str) -> None:
    text = line.join(["a = 1", "", clean.BEGIN, "x", clean.END, "b = 2", ""])
    assert clean.without_entry(text, is_json=False) == f"a = 1{line}b = 2{line}"
    alone = line.join([clean.BEGIN, "x", clean.END, ""])
    assert clean.without_entry(alone, is_json=False) == ""


def test_unsaved_git_work_is_kept_unless_forced(clean: ModuleType, pc: dict[str, str]) -> None:
    repo = Path(pc["USERPROFILE"]) / "g2" / "telcontar"
    write(repo / "new.py", "work")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    plan = clean.make_plan(options(), pc, None)
    assert plan.acts == [] and "new.py" in plan.notes[0]
    forced = clean.make_plan(options(force=True), pc, None)
    assert [line for line, _ in forced.acts] == [f"remove {repo.parent}"]


def test_the_credentials_are_read_in_any_language(clean: ModuleType) -> None:
    listing = (
        "    Cible : LegacyGeneric:target=llm_api_key@telcontar\n"
        "    Target: LegacyGeneric:target=api_key@telcontar.provider.mammouth\n"
        "    Cible : LegacyGeneric:target=telcontar\n"
        "    Cible : LegacyGeneric:target=git:https://telcontar.example\n"
        "    Cible : LegacyGeneric:target=telcontar.provider.recette\n"
    )
    mine = ["api_key@telcontar.provider.mammouth", "telcontar.provider.recette"]
    assert clean.credentials(listing, with_1x=False) == mine
    assert set(clean.credentials(listing, with_1x=True)) == {
        *mine,
        "llm_api_key@telcontar",
        "telcontar",
    }


@pytest.mark.skipif(sys.platform != "win32", reason="the registry and cmdkey are Windows'")
def test_the_windows_part_works_on_a_real_registry(
    clean: ModuleType, pc: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import winreg

    root = r"Software\TctCleanTest"
    test_book = str(Path(pc["USERPROFILE"]) / "g3" / "bin")
    Path(test_book).mkdir(parents=True)
    winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{root}\shell\Telcontar\command").Close()
    monkeypatch.setattr(clean, "MENU", [rf"{root}\shell\Telcontar"])
    target = "telcontar.provider.cleantest"
    subprocess.run(["cmdkey", f"/generic:{target}", "/user:api_key", "/pass:x"], check=True)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_ALL_ACCESS) as env:
        try:
            before = winreg.QueryValueEx(env, "Path")
        except OSError:
            before = None
        winreg.SetValueEx(
            env, "Path", 0, winreg.REG_EXPAND_SZ, rf"%USERPROFILE%\bin;{test_book};C:\x"
        )
        try:
            plan = clean.make_plan(options(), pc, winreg)
            lines = "\n".join(line for line, _ in plan.acts)
            assert target in lines and "user PATH" in lines and "shell\\Telcontar" in lines
            assert clean.carry_out(plan) == 0
            assert winreg.QueryValueEx(env, "Path") == (
                r"%USERPROFILE%\bin;C:\x",
                winreg.REG_EXPAND_SZ,
            )
            assert not clean.exists(winreg, winreg.HKEY_CURRENT_USER, rf"{root}\shell\Telcontar")
            assert target not in clean.run("cmdkey", "/list")
            assert clean.processes()  # PowerShell answers a list
        finally:
            if before is None:
                winreg.DeleteValue(env, "Path")
            else:
                winreg.SetValueEx(env, "Path", 0, before[1], before[0])
            clean.delete_tree(winreg, winreg.HKEY_CURRENT_USER, root)
