"""``.png`` with shapes and no text: the "nothing to extract" case. Built with zlib alone."""

from __future__ import annotations

import struct
import zlib

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.rng import rng_for

_WIDTH, _HEIGHT = 320, 200


def locate(spec: DocSpec) -> list[str]:
    return []


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def write(spec: DocSpec) -> bytes:
    rng = rng_for(0, "png", spec.image_seed)
    pixels = [bytearray(b"\xf4\xf4\xf6" * _WIDTH) for _ in range(_HEIGHT)]
    for _ in range(rng.randint(6, 14)):
        w, h = rng.randint(20, 160), rng.randint(10, 80)
        x, y = rng.randrange(_WIDTH - w), rng.randrange(_HEIGHT - h)
        colour = bytes(rng.randrange(40, 230) for _ in range(3))
        for row in pixels[y : y + h]:
            row[3 * x : 3 * (x + w)] = colour * w
    raw = b"".join(b"\x00" + bytes(row) for row in pixels)
    header = struct.pack(">IIBBBBB", _WIDTH, _HEIGHT, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(raw, 6))
        + _chunk(b"IEND", b"")
    )
