"""``app.link`` in the real daemon: the user's programs get the app URL, an AI client does not,
and the page's session reaches the engine as the user, with absolute paths only."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from tests.support.scan import build_tree


def post(url: str, path: str, body: dict[str, Any], token: str = "") -> tuple[int, Any]:
    origin = urlsplit(url)
    connection = http.client.HTTPConnection(origin.hostname or "", origin.port, timeout=30)
    headers = {"Origin": f"{origin.scheme}://{origin.netloc}", "Content-Type": "application/json"}
    if token:
        headers["X-Tct-Token"] = token
    connection.request("POST", path, json.dumps(body), headers)
    response = connection.getresponse()
    payload = json.loads(response.read())
    connection.close()
    return response.status, payload


async def test_the_app_session_calls_the_engine_as_the_user(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with DaemonClient(daemon_home, client="cli") as client:
        await client.call("kb.init", {"path": str(base)})
        url = (await client.call("app.link", {}))["url"]
    assert urlsplit(url).path == "/app" and urlsplit(url).hostname == "127.0.0.1"
    code = parse_qs(urlsplit(url).query)["t"][0]
    status, session = post(url, "/api/session", {"code": code})
    assert status == 200
    token = session["token"]
    status, opened = post(url, "/api/call/kb.open", {"params": {"path": str(base)}}, token)
    assert status == 200 and opened["name"] == "base"
    status, refused = post(url, "/api/call/kb.open", {"params": {"path": "base"}}, token)
    assert status == 400 and refused["code"] == "invalid_argument"  # no working folder here
    status, listed = post(url, "/api/call/kb.list", {"params": {}}, token)
    assert status == 200 and [b["open"] for b in listed["bases"]] == [True]
    assert post(url, "/api/session", {"code": code})[0] == 403  # used once


async def test_an_ai_client_gets_no_app_link(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home, client="mcp:claude-desktop") as client:
        with pytest.raises(TctError) as caught:
            await client.call("app.link", {})
    assert caught.value.code == ErrorCode.approval_required
