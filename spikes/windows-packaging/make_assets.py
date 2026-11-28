"""Regenerate the placeholder MSIX logos (flat squares, standard library only)."""

import struct
import zlib
from pathlib import Path

SIZES = {"StoreLogo": 50, "Square44x44Logo": 44, "Square150x150Logo": 150}
OUTER, INNER = (31, 41, 55, 255), (209, 213, 219, 255)


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(size: int) -> bytes:
    low, high = size // 4, size - size // 4
    rows = b""
    for y in range(size):
        rows += b"\x00"  # filter: none
        for x in range(size):
            rows += bytes(INNER if low <= x < high and low <= y < high else OUTER)
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def main() -> None:
    folder = Path(__file__).parent / "assets"
    folder.mkdir(exist_ok=True)
    for name, size in SIZES.items():
        (folder / f"{name}.png").write_bytes(png(size))


if __name__ == "__main__":
    main()
