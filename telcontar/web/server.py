"""The daemon's local web server for the views: 127.0.0.1, a random port, a signed token per view
object, and Host and Origin checks. It serves the page and two calls, ``view.load`` and
``view.act``, as the actor ``app`` (a person in a browser).

It also serves the app (``tct app``): ``GET /app``, ``POST /api/session`` (a boot code, used once,
for an ``app`` token), ``POST /api/call/<method>`` (a command of ``views.APP_METHODS``) and
``POST /api/window`` (the page of the app's window waits there for the next address)."""

from __future__ import annotations

import json
import logging
import queue
import socket
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from telcontar.core import views
from telcontar.core.errors import ErrorCode, TctError
from telcontar.web import pages

log = logging.getLogger("telcontar.web")
MAX_BODY = 1 << 20
WINDOW_WAIT = 20.0
"""Seconds a window's page waits for an address before it asks again."""
Call = Callable[[str, dict[str, Any]], dict[str, Any]]


class ViewServer(ThreadingHTTPServer):
    daemon_threads = True
    # Never let another local user bind the same port and receive the token. On Windows this option
    # would allow it; elsewhere it only takes back the port of a server that has just stopped.
    allow_reuse_address = sys.platform != "win32"

    def __init__(
        self, call: Call, on_activity: Callable[[], None] = lambda: None, port: int = 0
    ) -> None:
        self.call = call
        self.on_activity = on_activity
        self.used_codes: dict[str, float] = {}  # boot code -> expiry; a code opens one session
        self.codes_lock = threading.Lock()  # one thread per request
        self.waiting: queue.SimpleQueue[Future[str]] = queue.SimpleQueue()  # the open windows
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def url(self, view: str, obj_id: str, token: str) -> str:
        return f"{self.origin}/ui/{view}/{obj_id}?t={token}"

    def spend(self, code: str, now: float) -> bool:
        """True the first time a valid boot code is presented, False ever after."""
        found = views.claims(code, now)
        if not found or found["s"] != "boot":
            return False
        with self.codes_lock:
            for old in [c for c, exp in self.used_codes.items() if exp <= now]:
                del self.used_codes[old]
            if code in self.used_codes:
                return False
            self.used_codes[code] = float(found["exp"])
        return True

    def next_address(self) -> str | None:
        """For the page of a window: the address the next launch asks for, or ``None`` in time."""
        slot: Future[str] = Future()
        self.waiting.put(slot)
        try:
            return slot.result(WINDOW_WAIT)
        except TimeoutError:
            return None if slot.cancel() else slot.result()  # taken at the last moment

    def show(self, url: str, patience: float = 5.0) -> bool:
        """Give ``url`` to every page that waits; ``False`` when none does. ``patience``: after a
        restart of the daemon the page needs a moment to ask again. All of them, because a window
        just closed still counts as waiting."""
        shown = False
        while True:
            try:
                slot = self.waiting.get(timeout=0 if shown else patience)
            except queue.Empty:
                return shown
            if slot.set_running_or_notify_cancel():
                slot.set_result(url)
                shown = True


class Handler(BaseHTTPRequestHandler):
    server: ViewServer  # ty: ignore[incompatible-mutable-override]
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

    def _same_site(self, write: bool) -> bool:
        """Host stops DNS rebinding; Origin stops other web pages (a write needs this one)."""
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self._refuse("forbidden_host", "Unexpected Host header.")
            return False
        origin = self.headers.get("Origin")
        if origin != self.server.origin and (write or origin is not None):
            self._refuse("forbidden_origin", "A write needs this page's origin.")
            return False
        return True

    def _body(self) -> dict[str, Any] | None:
        """The JSON object sent, or ``None`` after a refusal."""
        if self.headers.get_content_type() != "application/json":
            self._refuse("bad_request", "JSON only.", 415)
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                self._refuse("bad_request", "The body is too large.", 413)
                return None
            body = json.loads(self.rfile.read(length))
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._refuse("bad_request", "Invalid body.", 400)
            return None
        return body

    def _claims(self, token: str, view: str, obj_id: str) -> dict[str, Any] | None:
        """The claims of a link token of exactly this view and object, else a 403."""
        if self._same_site(write=False):
            found = views.claims(token, time.time())
            if found and (found["s"], found["v"], found["id"]) == ("link", view, obj_id):
                self.server.on_activity()
                return found
            if self.path.startswith("/ui/"):  # a person followed a link: a page, not JSON
                page = pages.expired(self.headers.get("Accept-Language", ""))
                self._send(403, page.encode(), "text/html; charset=utf-8", pages.csp(page))
            else:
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
            log.exception("the call %s failed", method)
            self._refuse("internal", "The call failed.", 500)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/app":  # the page holds no secret: the session comes from its boot code
            if self._same_site(write=False):
                page = pages.html("app")
                self._send(200, page.encode(), "text/html; charset=utf-8", pages.csp(page))
            return None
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
        if parts == ["api", "session"]:
            return self._session()
        if parts == ["api", "prove"]:
            return self._prove()
        if parts == ["api", "window"]:
            return self._window()
        if len(parts) == 3 and parts[:2] == ["api", "call"]:
            return self._app_call(parts[2])
        if len(parts) != 4 or parts[0] != "api" or parts[1] not in views.VIEWS:
            return self._refuse("not_found", "Unknown path.", 404)
        _, view, obj_id, action = parts
        claims = self._claims(self.headers.get("X-Tct-Token", ""), view, obj_id)
        if claims is None:
            return
        if not self._same_site(write=True) or (body := self._body()) is None:
            return None
        args = body.get("args", {})
        if not isinstance(args, dict):
            return self._refuse("bad_request", "Invalid body.", 400)
        wire = {"kb": claims["kb"], "view": view, "id": obj_id, "action": action, "args": args}
        self._call("view.act", wire)

    # -- the app -----------------------------------------------------------------------------

    def _session(self) -> None:
        """A boot code for an ``app`` token. The code is in the URL ``tct app`` opened: it works
        once, for one minute, so a URL seen later (history, a screen share) opens nothing. With no
        code, the window token of an open page renews its session."""
        if not self._same_site(write=True) or (body := self._body()) is None:
            return None
        now = time.time()
        if "code" not in body:
            if not self._is_window(now):
                return self._refuse("bad_token", "The session is over: run `tct app` again.")
        elif not isinstance(code := body["code"], str) or not self.server.spend(code, now):
            return self._refuse("bad_token", "This link is used or too old: run `tct app` again.")
        self.server.on_activity()
        ttl = views.SESSION_TTL_SECONDS
        self._reply(
            200,
            {
                "token": views.mint("app", "app", "", "", now, ttl=ttl),
                "window": views.mint("link", "window", "", "", now, ttl=ttl),
            },
        )

    def _prove(self) -> None:
        """The page checks that the daemon answers, before it sends the window token."""
        if not self._same_site(write=True) or (body := self._body()) is None:
            return None
        payload, nonce = body.get("payload"), body.get("nonce")
        if not isinstance(payload, str) or not isinstance(nonce, str) or not nonce:
            return self._refuse("bad_request", "Invalid body.", 400)
        self._reply(200, {"proof": views.prove(payload, nonce)})

    def _is_window(self, now: float) -> bool:
        found = views.claims(self.headers.get("X-Tct-Token", ""), now)
        return found is not None and (found["s"], found["v"]) == ("link", "window")

    def _window(self) -> None:
        """The next address for the page of the app's window. Its token outlives a restart of the daemon
        (scope ``link``)."""
        if not self._same_site(write=True):
            return None
        if not self._is_window(time.time()):
            return self._refuse("bad_token", "The session is over: run `tct app` again.")
        self.server.on_activity()
        self._reply(200, {"url": self.server.next_address()})

    def _app_call(self, method: str) -> None:
        if not self._same_site(write=True):
            return None
        found = views.claims(self.headers.get("X-Tct-Token", ""), time.time())
        if not found or found["s"] != "app":
            return self._refuse("bad_token", "The session is over: run `tct app` again.")
        if method not in views.APP_METHODS:
            return self._refuse("not_found", "The app cannot call this.", 404)
        if (body := self._body()) is None:
            return None
        params = body.get("params", {})
        if not isinstance(params, dict):
            return self._refuse("bad_request", "Invalid body.", 400)
        self.server.on_activity()
        self._call(method, params)
