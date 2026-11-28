"""Listen and connect over a Unix socket or a Windows named pipe, with OS access control."""

from __future__ import annotations

import asyncio
import os
import socket
import struct
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import endpoint as ep
import protocol

Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]
Closer = Callable[[], None]

PIPE_REJECT_REMOTE_CLIENTS = 0x00000008


def peer_uid(writer: asyncio.StreamWriter) -> int | None:
    """UID of the other end of a Unix socket (Linux SO_PEERCRED), else None."""
    sock = writer.get_extra_info("socket")
    if sock is None or not hasattr(socket, "SO_PEERCRED"):
        return None
    creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", creds)[1]


async def serve(address: str, handler: Handler) -> Closer:
    if sys.platform == "win32":
        return await _serve_pipe(address, handler)
    return await _serve_unix(address, handler)


async def _serve_unix(address: str, handler: Handler) -> Closer:
    path = Path(address)
    ep.private_dir(path.parent)
    # Only called while holding daemon.lock, so an existing socket file is stale.
    path.unlink(missing_ok=True)

    async def guarded(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        uid = peer_uid(writer)
        if uid is not None and uid != os.getuid():
            writer.close()
            return
        await handler(reader, writer)

    old = os.umask(0o177)
    try:
        server = await asyncio.start_unix_server(guarded, path=address, limit=protocol.MAX_LINE)
    finally:
        os.umask(old)
    os.chmod(address, 0o600)

    def close() -> None:
        server.close()
        path.unlink(missing_ok=True)

    return close


def _owner_only_security_attributes():
    """SECURITY_ATTRIBUTES whose DACL has one ACE: full access for the current user SID."""
    import ntsecuritycon
    import win32security

    sid = win32security.ConvertStringSidToSid(ep.current_user_sid())
    dacl = win32security.ACL(256)  # the 64-byte default is tight
    dacl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, sid)
    descriptor = win32security.SECURITY_DESCRIPTOR()
    descriptor.SetSecurityDescriptorDacl(1, dacl, 0)
    attributes = win32security.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR = descriptor
    return attributes


async def _serve_pipe(address: str, handler: Handler) -> Closer:
    """Proactor pipe server with an explicit DACL.

    asyncio's PipeServer passes NULL security attributes (the default DACL lets Everyone read), so
    its handle factory is overridden. This relies on private CPython API.
    """
    from asyncio import windows_events, windows_utils

    import _winapi
    import win32pipe

    attributes = _owner_only_security_attributes()

    class OwnerOnlyPipeServer(windows_events.PipeServer):
        def _server_pipe_handle(self, first):
            if self.closed():
                return None
            flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
            if first:
                flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
            handle = win32pipe.CreateNamedPipe(
                self._address,
                flags,
                win32pipe.PIPE_TYPE_BYTE
                | win32pipe.PIPE_READMODE_BYTE
                | win32pipe.PIPE_WAIT
                | PIPE_REJECT_REMOTE_CLIENTS,
                win32pipe.PIPE_UNLIMITED_INSTANCES,
                windows_utils.BUFSIZE,
                windows_utils.BUFSIZE,
                0,
                attributes,
            )
            pipe = windows_utils.PipeHandle(handle.Detach())
            self._free_instances.add(pipe)
            return pipe

    def factory() -> asyncio.StreamReaderProtocol:
        reader = asyncio.StreamReader(limit=protocol.MAX_LINE)
        return asyncio.StreamReaderProtocol(reader, handler)

    loop = asyncio.get_running_loop()
    original = windows_events.PipeServer
    # start_serving_pipe builds the server before its first await, so the swap is not observable.
    windows_events.PipeServer = OwnerOnlyPipeServer
    try:
        [server] = await loop.start_serving_pipe(factory, address)
    finally:
        windows_events.PipeServer = original
    return server.close


async def connect(address: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Raise OSError when nothing listens."""
    if sys.platform == "win32":
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=protocol.MAX_LINE)
        proto = asyncio.StreamReaderProtocol(reader)
        async with asyncio.timeout(5):  # connect_pipe retries forever while the pipe is busy
            transport, _ = await loop.create_pipe_connection(lambda: proto, address)
        return reader, asyncio.StreamWriter(transport, proto, reader, loop)
    reader, writer = await asyncio.open_unix_connection(address, limit=protocol.MAX_LINE)
    uid = peer_uid(writer)
    if uid is not None and uid != os.getuid():
        writer.close()
        raise PermissionError("the daemon socket belongs to another user")
    return reader, writer
