"""``tct install explorer`` / ``uninstall explorer`` and ``tct explorer``: the Windows right-click
menu (AM1), against the in-memory registry the autouse fixture installs off Windows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from telcontar.cli import app as cli
from telcontar.cli.commands import app as app_cli, explorer as explorer_cli
from telcontar.cli.main import app
from telcontar.core import winregistry
from telcontar.core.client import InProcessClient, KbClient, connect
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from telcontar.install.explorer import ROOTS, folder_arg, install, keys, os_language
from telcontar.install.manage import manifest_path, read_manifest, write_atomic
from telcontar.install.uninstall import uninstall_explorer
from tests.support.registry import MemoryRegistry
from tests.support.scan import build_tree

TCT = r"C:\Program Files\telcontar\tct.exe"
FOLDER, BACKGROUND = ROOTS
runner = CliRunner()


@pytest.fixture
def tct(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
def reg() -> MemoryRegistry:
    found = winregistry.make_registry()
    assert isinstance(found, MemoryRegistry)
    return found


def test_the_menu_is_written_on_folders_and_their_background(
    tct: TctHome, reg: MemoryRegistry
) -> None:
    result = install(tct, command=TCT)
    assert result.runtime == "explorer" and len(result.changes) == 18  # 9 keys per root
    for root in ROOTS:
        assert reg.values("HKCU", root) == {
            "MUIVerb": "Telcontar",
            "SubCommands": "",
            "Icon": f'"{TCT}",0',
        }
        assert reg.subkeys("HKCU", rf"{root}\shell") == [
            "01-open",
            "02-discover",
            "03-ventilate",
            "04-agent",
        ]
    verb = rf"{BACKGROUND}\shell\03-ventilate"
    assert reg.get("HKCU", verb, "MUIVerb") == "Ventilate new files"
    assert reg.get("HKCU", rf"{verb}\command", "") == f'"{TCT}" explorer ventilate "%V"'
    record = read_manifest(tct)["explorer"]
    assert record == {"command": TCT, "keys": keys(TCT, "en")}


def test_a_second_install_changes_nothing_and_a_new_language_updates_the_labels(
    tct: TctHome, reg: MemoryRegistry
) -> None:
    install(tct, command=TCT)
    manifest = manifest_path(tct).read_bytes()
    assert install(tct, command=TCT).unchanged and manifest_path(tct).read_bytes() == manifest
    update_user_config(tct, {"language": "fr"})
    again = install(tct, command=TCT)
    assert len(again.changes) == 8  # the four labels, on both roots
    assert reg.get("HKCU", rf"{FOLDER}\shell\02-discover", "MUIVerb") == "Découvrir ce dossier"
    assert read_manifest(tct)["explorer"]["keys"] == keys(TCT, "fr")


def test_dry_run_lists_the_keys_and_writes_nothing(tct: TctHome, reg: MemoryRegistry) -> None:
    result = install(tct, command=TCT, dry_run=True)
    assert rf'write HKCU\{FOLDER}: MUIVerb=Telcontar, SubCommands="", Icon="{TCT}",0' in (
        result.changes
    )
    assert reg.keys == {} and not manifest_path(tct).exists()


def test_a_telcontar_key_tct_did_not_write_is_left_alone(tct: TctHome, reg: MemoryRegistry) -> None:
    reg.set("HKCU", rf"{FOLDER}\shell\mine\command", "", "notepad.exe")
    result = install(tct, command=TCT)
    assert result.notes == [rf"HKCU\{FOLDER} exists and was not written by tct: left alone"]
    assert reg.subkeys("HKCU", rf"{FOLDER}\shell") == ["mine"]
    assert reg.get("HKCU", BACKGROUND, "MUIVerb") == "Telcontar"  # the other root is free
    assert all(key.startswith(BACKGROUND) for key in read_manifest(tct)["explorer"]["keys"])
    uninstall_explorer(tct)
    assert reg.subkeys("HKCU", rf"{FOLDER}\shell") == ["mine"] and not reg.subkeys(
        "HKCU", BACKGROUND
    )


def test_uninstall_removes_the_menu_and_leaves_a_key_the_user_edited(
    tct: TctHome, reg: MemoryRegistry
) -> None:
    install(tct, command=TCT)
    reg.set("HKCU", rf"{BACKGROUND}\shell\01-open", "Icon", "my.ico")
    result = uninstall_explorer(tct)
    assert result.changes == [rf"remove HKCU\{FOLDER}"]
    assert result.notes == [rf"HKCU\{BACKGROUND} was edited since the install: left alone"]
    assert not reg.subkeys("HKCU", FOLDER) and reg.get("HKCU", BACKGROUND, "MUIVerb")
    assert "explorer" not in read_manifest(tct)
    assert uninstall_explorer(tct).notes[0].startswith("nothing recorded")


def test_uninstall_never_touches_a_key_a_tampered_manifest_names(
    tct: TctHome, reg: MemoryRegistry
) -> None:
    other = r"Software\Classes\*\shell\Other"
    reg.set("HKCU", other, "", "keep me")
    manifest = {"explorer": {"keys": {other: {"": "keep me"}}, "command": TCT}}
    write_atomic(manifest_path(tct), json.dumps(manifest).encode("utf-8"))
    result = uninstall_explorer(tct)
    assert result.changes == [] and reg.get("HKCU", other, "") == "keep me"
    assert result.notes == [rf"HKCU\{other} is not a key of the menu: left alone"]


def test_off_windows_the_menu_is_not_supported(
    tct: TctHome, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("HOME", "USERPROFILE"):  # had claude-code been installed, then in a fake home
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setattr(winregistry, "make_registry", lambda: None)
    out = runner.invoke(app, ["install", "explorer", "claude-code", "--json"])
    assert out.exit_code == 1 and json.loads(out.stdout)["error"]["code"] == "not_supported"
    assert not manifest_path(tct).exists()  # refused before any runtime was touched
    assert uninstall_explorer(tct).notes[0].startswith("nothing recorded")


@pytest.mark.parametrize(
    ("raw", "folder"),
    [
        (r"C:\Users\me\Docs & 100% sure", r"C:\Users\me\Docs & 100% sure"),
        ('D:"', "D:\\"),  # "D:\" as the program receives it
        ("D:", "D:\\"),
        (r"\\server\share\folder", r"\\server\share\folder"),
    ],
)
def test_the_folder_explorer_passes_is_read_back(raw: str, folder: str) -> None:
    assert folder_arg(raw) == folder


def test_the_cli_installs_and_uninstalls_the_menu(tct: TctHome, reg: MemoryRegistry) -> None:
    listed = runner.invoke(app, ["install", "explorer", "--dry-run", "--command", TCT])
    assert listed.exit_code == 0 and "explorer: would write HKCU" in listed.output
    assert reg.keys == {}
    out = runner.invoke(app, ["install", "explorer", "--command", TCT, "--json"])
    results = json.loads(out.stdout)["results"]
    assert out.exit_code == 0 and results[0]["runtime"] == "explorer"
    assert len(results[0]["changes"]) == 18
    again = runner.invoke(app, ["install", "explorer", "--command", TCT])
    assert "explorer: already set up" in again.output
    gone = json.loads(runner.invoke(app, ["uninstall", "explorer", "--json"]).stdout)
    assert gone["results"][0]["changes"] == [rf"remove HKCU\{root}" for root in ROOTS]
    assert reg.keys == {}


# -- tct explorer ACTION FOLDER ---------------------------------------------------------------------

URL = "http://127.0.0.1:5/app?t=boot-code"


class Linked(InProcessClient):
    """The in-process core, plus the app link only the daemon gives."""

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if method == "app.link":
            return {"url": URL}
        return await super().call(method, params)


@pytest.fixture
def actions(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """The core in process, the opened links, the started agents and the pauses, recorded."""
    seen: dict[str, list[Any]] = {"opened": [], "launched": [], "paused": []}

    def client() -> KbClient:
        inner = connect(in_process=True)
        assert isinstance(inner, InProcessClient)
        return Linked(engine=inner.engine)

    monkeypatch.setattr(cli, "make_client", client)
    monkeypatch.setattr(app_cli, "make_client", client)
    monkeypatch.setattr(app_cli, "window_possible", lambda: False)
    monkeypatch.setattr(app_cli, "open_browser", lambda url: seen["opened"].append(url) or True)
    monkeypatch.setattr(
        explorer_cli, "launch", lambda argv, cwd: seen["launched"].append((argv, cwd))
    )
    monkeypatch.setattr(explorer_cli, "interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": seen["paused"].append(prompt) or "")
    return seen


def kb_id(root: Path) -> str:
    return json.loads(runner.invoke(app, ["init", str(root), "--json"]).stdout)["kb_id"]


def test_open_shows_the_base_or_the_list_of_bases(
    actions: dict[str, list[Any]], tmp_path: Path
) -> None:
    base, elsewhere = tmp_path / "base", tmp_path / "elsewhere"
    build_tree(base, 2)
    elsewhere.mkdir()
    kb = kb_id(base)
    assert runner.invoke(app, ["explorer", "open", str(base / "docs")]).exit_code == 0
    assert runner.invoke(app, ["explorer", "open", str(elsewhere)]).exit_code == 0
    assert actions["opened"] == [f"{URL}#/{kb}/dashboard", URL] and actions["paused"] == []


def test_discover_makes_a_base_scans_it_and_opens_the_journey(
    actions: dict[str, list[Any]], tmp_path: Path
) -> None:
    folder = tmp_path / "new"
    build_tree(folder, 2)
    out = runner.invoke(app, ["explorer", "discover", str(folder)])
    assert out.exit_code == 0, out.output
    assert "created the base new" in out.output and "scan done" in out.output
    kb = kb_id(folder)  # already a base: the same id
    assert actions["opened"] == [f"{URL}#/{kb}/dialogue/discover"]
    assert actions["paused"] == ["Press Enter to close"]


def test_ventilate_scans_and_places_only_the_clicked_folder_without_a_model(
    actions: dict[str, list[Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    kb_id(base)
    called: list[dict[str, Any]] = []
    monkeypatch.setattr(explorer_cli, "_has_taxonomy", lambda root: _done(True))
    monkeypatch.setattr(explorer_cli, "ventilate", lambda **kw: called.append(kw))
    out = runner.invoke(app, ["explorer", "ventilate", str(base / "docs")])
    assert out.exit_code == 0 and "scan done" in out.output
    assert called == [{"path": "docs", "kb": str(base)}]  # no llm: a click costs no model money
    runner.invoke(app, ["explorer", "ventilate", str(base)])
    assert called[-1] == {"path": None, "kb": str(base)}
    assert len(actions["paused"]) == 2


async def _done(value: bool) -> bool:
    return value


def test_ventilate_on_a_base_with_no_taxonomy_opens_the_taxonomy_journey(
    actions: dict[str, list[Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    kb = kb_id(base)
    called: list[dict[str, Any]] = []
    monkeypatch.setattr(explorer_cli, "ventilate", lambda **kw: called.append(kw))
    out = runner.invoke(app, ["explorer", "ventilate", str(base)])
    assert out.exit_code == 0 and "no taxonomy yet" in out.output and called == []
    assert actions["opened"] == [f"{URL}#/{kb}/dialogue/taxonomy"]
    assert actions["paused"] == ["Press Enter to close"]


def test_an_error_pauses_the_console_with_a_hint(
    actions: dict[str, list[Any]], tmp_path: Path
) -> None:
    out = runner.invoke(app, ["explorer", "ventilate", str(tmp_path)])
    assert out.exit_code == 1 and "Discover this folder" in out.output
    assert actions["paused"] == ["Press Enter to close"]
    assert runner.invoke(app, ["explorer", "nope", str(tmp_path)]).exit_code == 2


def test_agent_starts_the_first_connected_runtime_in_the_folder(
    actions: dict[str, list[Any]], tmp_path: Path, tct: TctHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = runner.invoke(app, ["explorer", "agent", str(tmp_path)])
    assert out.exit_code == 1 and "no agent connected" in out.output
    found = {"code": "/bin/code", "hermes": "/bin/hermes", "claude": "/bin/claude"}
    monkeypatch.setattr(explorer_cli.shutil, "which", found.get)
    manifest = {"hermes": {}, "vscode": {}, "explorer": {"keys": {}}}  # claude is not connected
    write_atomic(manifest_path(tct), json.dumps(manifest).encode("utf-8"))
    assert runner.invoke(app, ["explorer", "agent", str(tmp_path)]).exit_code == 0
    assert actions["launched"] == [(["/bin/code", "."], str(tmp_path))]


def test_ventilate_that_leaves_a_plan_to_approve_opens_the_plans_screen(
    actions: dict[str, list[Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    kb = kb_id(base)

    def waits(**_: Any) -> None:
        raise typer.Exit(3)  # approval_required

    monkeypatch.setattr(explorer_cli, "_has_taxonomy", lambda root: _done(True))
    monkeypatch.setattr(explorer_cli, "ventilate", waits)
    out = runner.invoke(app, ["explorer", "ventilate", str(base)])
    assert out.exit_code == 3
    assert actions["opened"] == [f"{URL}#/{kb}/plans"]
    assert actions["paused"] == ["Press Enter to close"]


def test_the_labels_follow_the_operating_system_language_when_none_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    assert os_language() == "fr"
    monkeypatch.setenv("LANG", "C")
    assert keys(TCT, os_language() or "en")  # falls back to English
