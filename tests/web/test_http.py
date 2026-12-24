"""The local view server: who it answers. The commands behind it are faked here."""

from __future__ import annotations

import http.client
import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest

from telcontar.core import views
from telcontar.core.errors import ErrorCode, TctError
from telcontar.web.server import ViewServer

PLAN = "01HZZZZZZZZZZZZZZZZZZZZZZZ"


@pytest.fixture
def server() -> Iterator[ViewServer]:
    calls: list[tuple[str, dict[str, Any]]] = []

    def call(method: str, params: dict[str, Any]) -> dict[str, Any]:
        calls.append((method, params))
        if params.get("action") == "boom":
            raise TctError(ErrorCode.plan_not_approved, "no")
        return {"data": {}}

    instance = ViewServer(call)
    instance.calls = calls  # type: ignore[attr-defined]
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    yield instance
    instance.shutdown()
    instance.server_close()


def token(scope: views.Scope = "link", view: str = "plan", obj: str = PLAN) -> str:
    return views.mint(scope, view, "kb-1", obj, time.time())


def ask(
    server: ViewServer, method: str, path: str, headers: dict[str, str], body: str = ""
) -> http.client.HTTPResponse:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    connection.request(method, path, body or None, headers)
    response = connection.getresponse()
    response.payload = response.read()  # type: ignore[attr-defined]
    connection.close()
    return response


def post(server: ViewServer, action: str = "approve", **change: str) -> http.client.HTTPResponse:
    headers = {"X-Tct-Token": token(), "Origin": server.origin, "Content-Type": "application/json"}
    headers |= {key.replace("_", "-"): value for key, value in change.items()}
    return ask(server, "POST", f"/api/plan/{PLAN}/{action}", headers, '{"args": {"a": 1}}')


def test_the_page_and_the_two_calls(server: ViewServer) -> None:
    page = ask(server, "GET", f"/ui/plan/{PLAN}?t={token()}", {})
    assert page.status == 200 and page.getheader("X-Frame-Options") == "DENY"
    assert "'sha256-" in str(page.getheader("Content-Security-Policy"))
    assert page.getheader("Cache-Control") == "no-store"
    assert ask(server, "GET", f"/api/plan/{PLAN}", {"X-Tct-Token": token()}).status == 200
    assert post(server).status == 200
    assert server.calls[-1] == (  # type: ignore[attr-defined]
        "view.act",
        {"kb": "kb-1", "view": "plan", "id": PLAN, "action": "approve", "args": {"a": 1}},
    )


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Tct-Token": ""},
        {"X-Tct-Token": "forged.token"},
        {"X-Tct-Token": token("bridge")},
        {"X-Tct-Token": token(obj="01HAAAAAAAAAAAAAAAAAAAAAAA")},
        {"X-Tct-Token": token(), "Host": "evil.example"},
        {"X-Tct-Token": token(), "Origin": "https://evil.example"},
    ],
)
def test_a_read_is_refused(server: ViewServer, headers: dict[str, str]) -> None:
    assert ask(server, "GET", f"/api/plan/{PLAN}", headers).status == 403
    assert not server.calls  # type: ignore[attr-defined]


def test_a_write_needs_the_origin_of_the_page_and_json(server: ViewServer) -> None:
    headers = {"X-Tct-Token": token(), "Content-Type": "application/json"}
    no_origin = ask(server, "POST", f"/api/plan/{PLAN}/approve", headers, "{}")
    assert no_origin.status == 403
    assert post(server, Content_Type="text/plain").status == 415
    refused = post(server, action="boom")
    assert refused.status == 409
    assert json.loads(refused.payload)["code"] == "plan_not_approved"  # type: ignore[attr-defined]
    assert ask(server, "GET", "/api/other/x", {}).status == 404
    assert len(server.calls) == 1  # type: ignore[attr-defined]


def test_a_person_with_an_old_link_gets_a_page_in_their_language(server: ViewServer) -> None:
    page = ask(server, "GET", f"/ui/plan/{PLAN}?t=old", {"Accept-Language": "fr-FR,fr;q=0.9"})
    assert page.status == 403 and str(page.getheader("Content-Type")).startswith("text/html")
    assert "Ce lien n'est plus valable" in page.payload.decode()  # type: ignore[attr-defined]


def test_an_old_token_is_refused() -> None:
    old = views.mint("link", "plan", "kb-1", PLAN, time.time() - views.TTL_SECONDS - 5)
    assert views.claims(old, time.time()) is None
