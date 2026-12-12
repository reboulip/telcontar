"""The daemon's local web server for the views: 127.0.0.1, a random port, a signed token per view
object, and Host and Origin checks. It serves the page and two calls, ``view.load`` and
``view.act``, as the actor ``app`` (a person in a browser)."""

from __future__ import annotations

import json
import logging
import socket
import sys
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from telcontar.core import views
from telcontar.core.errors import ErrorCode, TctError
from telcontar.web import pages

log = logging.getLogger("telcontar.web")
MAX_BODY = 1 << 20
Call = Callable[[str, dict[str, Any]], dict[str, Any]]


class ViewServer(ThreadingHTTPServer):
    daemon_threads = True
    # Never let another local user bind the same port and receive the token.
    allow_reuse_address = False

    def __init__(self, call: Call, on_activity: Callable[[], None] = lambda: None) -> None:
        self.call = call
        self.on_activity = on_activity
        super().__init__(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def url(self, view: str, obj_id: str, token: str) -> str:
        return f"{self.origin}/ui/{view}/{obj_id}?t={token}"


class Handler(BaseHTTPRequestHandler):
    server: ViewServer
    timeout = 30

    def log_message(self, format: str, *args: object) -> None:
        pass  # the request line holds the token

    def _send(self, status: int, body: bytes, content_type: str, csp: str = "") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", csp or "default-src 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _reply(self, status: int, data: dict[str, Any]) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def _refuse(self, code: str, message: str, status: int = 403) -> None:
        self._reply(status, {"code": code, "message": message})

    def _claims(self, token: str, view: str, obj_id: str) -> dict[str, Any] | None:
        """The claims of a link token of exactly this view and object, else a 403."""
        # Host stops DNS rebinding; Origin stops other web pages.
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self._refuse("forbidden_host", "Unexpected Host header.")
        elif self.headers.get("Origin") not in (None, self.server.origin):
            self._refuse("forbidden_origin", "Foreign origin.")
        else:
            found = views.claims(token, time.time())
            if found and (found["s"], found["v"], found["id"]) == ("link", view, obj_id):
                self.server.on_activity()
                return found
            self._refuse("bad_token", "This link is wrong or too old: ask for a new one.")
        return None

    def _call(self, method: str, params: dict[str, Any]) -> None:
        try:
            self._reply(200, self.server.call(method, params))
        except TctError as exc:
            if exc.code == ErrorCode.invalid_argument:
                status = 400
            else:
                status = 404 if str(exc.code).endswith("_not_found") else 409
            self._reply(status, exc.to_dict())
        except Exception:
            log.exception("a view call failed")
            self._refuse("internal", "The call failed: see the log.", 500)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        parts = url.path.strip("/").split("/")
        if len(parts) != 3 or parts[0] not in ("ui", "api") or parts[1] not in views.VIEWS:
            return self._refuse("not_found", "Unknown path.", 404)
        kind, view, obj_id = parts
        if kind == "ui":
            token = parse_qs(url.query).get("t", [""])[0]
        else:
            token = self.headers.get("X-Tct-Token", "")
        if (claims := self._claims(token, view, obj_id)) is None:
            return
        if kind == "api":
            return self._call("view.load", {"kb": claims["kb"], "view": view, "id": obj_id})
        page = pages.html(views.VIEWS[view].page)
        self._send(200, page.encode(), "text/html; charset=utf-8", pages.csp(page))

    def do_POST(self) -> None:
        parts = urlsplit(self.path).path.strip("/").split("/")
        if len(parts) != 4 or parts[0] != "api" or parts[1] not in views.VIEWS:
            return self._refuse("not_found", "Unknown path.", 404)
        _, view, obj_id, action = parts
        claims = self._claims(self.headers.get("X-Tct-Token", ""), view, obj_id)
        if claims is None:
            return
        if self.headers.get("Origin") != self.server.origin:
            return self._refuse("forbidden_origin", "A write needs this page's origin.")
        if self.headers.get_content_type() != "application/json":
            return self._refuse("bad_request", "JSON only.", 415)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                return self._refuse("bad_request", "The body is too large.", 413)
            args = json.loads(self.rfile.read(length)).get("args", {})
            if not isinstance(args, dict):
                raise ValueError("args must be an object")
        except (ValueError, AttributeError):
            return self._refuse("bad_request", "Invalid body.", 400)
        wire = {"kb": claims["kb"], "view": view, "id": obj_id, "action": action, "args": args}
        self._call("view.act", wire)
