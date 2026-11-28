"""Toy daemon: owns the base, serves JSON-RPC, stops when idle."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from typing import Any

import endpoint as ep
import protocol
import transport
from core import Core
from protocol import RpcError
from startlock import FileLock

log = logging.getLogger("tct-poc6")
DEFAULT_IDLE_TIMEOUT = 15 * 60.0


def in_job_object() -> bool | None:
    if sys.platform != "win32":
        return None
    import win32api
    import win32job

    return bool(win32job.IsProcessInJob(win32api.GetCurrentProcess(), None))


class Daemon:
    def __init__(self, endpoint: ep.Endpoint, idle_timeout: float) -> None:
        self.endpoint = endpoint
        self.idle_timeout = idle_timeout
        self.core = Core(endpoint.db)
        self.clients: set[asyncio.StreamWriter] = set()
        self.last_activity = time.monotonic()
        self.stopping = asyncio.Event()
        self.draining = False

    def info(self) -> dict[str, Any]:
        return {
            "pid": os.getpid(),
            "protocol": protocol.PROTOCOL,
            "version": protocol.VERSION,
            "endpoint": self.endpoint.address,
            "in_job_object": in_job_object(),
            "clients": len(self.clients),
        }

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.clients.add(writer)
        self.last_activity = time.monotonic()
        session: dict[str, Any] = {"hello": False, "listener": None}
        tasks: set[asyncio.Task[None]] = set()
        try:
            while line := await reader.readline():
                message = protocol.decode(line)
                task = asyncio.create_task(self.reply(message, writer, session))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
                if message.get("method") == "rpc.hello":
                    await task
        except (ConnectionError, ValueError, OSError) as exc:
            # ValueError covers bad JSON and a line over the 16 MiB cap.
            log.info("connection dropped: %s", type(exc).__name__)
        finally:
            # A request already received still completes: killing a client loses no write.
            await asyncio.gather(*tasks, return_exceptions=True)
            if session["listener"]:
                self.core.listeners.discard(session["listener"])
            self.clients.discard(writer)
            self.last_activity = time.monotonic()
            writer.close()

    async def reply(
        self, message: dict[str, Any], writer: asyncio.StreamWriter, session: dict[str, Any]
    ) -> None:
        method = message.get("method", "")
        response: dict[str, Any] = {"jsonrpc": "2.0", "id": message.get("id")}
        try:
            response["result"] = await self.call(
                method, message.get("params") or {}, writer, session
            )
        except RpcError as exc:
            response["error"] = exc.to_wire()
        except Exception as exc:
            log.exception("method %s failed", method)
            response["error"] = {"code": -32603, "message": type(exc).__name__}
        if not writer.is_closing():
            writer.write(protocol.encode(response))
            try:
                await writer.drain()
            except (ConnectionError, OSError):
                pass
        if method == "daemon.stop":
            self.stopping.set()

    async def call(
        self,
        method: str,
        params: dict[str, Any],
        writer: asyncio.StreamWriter,
        session: dict[str, Any],
    ) -> Any:
        if method == "rpc.hello":
            theirs = params.get("protocol")
            if theirs != protocol.PROTOCOL:
                # Only a newer client makes the daemon give way; an older one is just refused.
                if isinstance(theirs, int) and theirs > protocol.PROTOCOL:
                    self.draining = True
                raise RpcError(
                    "not_supported",
                    f"daemon speaks protocol {protocol.PROTOCOL}, client {theirs}",
                    "retry once the running jobs are finished",
                )
            session["hello"] = True
            return self.info()
        if not session["hello"]:
            raise RpcError("not_supported", "rpc.hello must come first")
        if method == "daemon.status":
            return self.info() | {"active_jobs": self.core.active_jobs}
        if method == "daemon.stop":
            return {"stopping": True}
        if method == "events.subscribe":
            if not session["listener"]:

                def push(event: dict[str, Any]) -> None:
                    if not writer.is_closing():
                        note = {"jsonrpc": "2.0", "method": "event", "params": event}
                        writer.write(protocol.encode(note))

                session["listener"] = push
                self.core.listeners.add(push)
            return {"subscribed": True}
        if method == "job.start" and self.draining:
            raise RpcError("not_supported", "daemon is draining for an upgrade", "retry shortly")
        return await self.core.dispatch(method, params)

    async def watch_idle(self) -> None:
        tick = min(0.2, self.idle_timeout / 4)
        while not self.stopping.is_set():
            await asyncio.sleep(tick)
            if self.core.active_jobs:
                self.last_activity = time.monotonic()
            elif self.draining:
                log.info("drained, stopping for upgrade")
                self.stopping.set()
            elif not self.clients and time.monotonic() - self.last_activity >= self.idle_timeout:
                log.info("idle for %.1f s, stopping", self.idle_timeout)
                self.stopping.set()

    async def run(self) -> None:
        await self.core.open()
        close_listener = await transport.serve(self.endpoint.address, self.handle)
        self.endpoint.pid_file.write_text(str(os.getpid()), encoding="ascii")
        self.last_activity = time.monotonic()
        log.info("started pid=%s in_job=%s", os.getpid(), in_job_object())
        watcher = asyncio.create_task(self.watch_idle())
        try:
            await self.stopping.wait()
        finally:
            close_listener()
            for writer in list(self.clients):
                writer.close()
            watcher.cancel()
            await self.core.close()
            self.endpoint.pid_file.unlink(missing_ok=True)
            log.info("stopped pid=%s", os.getpid())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--idle-timeout", type=float, default=DEFAULT_IDLE_TIMEOUT)
    args = parser.parse_args()
    endpoint = ep.resolve(args.home)
    ep.private_dir(endpoint.daemon_dir)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(process)d %(message)s",
        handlers=[RotatingFileHandler(endpoint.log_file, maxBytes=1_000_000, backupCount=1)],
    )
    lock = FileLock(endpoint.daemon_lock)
    # Wait a little: the previous daemon may still be checkpointing.
    if not lock.acquire(timeout=3):
        log.info("another daemon holds the lock, exiting")
        return 0
    try:
        asyncio.run(Daemon(endpoint, args.idle_timeout).run())
    except Exception:
        log.exception("daemon crashed")
        return 1
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
