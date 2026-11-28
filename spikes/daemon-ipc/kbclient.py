"""KbClient: the single interface every facade uses (ADR-27)."""

from __future__ import annotations

import asyncio
import itertools
import time
from collections.abc import AsyncIterator
from typing import Any, Protocol

import endpoint as ep
import protocol
import transport
from core import Core
from protocol import RpcError
from spawn import start_daemon
from startlock import FileLock

START_TIMEOUT = 5.0  # specs/daemon-cli.md: wait up to 5 s for the handshake
# Safe to send twice. A write is never resent: the daemon may already have applied it.
READ_ONLY = frozenset({"rpc.ping", "kb.status", "job.status", "daemon.status"})


class KbClient(Protocol):
    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any: ...
    async def job_start(self, **params: Any) -> str: ...
    async def job_status(self, job_id: str) -> dict[str, Any]: ...
    async def job_cancel(self, job_id: str) -> dict[str, Any]: ...
    def subscribe(self) -> AsyncIterator[dict[str, Any]]: ...
    async def aclose(self) -> None: ...


class _JobMethods:
    async def job_start(self, **params: Any) -> str:
        return (await self.call("job.start", params))["job_id"]

    async def job_status(self, job_id: str) -> dict[str, Any]:
        return await self.call("job.status", {"job_id": job_id})

    async def job_cancel(self, job_id: str) -> dict[str, Any]:
        return await self.call("job.cancel", {"job_id": job_id})


class InProcessClient(_JobMethods):
    """Runs the core inside the caller: tests and the CLI before a daemon exists."""

    def __init__(self, core: Core) -> None:
        self.core = core

    @classmethod
    async def open(cls, endpoint: ep.Endpoint) -> InProcessClient:
        core = Core(endpoint.db)
        await core.open()
        return cls(core)

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        return await self.core.dispatch(method, params or {})

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.core.listeners.add(queue.put_nowait)
        try:
            while True:
                yield await queue.get()
        finally:
            self.core.listeners.discard(queue.put_nowait)

    async def aclose(self) -> None:
        await self.core.close()


class DaemonClient(_JobMethods):
    """Talks to the daemon, starting it on demand.

    When the connection is lost mid-call, a read is resent once on a new connection; a write
    raises, and the next call reconnects.
    """

    def __init__(self, endpoint: ep.Endpoint, autostart: bool = True) -> None:
        self.endpoint = endpoint
        self.autostart = autostart
        self.info: dict[str, Any] = {}
        self.launched: str | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._pump: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._ids = itertools.count(1)
        self._connecting = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return self._pump is not None and not self._pump.done()

    async def connect(self) -> dict[str, Any]:
        async with self._connecting:
            if self.connected:
                return self.info
            if await self._try_connect():
                return self.info
            if not self.autostart:
                raise ConnectionError("no daemon is running")
            await self._start_and_connect()
            return self.info

    async def _start_and_connect(self) -> None:
        ep.private_dir(self.endpoint.daemon_dir)
        lock = FileLock(self.endpoint.start_lock)
        if not await asyncio.to_thread(lock.acquire, START_TIMEOUT * 2):
            raise TimeoutError("could not take the start lock")
        try:
            if await self._try_connect():  # somebody else started it while we waited
                return
            self.launched = start_daemon(self.endpoint)
            deadline = time.monotonic() + START_TIMEOUT
            while time.monotonic() < deadline:
                if await self._try_connect():
                    return
                await asyncio.sleep(0.02)
            raise TimeoutError(f"no handshake from the daemon within {START_TIMEOUT} s")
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
        try:
            async with asyncio.timeout(START_TIMEOUT):
                self.info = await self._send("rpc.hello", {"protocol": protocol.PROTOCOL})
        except (ConnectionError, OSError, TimeoutError):  # daemon was just stopping
            await self.aclose()
            return False
        return True

    async def _read(self, reader: asyncio.StreamReader) -> None:
        try:
            while line := await reader.readline():
                message = protocol.decode(line)
                if message.get("method") == "event":
                    self._events.put_nowait(message["params"])
                    continue
                future = self._pending.pop(message.get("id"), None)
                if future is None or future.done():
                    continue
                if "error" in message:
                    future.set_exception(RpcError.from_wire(message["error"]))
                else:
                    future.set_result(message["result"])
        except (ConnectionError, OSError, ValueError):
            pass
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("daemon connection lost"))
            self._pending.clear()
            self._events.put_nowait(None)

    async def _send(self, method: str, params: dict[str, Any]) -> Any:
        assert self._writer is not None
        request_id = next(self._ids)
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        request = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        self._writer.write(protocol.encode(request))
        await self._writer.drain()
        return await future

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        if not self.connected:
            await self.connect()
        used = self._writer
        try:
            return await self._send(method, params or {})
        except ConnectionError:
            if self._writer is used:  # not already replaced by a concurrent call
                await self.aclose()
            if method not in READ_ONLY:
                raise
            await self.connect()
            return await self._send(method, params or {})

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        await self.call("events.subscribe")
        while (event := await self._events.get()) is not None:
            yield event

    async def aclose(self) -> None:
        if self._writer is not None:
            self._writer.close()
        if self._pump is not None:
            self._pump.cancel()
            await asyncio.gather(self._pump, return_exceptions=True)
        self._writer = None
        self._pump = None
        self._events = asyncio.Queue()
