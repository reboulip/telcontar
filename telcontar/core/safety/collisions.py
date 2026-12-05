"""Never overwrite (invariant 2): detect collisions and pick a free name.

Two names collide when they have the same ``collision_key``: Unicode NFC, then ``casefold``. This
holds on every OS, not only on Windows and macOS, because a base syncs between machines: a
Linux file ``Report.docx`` must block ``report.docx`` or the copy on a Windows laptop would
clobber it. A dangling symlink counts as taken (``Path.exists`` misses it; ``lexists`` does not).

TOCTOU: everything here is a check made *before* the act. The Phase 32 executor checks again at
apply time and creates with ``os.link`` or ``open(..., "xb")``; it must not trust ``os.rename``,
which overwrites silently on POSIX.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Collection
from enum import StrEnum
from pathlib import Path

from telcontar.core.errors import ErrorCode, TctError

MAX_SUFFIX = 10_000


class CollisionPolicy(StrEnum):
    suffix = "suffix"
    skip = "skip"
    fail = "fail"


def collision_key(name: str) -> str:
    """The key under which two names collide: NFC, then ``casefold``."""
    return unicodedata.normalize("NFC", name).casefold()


def is_taken(dest: Path, reserved: Collection[Path] = ()) -> bool:
    """True if ``dest`` exists, if a sibling collides with its name, or if a plan reserved it.

    ``reserved`` holds destinations a plan has already claimed but not yet created.
    """
    if os.path.lexists(dest):
        return True
    wanted = collision_key(dest.name)
    try:
        with os.scandir(dest.parent) as siblings:
            if any(collision_key(entry.name) == wanted for entry in siblings):
                return True
    except OSError:
        pass  # no such folder yet, or it cannot be listed: only ``lexists`` and ``reserved`` count
    key = collision_key(os.fspath(dest))
    return any(collision_key(os.fspath(path)) == key for path in reserved)


def _numbered(dest: Path, number: int, *, is_dir: bool) -> Path:
    if is_dir:
        return dest.with_name(f"{dest.name} ({number})")
    return dest.with_name(f"{dest.stem} ({number}){dest.suffix}")


def free_path(dest: Path, *, is_dir: bool = False, reserved: Collection[Path] = ()) -> Path:
    """``dest`` if it is free, else ``name (2)``, ``name (3)``...

    A folder takes the suffix after its whole name (``v1.2 (2)``). A file takes it before its last
    extension (``a.tar (2).gz``).
    """
    if not is_taken(dest, reserved):
        return dest
    for number in range(2, MAX_SUFFIX):
        candidate = _numbered(dest, number, is_dir=is_dir)
        if not is_taken(candidate, reserved):
            return candidate
    raise TctError(
        ErrorCode.path_exists,
        f"no free name found for {dest.name!r}",
        "Move or rename the files that block it.",
        {"path": os.fspath(dest)},
    )


def check_no_overwrite(dest: Path, reserved: Collection[Path] = ()) -> None:
    """Raise ``path_exists`` if ``dest`` is taken. Never clobber."""
    if is_taken(dest, reserved):
        raise TctError(
            ErrorCode.path_exists,
            f"the destination already exists: {dest.name!r}",
            "Pick another name, or use the suffix policy.",
            {"path": os.fspath(dest)},
        )


def resolve_collision(
    dest: Path,
    policy: CollisionPolicy,
    *,
    is_dir: bool = False,
    reserved: Collection[Path] = (),
) -> Path | None:
    """Apply a policy: the path to use, or ``None`` to skip the operation."""
    if policy is CollisionPolicy.suffix:
        return free_path(dest, is_dir=is_dir, reserved=reserved)
    if not is_taken(dest, reserved):
        return dest
    if policy is CollisionPolicy.skip:
        return None
    check_no_overwrite(dest, reserved)  # policy "fail": raises
    return None  # unreachable: check_no_overwrite raised
