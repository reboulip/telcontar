"""``tct app``: it opens the app and never prints its one-time URL where a script could read it."""

from __future__ import annotations

import json
import sys
from types import TracebackType
from typing import Any

import pytest
from typer.testing import CliRunner

from telcontar.cli.commands import app as app_cli
from telcontar.cli.main import app
from telcontar.core.errors import ErrorCode, TctError

URL = "http://127.0.0.1:5/app?t=boot-code"
runner = CliRunner()
shown: list[str] = []
takes = [True]


class FakeClient:
    def __init__(self, kb_id: str | None) -> None:
        self.kb_id = kb_id

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if method == "app.show":
            shown.append((params or {})["url"])
            return {"shown": takes[0]}
        assert method == "app.link"
        return {"url": URL}

    async def open_kb(self, target: str) -> dict[str, Any]:
        if self.kb_id is None:
            raise TctError(ErrorCode.kb_not_found, "no base here")
        return {"kb_id": self.kb_id}

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    monkeypatch.delenv("TCT_IN_PROCESS", raising=False)
    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(app_cli, "make_client", lambda: FakeClient(None))
    monkeypatch.setattr(app_cli, "interactive", lambda: False)
    monkeypatch.setattr(app_cli, "window_possible", lambda: False)
    monkeypatch.setattr(app_cli, "open_browser", lambda url: seen.append(("browser", url)) or True)
    return seen


def test_the_json_says_whether_it_opened_and_never_carries_the_url(
    opened: list[tuple[str, str]],
) -> None:
    result = runner.invoke(app, ["app", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"opened": True, "how": "browser"}
    assert "boot-code" not in result.output and opened == [("browser", URL)]


def test_without_a_terminal_a_failure_does_not_reveal_the_url(
    opened: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_cli, "open_browser", lambda url: False)
    result = runner.invoke(app, ["app"])
    assert result.exit_code == 1 and "boot-code" not in result.output


def test_a_person_at_a_terminal_gets_the_link_to_copy(
    opened: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_cli, "open_browser", lambda url: False)
    monkeypatch.setattr(app_cli, "interactive", lambda: True)
    result = runner.invoke(app, ["app"])
    assert result.exit_code == 0 and URL in result.stderr.replace("\n", "")


def test_in_a_base_it_opens_on_that_base(
    opened: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_cli, "make_client", lambda: FakeClient("01KB"))
    assert runner.invoke(app, ["app"]).exit_code == 0
    assert opened == [("browser", f"{URL}#/01KB/dashboard")]


def test_a_window_that_fails_falls_back_to_the_browser(
    opened: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(url: str) -> None:
        raise OSError("no Edge")

    monkeypatch.setattr(app_cli, "window_possible", lambda: True)
    monkeypatch.setattr(app_cli, "open_window", broken)
    result = runner.invoke(app, ["app", "--json"])
    assert json.loads(result.stdout) == {"opened": True, "how": "browser"}
    windows: list[str] = []
    monkeypatch.setattr(app_cli, "open_window", windows.append)
    assert json.loads(runner.invoke(app, ["app", "--json"]).stdout)["how"] == "window"
    assert windows == [URL] and len(opened) == 1
    assert json.loads(runner.invoke(app, ["app", "--json", "--browser"]).stdout)["how"] == "browser"


def test_it_needs_the_daemon(opened: list[tuple[str, str]]) -> None:
    result = runner.invoke(app, ["--in-process", "app", "--json"])
    assert result.exit_code == 1 and "not_supported" in result.stdout and opened == []


def test_the_open_window_is_used_again(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[Any] = []
    shown.clear()
    monkeypatch.setattr(app_cli, "make_client", lambda: FakeClient(None))
    monkeypatch.setattr(app_cli.window, "start", done.append)
    monkeypatch.setattr(app_cli.window, "bring_to_front", done.append)
    monkeypatch.setattr(app_cli.window, "windows", lambda: [])
    app_cli.open_window(f"{URL}#/01KB/plans")
    address = f"{URL}&w=1#/01KB/plans"
    assert done == [address] and shown == []  # the first window
    monkeypatch.setattr(app_cli.window, "windows", lambda: [7])
    app_cli.open_window(f"{URL}#/01KB/plans")
    assert done == [address, 7] and shown == [address]
    monkeypatch.setattr(sys.modules[__name__], "takes", [False])
    app_cli.open_window(f"{URL}#/01KB/plans")
    assert done == [address, 7, address]  # its page no longer answers


def test_a_tab_of_the_browser_is_not_our_window() -> None:
    ours = app_cli.window.is_ours
    assert ours("telcontar") and ours("Projet SIRH - telcontar")
    assert not ours("Projet SIRH - telcontar - Profile 1 - Microsoft Edge")
