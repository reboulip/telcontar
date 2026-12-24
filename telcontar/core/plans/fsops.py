"""The file system acts of a plan, and nothing else: move without overwriting, make folders, write
a new file. No act here deletes (``tests/core/test_no_delete.py``).

``move_no_clobber`` is atomic and refuses an existing target. On Windows ``os.rename`` already
does that. On Linux it is ``renameat2(RENAME_NOREPLACE)``. Where that call is missing (an old libc,
musl, some network or FUSE file systems) it falls back to a check followed by ``os.rename``.
Another process can win the race in that window. A move to another volume is refused.
"""

from __future__ import annotations

import ctypes
import errno
import os
import sys
from collections.abc import Callable
from pathlib import Path

from telcontar.core.errors import ErrorCode, TctError

_AT_FDCWD = -100
_RENAME_NOREPLACE = 1


def _load_renameat2() -> Callable[[bytes, bytes], int] | None:
    if not sys.platform.startswith("linux"):
        return None
    try:
        function = ctypes.CDLL(None, use_errno=True).renameat2
    except (OSError, AttributeError):
        return None
    function.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    function.restype = ctypes.c_int
    return lambda src, dst: int(function(_AT_FDCWD, src, _AT_FDCWD, dst, _RENAME_NOREPLACE))


_RENAMEAT2 = _load_renameat2()


def move_no_clobber(source: Path, target: Path) -> None:
    """Rename ``source`` to ``target``. Raise ``FileExistsError`` if ``target`` exists.

    A move across volumes raises ``TctError(not_supported)``: the copy-and-delete it would need is
    a deletion, and only the purge module deletes.
    """
    try:
        _rename(source, target)
    except OSError as exc:
        if exc.errno == errno.EXDEV:
            raise TctError(
                ErrorCode.not_supported,
                f"{source.name!r} is on another volume than its destination",
                "Move it by hand, or choose a destination on the same volume.",
            ) from None
        raise


def _rename(source: Path, target: Path) -> None:
    if _RENAMEAT2 is not None:
        if _RENAMEAT2(os.fsencode(source), os.fsencode(target)) == 0:
            return
        code = ctypes.get_errno()
        if code in (errno.EEXIST, errno.ENOTEMPTY):
            raise FileExistsError(code, os.strerror(code), os.fspath(target))
        if code not in (errno.ENOSYS, errno.EINVAL):
            # both ends named, as os.rename does
            raise OSError(code, os.strerror(code), os.fspath(source), None, os.fspath(target))
    # shortcut: a check then a rename leaves a small window; used only where renameat2 is missing
    if os.path.lexists(target):
        raise FileExistsError(errno.EEXIST, "file exists", os.fspath(target))
    os.rename(source, target)


def missing_dirs(folder: Path, stop_at: Path) -> list[Path]:
    """The folders ``make_dirs`` would create, outermost first."""
    missing: list[Path] = []
    current = folder
    while current != stop_at and not os.path.lexists(current):
        missing.append(current)
        current = current.parent
    return missing[::-1]


def make_dirs(folder: Path, stop_at: Path) -> list[Path]:
    """Create ``folder`` and the missing folders above it (never ``stop_at`` or above).

    Returns the folders it created, outermost first, so that an undo can set them aside.
    """
    created = missing_dirs(folder, stop_at)
    for path in created:
        path.mkdir()
    return created


def write_new(path: Path, payload: bytes) -> None:
    """Create ``path`` with ``payload``. Raise ``FileExistsError`` if it exists (never overwrites)."""
    with path.open("xb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
