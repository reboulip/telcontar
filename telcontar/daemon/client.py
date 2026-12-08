"""``DaemonClient``: a ``KbClient`` that talks to the local daemon, starting it on demand.

Connection is lazy: nothing happens until the first call. Starting takes the start lock, launches
the daemon and waits up to ``START_TIMEOUT`` (20 s) for the handshake. When the connection is lost during a call, a
read-only method is resent once on a new connection; a write raises ``daemon_unavailable`` (the
daemon may already have applied it: look at the state before retrying). Which methods are
read-only comes from the daemon's hello reply, so this module never imports the command registry.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from telcontar.core.client import ClientBase
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome, ensure_private_dir
from telcontar.core.locks import FileLock
from telcontar.daemon import protocol, transport
from telcontar.daemon.endpoint import Endpoint, resolve
from telcontar.daemon.spawn import start_daemon

logger = logging.getLogger(__name__)


def start_timeout(value: str | None) -> float:
    """Seconds to wait for the handshake of a daemon just started: ``TCT_DAEMON_START_TIMEOUT``,
    else 20. Python starts in 5 to 6 s on a managed Windows PC (antivirus), and the daemon loads
    more than ``tct mcp`` does: the 5 s of the first design failed there (Gate G2)."""
    try:
        seconds = float(value) if value else 20.0
    except ValueError:
        return 20.0
    return seconds if seconds > 0 else 20.0


START_TIMEOUT = start_timeout(os.environ.get("TCT_DAEMON_START_TIMEOUT"))
# Safe to send twice before the hello reply says better (the daemon always lists its own).
FALLBACK_READ_ONLY = frozenset({"daemon.status", "job.status"})
RECONNECT_DELAYS = (0.1, 0.3, 1.0, 2.0)


class DaemonClient(ClientBase):
    def __init__(
        self,
        home: TctHome,
        *,
        user_home: Path | None = None,
        client: str = "cli",
        autostart: bool = True,
    ) -> None:
        self.home = home
        self.user_home = user_home
        self.client = client
        self.autostart = autostart
        self.info: dict[str, Any] = {}
        self.launched: str | None = None
        self._endpoint: Endpoint | None = None
        self._read_only = FALLBACK_READ_ONLY
        self._writer: asyncio.StreamWriter | None = None
        self._pump: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._subscribers: set[asyncio.Queue[dict[str, Any] | None]] = set()
        self._ids = itertools.count(1)
        self._connecting = asyncio.Lock()
        self._closed = False

    @property
    def endpoint(self) -> Endpoint:
        if self._endpoint is None:
            self._endpoint = resolve(self.home)
        return self._endpoint

    @property
    def connected(self) -> bool:
        return self._pump is not None and not self._pump.done()

    # -- connecting -------------------------------------------------------------------------

    async def connect(self) -> dict[str, Any]:
        """Connect now (starting the daemon if allowed). Return the hello reply."""
        async with self._connecting:
            if self.connected:
                return self.info
            try:
                if await self._try_connect():
                    return self.info
                if not self.autostart:
                    raise self._unavailable("no daemon is running")
                await self._start_and_connect()
            except PermissionError as exc:
                raise self._unavailable(str(exc)) from exc
            except (OSError, TimeoutError) as exc:
                raise self._unavailable(f"{type(exc).__name__}: {exc}") from exc
            return self.info

    def _unavailable(self, reason: str) -> TctError:
        return TctError(
            ErrorCode.daemon_unavailable,
            f"cannot reach the telcontar daemon: {reason}",
            f"Run `tct daemon --status`; the log is {self.endpoint.log_file}.",
        )

    async def _start_and_connect(self) -> None:
        endpoint = self.endpoint
        ensure_private_dir(endpoint.daemon_dir)
        lock = FileLock(endpoint.start_lock)
        if not await asyncio.to_thread(lock.acquire, START_TIMEOUT * 2):
            raise TimeoutError("could not take the start lock")
        try:
            if await self._try_connect():  # somebody else started it while we waited
                return
            self.launched = await asyncio.to_thread(start_daemon, endpoint, self.user_home)
            deadline = time.monotonic() + START_TIMEOUT
            while time.monotonic() < deadline:
                if await self._try_connect():
                    return
                await asyncio.sleep(0.02)
            raise TimeoutError(
                f"no handshake from the daemon within {START_TIMEOUT:g} s "
                "(a slow machine: set TCT_DAEMON_START_TIMEOUT to more seconds)"
            )
        finally:
            lock.release()

    async def _try_connect(self) -> bool:
        try:
            reader, writer = await transport.connect(self.endpoint.address)
        except PermissionError:
            raise
        except (OSError, TimeoutError):
            return False
        self._writer = writer
        self._pump = asyncio.create_task(self._read(reader))
        hello = {"protocol": protocol.PROTOCOL, "version": protocol.VERSION, "client": self.client}
        try:
            async with asyncio.timeout(START_TIMEOUT):
                self.info = await self._send("rpc.hello", hello)
        except (ConnectionError, OSError, TimeoutError):  # the daemon was just stopping
            await self._drop()
            return False
        except TctError:  # refused (an older client): do not stay half connected
            await self._drop()
            raise
        self._read_only = frozenset(self.info.get("read_only_methods") or FALLBACK_READ_ONLY)
        if self._subscribers:
            await self._send("events.subscribe", {})
        return True

    # -- the wire ---------------------------------------------------------------------------

    async def _read(self, reader: asyncio.StreamReader) -> None:
        try:
            while line := await reader.readline():
                message = protocol.decode(line)
                if message.get("method") == "event":
                    for queue in list(self._subscribers):
                        queue.put_nowait(message["params"])
                    continue
                reply_id = message.get("id")
                future = self._pending.pop(reply_id, None) if isinstance(reply_id, int) else None
                if future is None or future.done():
                    continue
                if "error" in message:
                    future.set_exception(protocol.error_from_wire(message["error"]))
                else:
                    future.set_result(message["result"])
        except (ConnectionError, OSError, ValueError):
            pass
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("the daemon connection was lost"))
            self._pending.clear()
            for queue in list(self._subscribers):
                queue.put_nowait(None)  # the subscriber reconnects

    async def _send(self, method: str, params: dict[str, Any]) -> Any:
        writer = self._writer
        if writer is None:
            raise ConnectionError("not connected")
        request_id = next(self._ids)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        request = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        try:
            data = protocol.encode(request)
        except (
            TypeError,
            ValueError,
        ) as exc:  # not JSON: refuse here, as the in-process client does
            self._pending.pop(request_id, None)
            raise TctError(
                ErrorCode.invalid_argument, f"the params are not JSON-serialisable: {exc}"
            ) from exc
        try:
            writer.write(data)
            await writer.drain()
        except (ConnectionError, OSError):
            self._pending.pop(request_id, None)
            raise ConnectionError("the daemon connection was lost") from None
        return await future

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.connected:
            await self.connect()
        used = self._writer
        try:
            result: dict[str, Any] = await self._send(method, params or {})
            return result
        except ConnectionError:
            if self._writer is used:  # not already replaced by a concurrent call
                await self._drop()
            if method not in self._read_only:
                raise TctError(
                    ErrorCode.daemon_unavailable,
                    f"the connection to the daemon dropped during {method}",
                    "The write may or may not have run: check `tct status`, then retry.",
                ) from None
            await self.connect()
            try:
                result = await self._send(method, params or {})
            except ConnectionError:
                raise self._unavailable("the connection dropped twice") from None
            return result

    # -- events -----------------------------------------------------------------------------

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        """Events of every base. After a daemon restart the first event is ``daemon.reconnected``,
        so a consumer knows to refresh what it shows."""
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._subscribers.add(queue)
        try:
            await self.call("events.subscribe")
            while True:
                event = await queue.get()
                if event is None:
                    if self._closed:
                        return
                    await self._resubscribe()
                    yield {"type": "daemon.reconnected", "kb": None}
                    continue
                yield event
        finally:
            self._subscribers.discard(queue)

    async def _resubscribe(self) -> None:
        for delay in RECONNECT_DELAYS:
            try:
                await self.connect()  # subscribes again as part of the handshake
                return
            except TctError:
                await asyncio.sleep(delay)
        await self.connect()

    # -- closing ----------------------------------------------------------------------------

    async def _drop(self) -> None:
        if self._writer is not None:
            self._writer.close()
        pump, self._pump = self._pump, None
        if pump is not None:
            pump.cancel()
            await asyncio.gather(pump, return_exceptions=True)
        self._writer = None

    async def aclose(self) -> None:
        """Disconnect. The daemon keeps running (it stops on its own when idle)."""
        self._closed = True
        await self._drop()
        for queue in list(self._subscribers):
            queue.put_nowait(None)

    async def __aenter__(self) -> DaemonClient:
        return self
