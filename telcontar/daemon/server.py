"""The daemon: one process per ``TctHome`` that owns the open bases and serves every facade.

It is a thin JSON-RPC shell around ``Engine``: ``rpc.hello`` starts a session, ``daemon.status``,
``daemon.stop`` and ``events.subscribe`` are its own, and every other method goes to
``engine.call``. It stops when no client is connected and no job runs for ``idle_timeout``.

Logs (``daemon.log``, rotated) hold the method, the duration, the error code and sizes: never the
parameters or the results, which carry document content. An error keeps its type and its lines of
code; ``core/logs.py`` says which of its words may stay.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import signal
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from telcontar.core import commands
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome, ensure_private_dir
from telcontar.core.ids import is_ulid
from telcontar.core.jobs import JobState
from telcontar.core.locks import FileLock
from telcontar.core.logs import LogFormatter
from telcontar.core.state.jobstore import RoutingJobStore
from telcontar.daemon import protocol, transport
from telcontar.daemon.endpoint import Endpoint, resolve
from telcontar.daemon.watcher import Watchers

log = logging.getLogger("telcontar.daemon")

# Methods whose ``path`` must be absolute: the daemon's working folder means nothing to a client.
PATH_METHODS = frozenset({"kb.init", "kb.open", "kb.migrate"})
DAEMON_READ_ONLY = ("daemon.status", "view.link", "app.link")  # a resent link is only a new code


def in_job_object() -> bool | None:
    if sys.platform != "win32":
        return None
    from telcontar.daemon import _win32

    return _win32.in_job_object()


def _refuse_ai(client: str) -> None:
    if client.startswith("mcp:"):
        raise TctError(
            ErrorCode.approval_required,
            f"the app is for the user: it is not available to {client}",
            "Ask the user to run `tct app`.",
            {"actor": client},
        )


def _client_name(raw: object) -> str:
    """The actor of a session: short, printable, never trusted."""
    if isinstance(raw, str) and raw.strip():
        return "".join(ch for ch in raw if ch.isprintable())[:64] or "unknown"
    return "unknown"


SLEEP_S = 10.0
"""Two ticks of ``watch_idle`` further apart than this: the computer slept."""


LOCK_WAIT_S = 15.0


class Daemon:
    def __init__(self, endpoint: Endpoint, engine: Engine, idle_timeout: float) -> None:
        self.endpoint = endpoint
        self.engine = engine
        self.idle_timeout = idle_timeout
        self.clients: set[asyncio.StreamWriter] = set()
        self.last_activity = time.monotonic()
        self.stopping = asyncio.Event()
        self.draining = False
        self.views: Any = None
        """The local web server of the views, started by the first ``view.link``, or with the daemon
        once a link was given."""
        engine.view_link = self.view_link  # the embedded dialogue links to the views too
        settings = engine.config.daemon
        self.watchers = Watchers(engine, settings.watch_debounce) if settings.watch else None

    # -- introspection ----------------------------------------------------------------------

    @property
    def active_jobs(self) -> int:
        busy = (JobState.queued, JobState.running)
        return sum(1 for job in self.engine.jobs.jobs() if JobState(job["state"]) in busy)

    def read_only_methods(self) -> list[str]:
        names = [name for name, cmd in commands.all_commands().items() if cmd.read_only]
        return sorted([*names, *DAEMON_READ_ONLY])

    def info(self) -> dict[str, Any]:
        return {
            "pid": os.getpid(),
            "protocol": protocol.PROTOCOL,
            "version": protocol.VERSION,
            "endpoint": self.endpoint.address,
            "home": str(self.endpoint.home.root),
            "in_job_object": in_job_object(),
            "clients": len(self.clients),
            "draining": self.draining,
            "dirty_kbs": sorted(self.watchers.dirty) if self.watchers else [],
        }

    # -- connections ------------------------------------------------------------------------

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.clients.add(writer)
        self.last_activity = time.monotonic()
        session: dict[str, Any] = {"hello": False, "client": "unknown", "listener": None}
        tasks: set[asyncio.Task[None]] = set()
        try:
            while line := await reader.readline():
                message = protocol.decode(line)
                task = asyncio.create_task(self.reply(message, writer, session))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
                if message.get("method") == "rpc.hello":
                    await task  # nothing else is read before the handshake is answered
        except (ConnectionError, ValueError, OSError) as exc:
            # ValueError covers bad JSON and a line over the 16 MiB cap.
            log.info("connection dropped: %s", type(exc).__name__)
        finally:
            # A request already received still completes: killing a client loses no write.
            await asyncio.gather(*tasks, return_exceptions=True)
            if session["listener"] is not None:
                self.engine.remove_listener(session["listener"])
            self.clients.discard(writer)
            self.last_activity = time.monotonic()
            writer.close()

    async def reply(
        self, message: dict[str, Any], writer: asyncio.StreamWriter, session: dict[str, Any]
    ) -> None:
        method = str(message.get("method", ""))
        params = message.get("params")
        response: dict[str, Any] = {"jsonrpc": "2.0", "id": message.get("id")}
        started = time.monotonic()
        code = "ok"
        try:
            if not isinstance(params, dict):
                raise TctError(ErrorCode.invalid_argument, "`params` must be an object")
            response["result"] = await self.call(method, params, writer, session)
        except TctError as exc:
            code = exc.code
            response["error"] = protocol.error_to_wire(exc)
        except Exception as exc:
            log.exception("method %s failed", method)
            code = "internal"
            response["error"] = {
                "code": protocol.INTERNAL_ERROR,
                "message": type(exc).__name__,
                "data": TctError(ErrorCode.internal, f"{type(exc).__name__} in {method}").to_dict(),
            }
        log.info("%s %.0f ms %s", method, (time.monotonic() - started) * 1000, code)
        if not writer.is_closing():
            try:
                writer.write(protocol.encode(response))
                await writer.drain()
            except TctError:  # the result is over the size cap: say so instead of dropping it
                too_big = TctError(
                    ErrorCode.not_supported,
                    "the result is larger than 16 MiB",
                    "Ask for a smaller page.",
                )
                response = {"jsonrpc": "2.0", "id": message.get("id")}
                response["error"] = protocol.error_to_wire(too_big)
                writer.write(protocol.encode(response))
            except ConnectionError, OSError:
                pass
        if method == "daemon.stop" and code == "ok":
            self.stopping.set()

    async def call(
        self,
        method: str,
        params: dict[str, Any],
        writer: asyncio.StreamWriter,
        session: dict[str, Any],
    ) -> dict[str, Any]:
        if method == "rpc.hello":
            return self.hello(params, session)
        if not session["hello"]:
            raise TctError(ErrorCode.not_supported, "rpc.hello must come first")
        if method == "daemon.status":
            return self.info() | {
                "active_jobs": self.active_jobs,
                "open_kbs": len(self.engine.open_kbs()),
            }
        if method == "daemon.stop":
            return {"stopping": True, "interrupted": self.active_jobs}
        if method == "events.subscribe":
            return self.subscribe(writer, session)
        if method == "view.link":
            return await self.view_link(params)
        if method == "app.link":
            return self.app_link(session["client"])
        if method == "app.show":
            return await self.app_show(session["client"], params)
        command = commands.get(method)
        if self.draining and command is not None and command.task_capable:
            raise TctError(
                ErrorCode.not_supported,
                "the daemon is draining for an upgrade",
                "Retry in a moment: a newer daemon starts when the running jobs end.",
            )
        _require_absolute(method, params)
        return await self.engine.call(method, params, actor=session["client"])

    async def view_link(self, params: dict[str, Any]) -> dict[str, Any]:
        """The local browser link of one view of one object, with a token in it."""
        asked = {key: params.get(key) for key in ("view", "id")}
        if "kb" in params:
            asked["kb"] = params["kb"]
        if self.views is None:  # first: it sets the key that signs the token
            self.views = self._start_views()
        signed = await self.engine.call("view.token", {**asked, "scope": "link"}, actor="app")
        return {"url": self.views.url(asked["view"], asked["id"], signed["token"])}

    def app_link(self, client: str) -> dict[str, Any]:
        """The URL ``tct app`` opens: the app page with a boot code (60 s, used once) that the page
        trades for its session. For the user's own programs only, never an AI client."""
        _refuse_ai(client)
        from telcontar.core import views

        if self.views is None:
            self.views = self._start_views()
        code = views.mint("boot", "app", "", "", time.time(), ttl=views.BOOT_TTL_SECONDS)
        return {"url": f"{self.views.origin}/app?t={code}"}

    async def app_show(self, client: str, params: dict[str, Any]) -> dict[str, Any]:
        """Send the app's open window to an address of ``app.link``. ``shown``: one took it."""
        _refuse_ai(client)
        url = params.get("url")
        if self.views is None or not str(url).startswith(f"{self.views.origin}/app?"):
            raise TctError(ErrorCode.invalid_argument, "not an address of `app.link`", "")
        return {"shown": await asyncio.to_thread(self.views.show, url)}

    def _start_views(self) -> Any:
        """Start the view server on the port it had, with the key it had, so the links given before a
        restart still open. If the port is taken, both change: whoever holds the port may have been
        sent an old link."""
        from telcontar.core import views
        from telcontar.web.server import ViewServer

        loop = asyncio.get_running_loop()

        def call(method: str, params: dict[str, Any]) -> dict[str, Any]:
            _require_absolute(method, params)  # the page's folder means nothing here either
            future = asyncio.run_coroutine_threadsafe(
                self.engine.call(method, params, actor="app"), loop
            )
            return future.result(timeout=300)

        def active() -> None:  # an open page keeps the daemon alive
            self.last_activity = time.monotonic()

        file = self.endpoint.links_file
        known = _read_links(file)
        port, key = known or (0, secrets.token_bytes(32))
        try:
            server = ViewServer(call, active, port)
        except OSError:
            log.info("port %s is taken: the older links are void", port)
            server, key = ViewServer(call, active), secrets.token_bytes(32)
        views.use_link_key(key)
        if (server.server_port, key) != known:
            try:  # a torn file only voids the older links
                fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with open(fd, "w", encoding="ascii") as handle:
                    json.dump({"port": server.server_port, "key": key.hex()}, handle)
            except OSError:
                log.warning("the links will not outlive this daemon", exc_info=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("views served on port %s", server.server_port)
        return server

    def hello(self, params: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
        theirs = params.get("protocol")
        if theirs != protocol.PROTOCOL:
            # Only a newer client makes the daemon give way. An older one is refused: it cannot
            # drive a newer daemon, and the user upgrades it.
            if isinstance(theirs, int) and theirs > protocol.PROTOCOL:
                self.draining = True
            raise TctError(
                ErrorCode.not_supported,
                f"the daemon speaks protocol {protocol.PROTOCOL}, the client {theirs}",
                "Update telcontar; a daemon of an older version stops once its jobs end.",
                {"daemon_protocol": protocol.PROTOCOL, "client_protocol": theirs},
            )
        if params.get("version") != protocol.VERSION:
            log.info("client %s runs version %s", params.get("client"), params.get("version"))
        session["hello"] = True
        session["client"] = _client_name(params.get("client"))
        return self.info() | {"read_only_methods": self.read_only_methods()}

    def subscribe(self, writer: asyncio.StreamWriter, session: dict[str, Any]) -> dict[str, Any]:
        if session["listener"] is None:

            def push(event: dict[str, Any]) -> None:
                if not writer.is_closing():
                    writer.write(
                        protocol.encode({"jsonrpc": "2.0", "method": "event", "params": event})
                    )

            session["listener"] = push
            self.engine.add_listener(push)
        return {"subscribed": True}

    # -- lifecycle --------------------------------------------------------------------------

    async def watch_idle(self) -> None:
        tick = min(0.2, self.idle_timeout / 4)
        before = time.monotonic()
        while not self.stopping.is_set():
            await asyncio.sleep(tick)
            gap, before = time.monotonic() - before, time.monotonic()
            if gap > SLEEP_S:  # an open page could not say that it is there
                self.last_activity += gap
            if self.watchers is not None:
                self.watchers.sync()  # a base opened since the last tick gets its watcher
            if self.active_jobs:
                self.last_activity = time.monotonic()
            elif self.draining:
                log.info("drained, stopping for an upgrade")
                self.stopping.set()
            elif not self.clients and time.monotonic() - self.last_activity >= self.idle_timeout:
                log.info("idle for %.1f s, stopping", self.idle_timeout)
                self.stopping.set()

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        self.engine.bind_loop(loop)
        if sys.platform != "win32":
            loop.add_signal_handler(signal.SIGTERM, self.stopping.set)
        close_listener = await transport.serve(self.endpoint.address, self.handle)
        self.endpoint.pid_file.write_text(str(os.getpid()), encoding="ascii")
        self.last_activity = time.monotonic()
        log.info(
            "started pid=%s in_job=%s protocol=%s", os.getpid(), in_job_object(), protocol.PROTOCOL
        )
        watcher = asyncio.create_task(self.watch_idle())
        try:
            if self.endpoint.links_file.is_file():
                self.views = self._start_views()
            await self.stopping.wait()
        finally:
            close_listener()
            for writer in list(self.clients):
                writer.close()
            watcher.cancel()
            if self.views is not None:
                await asyncio.to_thread(self.views.shutdown)
                self.views.server_close()
            if self.watchers is not None:
                await self.watchers.aclose()
            # Interrupted jobs keep their checkpoint and resume when their base opens next.
            await self.engine.aclose(interrupt=True)
            self.endpoint.pid_file.write_text(
                "", encoding="ascii"
            )  # no deletion API: empty means none
            log.info("stopped pid=%s", os.getpid())


def _read_links(file: Path) -> tuple[int, bytes] | None:
    """The port and the key of the links given before."""
    try:
        found = json.loads(file.read_text(encoding="ascii"))
        port, key = int(found["port"]), bytes.fromhex(found["key"])
        if 1024 <= port <= 65535 and len(key) == 32:
            return port, key
    except OSError, ValueError, KeyError, TypeError:
        pass
    return None


def _require_absolute(method: str, params: dict[str, Any]) -> None:
    """Refuse a relative path or base reference: the daemon cannot know the client's folder."""
    path = params.get("path")
    if method in PATH_METHODS and isinstance(path, str) and not os.path.isabs(path):
        if not is_ulid(path.upper()):
            raise TctError(
                ErrorCode.invalid_argument,
                f"`path` must be absolute, got {path!r}",
                "The daemon does not share the working folder of the client.",
            )
    kb = params.get("kb")
    if isinstance(kb, str) and not os.path.isabs(kb) and not is_ulid(kb.upper()):
        raise TctError(
            ErrorCode.invalid_argument,
            f"`kb` must be a base id or an absolute path, got {kb!r}",
            "The daemon does not share the working folder of the client.",
        )


def refresh(home: TctHome) -> None:
    """The first start after an update brings the installed skills up to date. Never blocks a start."""
    from telcontar.install.manage import refresh_skills

    try:
        if written := refresh_skills(home):
            log.info("updated %d skill(s) to this version", len(written))
    except OSError:
        log.warning("the skills could not be updated", exc_info=True)


def run(home: TctHome, *, user_home: Path | None = None, idle_timeout: float | None = None) -> int:
    """Run the daemon of ``home`` in this process until it stops. Return the exit code."""
    endpoint = resolve(home)
    ensure_private_dir(endpoint.daemon_dir)
    handler = RotatingFileHandler(
        endpoint.log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(LogFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    lock = FileLock(endpoint.daemon_lock)
    # The previous daemon may still be stopping: it gives its jobs 5 s. Less than a client waits (20 s).
    if not lock.acquire(timeout=LOCK_WAIT_S):
        log.info("another daemon holds the lock, exiting")
        return 0
    try:
        engine = Engine(home, job_store=RoutingJobStore(), user_home=user_home, auto_resume=True)
        refresh(home)
        timeout = idle_timeout if idle_timeout is not None else engine.config.daemon.idle_timeout
        asyncio.run(Daemon(endpoint, engine, timeout).run())
    except Exception:
        log.exception("the daemon crashed")
        return 1
    finally:
        lock.release()
    return 0
