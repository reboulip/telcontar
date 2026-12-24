"""Listen and connect over a Unix socket or a Windows named pipe, with OS access control.

POSIX: the socket is ``0600`` in a ``0700`` folder, and both ends check the peer's uid
(``SO_PEERCRED`` on Linux). Windows: see ``_win32`` (owner-only DACL, no remote clients, and the
client checks who runs the server).
"""

from __future__ import annotations

import asyncio
import os
import secrets
import socket
import struct
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from telcontar.core.home import ensure_private_dir
from telcontar.daemon import protocol

Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]
Closer = Callable[[], None]


def peer_uid(writer: asyncio.StreamWriter) -> int | None:
    """UID of the other end of a Unix socket (Linux ``SO_PEERCRED``), else None."""
    sock = writer.get_extra_info("socket")
    if sock is None or not hasattr(socket, "SO_PEERCRED"):
        return None
    creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    uid: int = struct.unpack("3i", creds)[1]
    return uid


async def serve(address: str, handler: Handler) -> Closer:
    """Listen. Call only while holding ``daemon.lock``: an existing socket file is then stale."""
    if sys.platform == "win32":
        from telcontar.daemon import _win32

        return await _win32.serve_pipe(address, handler)
    return await _serve_unix(address, handler)


async def _serve_unix(address: str, handler: Handler) -> Closer:
    path = Path(address)
    ensure_private_dir(path.parent)

    async def guarded(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        uid = peer_uid(writer)
        if uid is not None and uid != os.getuid():
            writer.close()
            return
        await handler(reader, writer)

    # Nothing under telcontar/ may call a deletion API (MEC-18), so a stale socket from a daemon that
    # was killed is not removed: the new socket is bound beside it and renamed over it. Only called
    # while holding daemon.lock, so whatever is at ``address`` is stale. A closed daemon leaves its
    # socket file behind; connecting to it is refused, which a client reads as "nothing listens".
    old = os.umask(0o177)
    try:
        server = await asyncio.start_unix_server(
            guarded, path=_bind_path(address), limit=protocol.MAX_LINE
        )
    finally:
        os.umask(old)
    bound = server.sockets[0].getsockname()
    os.chmod(bound, 0o600)
    os.replace(bound, address)
    return server.close


def _bind_path(address: str) -> str:
    """A free name next to ``address``, short enough for ``sun_path`` (see ``MAX_SOCKET_PATH``)."""
    for _ in range(8):
        candidate = f"{address}.{secrets.token_hex(2)}"
        if not os.path.lexists(candidate):
            return candidate
    raise OSError(f"no free name next to {address}")


async def connect(address: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open the connection. Raise ``OSError`` when nothing listens, ``PermissionError`` when the
    other end is not this user's."""
    if sys.platform == "win32":
        from telcontar.daemon import _win32

        return await _win32.connect_pipe(address)
    reader, writer = await asyncio.open_unix_connection(address, limit=protocol.MAX_LINE)
    uid = peer_uid(writer)
    if uid is not None and uid != os.getuid():
        writer.close()
        raise PermissionError("the daemon socket belongs to another user")
    return reader, writer
