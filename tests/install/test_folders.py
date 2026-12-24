"""The permission in the folders Windows protects. Defender itself is played on Windows by
``packaging/windows/msi_check.ps1``."""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from telcontar.cli import app as cli
from telcontar.cli.commands import app as app_cli
from telcontar.cli.main import app
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.install import folders
from telcontar.install.manage import read_manifest
from tests.install.test_explorer import URL, Linked


class Windows:
    def __init__(self) -> None:
        self.accepts = True
        self.asked: list[str] = []
        self.reopened: list[list[str]] = []

    def elevated(self, verb: str) -> bool:
        self.asked.append(verb)
        return self.accepts


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> Windows:
    fake = Windows()
    monkeypatch.setattr(folders, "can_allow_folders", lambda: True)
    monkeypatch.setattr(folders, "elevated", fake.elevated)
    monkeypatch.setattr(folders, "reopen", lambda _home, base: fake.reopened.append(base))
    return fake


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with InProcessClient(TctHome(tct_home)) as found:
        yield found


async def test_the_app_asks_windows_then_opens_again_on_the_base(
    client: InProcessClient, windows: Windows, tct_home: Path
) -> None:
    asked = {"path": "C:\\Users\\me\\Documents\\A b", "name": "-x", "profile": "generic"}
    job = await client.call("kb.allow_folders", asked)
    assert (await client.job_wait(job["job_id"], 30))["state"] == "succeeded"
    assert windows.asked == ["Add"]
    assert windows.reopened == [["--name=-x", "--profile=generic", "--", asked["path"]]]
    assert read_manifest(TctHome(tct_home))[folders.TARGET] == {"program": sys.executable}
    with pytest.raises(TctError) as caught:
        await client.engine.call("kb.allow_folders", asked, actor="mcp:model")
    assert caught.value.code == ErrorCode.approval_required


async def test_a_refusal_is_told_and_nothing_restarts(
    client: InProcessClient, windows: Windows, tct_home: Path
) -> None:
    windows.accepts = False
    job = await client.call("kb.allow_folders", {"path": "C:\\d"})
    done = await client.job_wait(job["job_id"], 30)
    assert done["error"]["code"] == "write_refused" and windows.reopened == []
    assert folders.TARGET not in read_manifest(TctHome(tct_home))


def test_only_a_package_can_be_allowed(tct_home: Path) -> None:
    with pytest.raises(TctError) as caught:
        folders.allow(TctHome(tct_home))
    assert caught.value.code == ErrorCode.not_supported


def test_uninstall_takes_it_back_only_when_somebody_can_answer(
    windows: Windows, tct_home: Path
) -> None:
    home = TctHome(tct_home)
    folders.allow(home)
    assert folders.disallow(home, ask=False).notes and windows.asked == ["Add"]
    assert folders.disallow(home, ask=True).changes and windows.asked == ["Add", "Remove"]
    assert folders.TARGET not in read_manifest(home)


def test_no_path_leaves_its_quotes() -> None:
    text = folders.script("Add", "C:\\Users\\O'Brien\u2019s\\tct.exe", "C:\\ps.exe")
    # Quoted for the elevated command, then again as an argument of Start-Process.
    assert "''C:\\Users\\O''''Brien\u2019\u2019\u2019\u2019s\\tct.exe'''" in text


def test_the_app_opens_again_on_the_new_base(
    windows: Windows, tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    for module in (cli, app_cli):
        monkeypatch.setattr(module, "make_client", lambda: Linked(TctHome(tct_home)))
    monkeypatch.setattr(app_cli, "show", opened.append)
    folder = tmp_path / "Été 2026"
    folder.mkdir()
    done = CliRunner().invoke(app, ["allow-folders", "--reopen", "--name=N", "--", str(folder)])
    assert done.exit_code == 0, done.output
    assert (folder / ".tct" / "kb.toml").is_file() and windows.asked == []
    assert opened[0].startswith(f"{URL}#/") and opened[0].endswith("/dashboard")
    # Still refused: the app opens on its list of bases.
    CliRunner().invoke(app, ["allow-folders", "--reopen", "--", str(tmp_path / "gone")])
    assert opened[1] == URL


async def test_the_user_picks_a_folder_in_the_dialog_of_the_system(
    client: InProcessClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def picked() -> dict[str, Any]:
        job = await client.call("kb.pick_folder")
        return await client.job_wait(job["job_id"], 30)

    for path in ("C:\\Dossier \u00e9t\u00e9", None):  # None: the user cancelled
        monkeypatch.setattr(folders, "pick", lambda path=path: path)
        assert (await picked())["result"] == {"path": path}
    monkeypatch.undo()
    with pytest.raises(TctError) as caught:
        await client.engine.call("kb.pick_folder", {}, actor="mcp:model")
    assert caught.value.code == ErrorCode.approval_required
    if sys.platform != "win32":
        assert (await picked())["error"]["code"] == "not_supported"
