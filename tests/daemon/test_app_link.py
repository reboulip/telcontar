"""``app.link`` in the real daemon: the user's programs get the app URL, an AI client does not,
and the page's session reaches the engine as the user, with absolute paths only."""

from __future__ import annotations

import asyncio
import http.client
import json
import socket
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from tests.daemon.conftest import kill_daemon, wait_until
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
        with pytest.raises(TctError) as other:
            await client.call("app.show", {"url": "http://127.0.0.1:1/app?t=x"})
    assert other.value.code == ErrorCode.approval_required
    assert caught.value.code == ErrorCode.approval_required


async def test_a_launch_after_a_restart_reaches_the_open_window(daemon_home: TctHome) -> None:
    async with DaemonClient(daemon_home, client="cli") as client:
        url = (await client.call("app.link", {}))["url"]
        with pytest.raises(TctError) as caught:  # only our own pages
            await client.call("app.show", {"url": "https://evil.example/app?t=x"})
        assert caught.value.code == ErrorCode.invalid_argument
    code = parse_qs(urlsplit(url).query)["t"][0]
    waits = post(url, "/api/session", {"code": code})[1]["window"]
    kill_daemon(daemon_home)
    async with DaemonClient(daemon_home, client="cli") as client:
        again = (await client.call("app.link", {}))["url"]
        waiting = asyncio.create_task(asyncio.to_thread(post, again, "/api/window", {}, waits))
        assert await client.call("app.show", {"url": again}) == {"shown": True}
    assert await waiting == (200, {"url": again})


def get(url: str) -> int:
    parts = urlsplit(url)
    connection = http.client.HTTPConnection(parts.hostname or "", parts.port, timeout=30)
    connection.request("GET", f"{parts.path}?{parts.query}")
    status = connection.getresponse().status
    connection.close()
    return status


async def test_a_view_link_still_opens_after_the_daemon_restarts(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    asked = {"view": "dashboard", "id": "current"}
    async with DaemonClient(daemon_home, client="cli") as client:
        kb = (await client.call("kb.init", {"path": str(base)}))["kb_id"]
        await client.open_kb(str(base))
        url = (await client.call("view.link", {**asked, "kb": kb}))["url"]
    assert get(url) == 200
    links = daemon_home.daemon_dir / "links.json"
    if sys.platform != "win32":
        assert links.stat().st_mode & 0o077 == 0  # the key is the user's only
    kill_daemon(daemon_home)
    async with DaemonClient(daemon_home, client="cli") as client:
        await client.call("kb.list", {})
        assert get(url) == 200  # with no new link asked
    kill_daemon(daemon_home)
    port = urlsplit(url).port
    with socket.socket() as squatter:  # another program took the port: it may see old links
        squatter.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        def bound() -> bool:  # a killed process counts as dead just before its port is free
            try:
                squatter.bind(("127.0.0.1", port))
            except OSError:
                return False
            return True

        assert wait_until(bound, 5)
        squatter.listen()
        async with DaemonClient(daemon_home, client="cli") as client:
            await client.open_kb(str(base))
            new = (await client.call("view.link", {**asked, "kb": kb}))["url"]
            assert urlsplit(new).port != port and get(new) == 200
            assert get(url.replace(f":{port}", f":{urlsplit(new).port}")) == 403  # its key is gone
