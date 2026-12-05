"""Path confinement (invariant 4): every path a tool or a plan touches stays inside the base.

``confine`` refuses, with ``path_outside_base``:

- any ``..`` segment (records and operations never need one);
- an absolute path that is not lexically under the base root;
- a path whose *resolved* form leaves the base: a symlink, a Windows junction, ``/tmp`` aliases
  and 8.3 short names are all handled by comparing ``resolve()`` results;
- any path with a component named ``.tct`` (the repository, the trash and nested bases are not
  writable through operations), also after resolution: ``docs/link -> ../.tct`` is caught;
- on Windows: drive-relative paths (``C:foo``), UNC and device paths (``\\\\?\\``, ``\\\\.\\``),
  a ``:`` in a component (alternate data stream) and a component that ends in a dot or a space
  (Windows treats it as another name).

It returns the **lexical** absolute path, so a caller acts on a link and not on its target. An
error never carries the target of a symlink in its message: only the path the caller passed.

TOCTOU: ``confine`` checks before the act. The executor of Phase 32 confines again at apply time.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from telcontar.core.errors import ErrorCode, TctError

RESERVED_NAME = ".tct"
Reason = Literal["outside", "dotdot", "symlink_escape", "reserved", "invalid"]

_REASON_TEXT: dict[str, str] = {
    "outside": "it is outside the base",
    "dotdot": "it contains a '..' segment",
    "symlink_escape": "a link in it leads outside the base",
    "reserved": "it is inside the reserved .tct folder",
    "invalid": "it is not a valid path inside the base",
}
_DRIVE_RELATIVE = re.compile(r"^[A-Za-z]:(?![\\/])")
_DRIVE_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")


@dataclass(frozen=True)
class BasePath:
    """A confined path: the lexical absolute path and its POSIX path relative to the base."""

    abs: Path
    rel: str


def _refuse(reason: Reason, raw: str) -> TctError:
    return TctError(
        ErrorCode.path_outside_base,
        f"path not allowed: {raw!r} ({_REASON_TEXT[reason]})",
        "Use a path inside the base folder.",
        {"path": raw, "reason": reason},
    )


def windows_path_problem(raw: str) -> Reason | None:
    """The Windows-only reason to refuse ``raw`` (checked on Windows; testable everywhere)."""
    if raw.startswith(("\\\\", "//")):
        return "invalid"  # UNC, device (\\.\) and extended-length (\\?\) paths
    if _DRIVE_RELATIVE.match(raw):
        return "invalid"
    rest = raw[2:] if _DRIVE_ABSOLUTE.match(raw) else raw
    for part in re.split(r"[\\/]", rest):
        if ":" in part:
            return "invalid"  # alternate data stream
        if part not in ("", ".", "..") and part.endswith((".", " ")):
            return "invalid"
    return None


def is_reserved(rel: str) -> bool:
    """True when any component of ``rel`` is ``.tct`` (case-insensitive)."""
    return any(part.casefold() == RESERVED_NAME for part in re.split(r"[\\/]", rel))


def _key(path: Path | str) -> str:
    return os.path.normcase(os.fspath(path))


def _within(child: Path | str, parent: Path | str) -> bool:
    try:
        return os.path.commonpath([_key(child), _key(parent)]) == _key(parent)
    except ValueError:  # different drives, or a mix of absolute and relative
        return False


def _lexical_relative(path: Path, roots: list[Path]) -> tuple[str, ...] | None:
    """The components of ``path`` below the first root that lexically contains it."""
    for root in roots:
        if _within(path, root):
            return tuple(Path(path).parts[len(Path(root).parts) :])
    return None


def confine(root: Path, path: str | os.PathLike[str], *, allow_reserved: bool = False) -> BasePath:
    """Return the lexical absolute path of ``path`` inside ``root``, or raise ``path_outside_base``."""
    raw = os.fspath(path)
    if not raw or "\x00" in raw:
        raise _refuse("invalid", raw)
    if sys.platform == "win32" and (problem := windows_path_problem(raw)):
        raise _refuse(problem, raw)

    root_abs = Path(os.path.abspath(root))
    root_real = root_abs.resolve()
    candidate = Path(raw)
    if ".." in candidate.parts:
        raise _refuse("dotdot", raw)

    if candidate.is_absolute():
        absolute = Path(os.path.abspath(candidate))
        parts = _lexical_relative(absolute, [root_abs, root_real])
        if parts is None:
            # The path may name the base through a link that is not the one ``root`` uses.
            parts = _lexical_relative(absolute.resolve(), [root_real])
        if parts is None:
            raise _refuse("outside", raw)
    else:
        parts = candidate.parts
    if not parts:
        raise _refuse("invalid", raw)  # the base itself is not a valid operand
    rel = PurePosixPath(*parts).as_posix()
    if not allow_reserved and is_reserved(rel):
        raise _refuse("reserved", raw)

    lexical = root_abs.joinpath(*parts)
    resolved = lexical.resolve(strict=False)
    if not _within(resolved, root_real):
        raise _refuse("symlink_escape", raw)
    if not allow_reserved and is_reserved(
        PurePosixPath(*resolved.relative_to(root_real).parts).as_posix()
        if _key(resolved) != _key(root_real)
        else ""
    ):
        raise _refuse("reserved", raw)
    return BasePath(lexical, rel)


def relative_posix(root: Path, abs_path: str | os.PathLike[str]) -> str:
    """The POSIX path of ``abs_path`` relative to ``root`` (for records). No link is followed."""
    raw = os.fspath(abs_path)
    root_abs = Path(os.path.abspath(root))
    parts = _lexical_relative(Path(os.path.abspath(raw)), [root_abs, root_abs.resolve()])
    if not parts:
        raise _refuse("outside", raw)
    return PurePosixPath(*parts).as_posix()
