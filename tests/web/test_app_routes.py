"""The app routes of the local web server: a boot code opens one session, the session calls only
the app's commands, and the view links and the app session never stand in for each other."""

from __future__ import annotations

import hmac
import json
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from telcontar.core import views
from telcontar.web.server import ViewServer
from tests.web.test_http import PLAN, ask, token


@pytest.fixture
def server() -> Iterator[ViewServer]:
    """A view server whose commands only record their calls."""
    calls: list[tuple[str, dict[str, Any]]] = []

    def record(method: str, params: dict[str, Any]) -> dict[str, Any]:
        calls.append((method, params))
        return {"data": {}}

    instance = ViewServer(record)
    instance.calls = calls  # type: ignore[attr-defined]
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    yield instance
    instance.shutdown()
    instance.server_close()


def boot(now: float | None = None) -> str:
    return views.mint("boot", "app", "", "", now or time.time(), ttl=views.BOOT_TTL_SECONDS)


def json_headers(server: ViewServer, **extra: str) -> dict[str, str]:
    return {"Origin": server.origin, "Content-Type": "application/json", **extra}


def session(server: ViewServer, code: str, **headers: str) -> Any:
    sent = json_headers(server) | headers
    return ask(server, "POST", "/api/session", sent, json.dumps({"code": code}))


def call(server: ViewServer, method: str, tok: str, params: Any = None, **headers: str) -> Any:
    sent = json_headers(server, **{"X-Tct-Token": tok}) | headers
    body = json.dumps({"params": {} if params is None else params})
    return ask(server, "POST", f"/api/call/{method}", sent, body)


def test_a_boot_code_opens_one_session_only(server: ViewServer) -> None:
    code = boot()
    first = session(server, code)
    assert first.status == 200
    claims = views.claims(json.loads(first.payload)["token"], time.time())
    assert claims and claims["s"] == "app"
    again = session(server, code)
    assert again.status == 403 and json.loads(again.payload)["code"] == "bad_token"


@pytest.mark.parametrize(
    "code",
    [
        boot(time.time() - 120),  # too old
        views.mint("link", "plan", "kb-1", PLAN, time.time()),  # a view link is not a boot code
        views.mint("app", "app", "", "", time.time()),
        "forged.code",
    ],
    ids=["old", "view-link", "app-link", "forged"],  # the codes change at each run
)
def test_anything_but_a_fresh_boot_code_is_refused(server: ViewServer, code: str) -> None:
    assert session(server, code).status == 403


def test_a_session_needs_this_page_and_this_host(server: ViewServer) -> None:
    assert session(server, boot(), Origin="http://evil.example").status == 403
    assert session(server, boot(), Host="evil.example").status == 403


def test_two_tabs_racing_for_one_code_get_one_session(server: ViewServer) -> None:
    code = boot()
    with ThreadPoolExecutor(8) as pool:
        spent = list(pool.map(lambda _: server.spend(code, time.time()), range(8)))
    assert spent.count(True) == 1


def test_the_session_calls_the_apps_commands_and_nothing_else(server: ViewServer) -> None:
    tok = json.loads(session(server, boot()).payload)["token"]
    done = call(server, "kb.list", tok, {"x": 1})
    assert done.status == 200 and server.calls == [("kb.list", {"x": 1})]  # type: ignore[attr-defined]
    for method in ("trash.purge", "plan.approve", "policy.approve", "plan.apply", "ku.upsert"):
        assert call(server, method, tok).status == 404
    assert call(server, "kb.list", tok, ["not", "an", "object"]).status == 400
    assert call(server, "kb.list", tok, Origin="http://evil.example").status == 403
    assert len(server.calls) == 1  # type: ignore[attr-defined]


def test_a_view_link_and_an_app_session_do_not_stand_in_for_each_other(
    server: ViewServer,
) -> None:
    assert call(server, "kb.list", token()).status == 403  # a link token on the app route
    app = views.mint("app", "app", "", "", time.time())
    headers = {"X-Tct-Token": app}
    assert ask(server, "GET", f"/api/plan/{PLAN}", headers).status == 403
    assert server.calls == []  # type: ignore[attr-defined]


def test_the_app_page_is_served_with_its_hashed_scripts(server: ViewServer) -> None:
    page = ask(server, "GET", f"/app?t={boot()}", {})
    assert page.status == 200 and b"<html" in page.payload.lower()
    assert "script-src 'sha256-" in page.headers["Content-Security-Policy"]
    assert ask(server, "GET", "/app", {"Host": "evil.example"}).status == 403


def wait_there(server: ViewServer, tok: str, **headers: str) -> Any:
    return ask(
        server, "POST", "/api/window", json_headers(server, **{"X-Tct-Token": tok}) | headers
    )


def test_the_next_launch_reaches_the_page_that_waits(
    server: ViewServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"{server.origin}/app?t=code&w=1#/kb/plans"
    assert not server.show(url, patience=0.05)  # nobody waits
    waits = json.loads(session(server, boot()).payload)["window"]
    monkeypatch.setattr("telcontar.web.server.WINDOW_WAIT", 0.05)
    assert json.loads(wait_there(server, waits).payload) == {"url": None}
    assert not server.show(url, patience=0.05)  # the page that gave up does not count
    monkeypatch.setattr("telcontar.web.server.WINDOW_WAIT", 5)
    with ThreadPoolExecutor(2) as pool:
        pages = [pool.submit(wait_there, server, waits) for _ in range(2)]
        while server.waiting.qsize() < 2:
            time.sleep(0.01)
        assert server.show(url)
        assert [json.loads(p.result().payload) for p in pages] == [{"url": url}] * 2


def test_an_open_page_renews_its_session_also_after_a_long_sleep_or_a_restart(
    server: ViewServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def renew(tok: str, **headers: str) -> Any:
        wire = json_headers(server, **{"X-Tct-Token": tok}) | headers
        return ask(server, "POST", "/api/session", wire, "{}")

    given = json.loads(session(server, boot()).payload)
    monkeypatch.setattr(views, "_KEY", b"the key of the next daemon")
    assert call(server, "kb.list", given["token"]).status == 403
    now = time.time()
    monkeypatch.setattr("telcontar.web.server.time.time", lambda: now + 29 * 24 * 3600)
    again = json.loads(renew(given["window"]).payload)
    assert call(server, "kb.list", again["token"]).status == 200
    assert renew(given["window"], Origin="http://evil.example").status == 403
    for tok in ("", token(), again["token"]):  # a view's link or a session token renews nothing
        assert renew(tok).status == 403
    monkeypatch.setattr("telcontar.web.server.time.time", lambda: now + 60 * 24 * 3600)
    assert renew(again["window"]).status == 403


def test_the_daemon_proves_itself_before_it_gets_the_lasting_token(
    server: ViewServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def proof(payload: Any, **headers: str) -> Any:
        body = json.dumps({"payload": payload, "nonce": "n"})
        return ask(server, "POST", "/api/prove", json_headers(server) | headers, body)

    payload, signature = json.loads(session(server, boot()).payload)["window"].split(".")
    wanted = hmac.new(signature.encode(), b"n", "sha256").hexdigest()
    assert json.loads(proof(payload).payload) == {"proof": wanted}
    assert proof(payload, Origin="http://evil.example").status == 403
    assert proof(1).status == 400
    monkeypatch.setattr(views, "_link_key", b"another program's")
    assert json.loads(proof(payload).payload)["proof"] != wanted


def test_only_the_page_of_a_window_may_wait_for_an_address(server: ViewServer) -> None:
    """The address holds a boot code: whoever reads it gets the user's session."""
    given = json.loads(session(server, boot()).payload)
    for tok in ("", token(), given["token"], views.mint("bridge", "window", "", "", time.time())):
        assert wait_there(server, tok).status == 403
    assert wait_there(server, given["window"], Origin="http://evil.example").status == 403
    assert call(server, "kb.list", given["window"]).status == 403  # nor is it a session
