"""The Unix socket: owner-only permissions and a clean restart over a stale socket."""

from __future__ import annotations

import asyncio
import shutil
import stat
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from telcontar.daemon import transport

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="unix socket")


@pytest.fixture
def socket_path() -> Iterator[str]:
    folder = Path(tempfile.mkdtemp(prefix="tct-"))
    yield str(folder / "sub" / "d.sock")
    shutil.rmtree(folder, ignore_errors=True)


async def _echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    writer.write(await reader.readline())
    await writer.drain()
    writer.close()


async def test_a_line_goes_through_and_the_socket_is_owner_only(socket_path: str) -> None:
    close = await transport.serve(socket_path, _echo)
    try:
        assert stat.S_IMODE(Path(socket_path).stat().st_mode) == 0o600
        assert stat.S_IMODE(Path(socket_path).parent.stat().st_mode) == 0o700
        reader, writer = await transport.connect(socket_path)
        writer.write(b"hello\n")
        assert await reader.readline() == b"hello\n"
        writer.close()
    finally:
        close()
    # No deletion API (MEC-18): the closed socket file stays, and a connection to it is refused.
    with pytest.raises(OSError):
        await transport.connect(socket_path)


async def test_a_stale_socket_file_is_replaced(socket_path: str) -> None:
    Path(socket_path).parent.mkdir(parents=True)
    Path(socket_path).write_bytes(b"")  # what a killed daemon leaves
    close = await transport.serve(socket_path, _echo)
    try:
        reader, writer = await transport.connect(socket_path)
        writer.write(b"x\n")
        assert await reader.readline() == b"x\n"
        writer.close()
    finally:
        close()


async def test_connecting_to_nothing_raises_oserror(socket_path: str) -> None:
    with pytest.raises(OSError):
        await transport.connect(socket_path)
