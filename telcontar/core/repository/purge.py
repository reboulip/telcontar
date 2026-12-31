"""``tct purge``: the one place in the package that deletes anything.

It removes whole trash batches (``.tct/bin/<batch>/``) that the user chose. Nothing else may delete:
``tests/core/test_no_delete.py`` allows this module and no other. A batch name is one folder name
(no separator, no ``..``); a link is never followed or removed through.
"""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.layout import Layout


def batch_path(layout: Layout, name: str) -> Path:
    """The folder of batch ``name``, or ``invalid_argument`` if it is not a plain batch name."""
    if not name or name in (".", "..") or any(sep in name for sep in ("/", "\\", "\x00")):
        raise TctError(ErrorCode.invalid_argument, f"{name!r} is not a trash batch name")
    return layout.bin / name


def count_files(layout: Layout, name: str) -> int:
    """How many files of the user a batch holds (its own list of them, ``manifest.json``, left out)."""
    path = batch_path(layout, name)
    listed = (path / "manifest.json").is_file()
    return sum(len(files) for _, _, files in os.walk(path)) - listed


def purge_batch(layout: Layout, name: str) -> int:
    """Remove one batch for good and return how many files it held."""
    path = batch_path(layout, name)
    if path.is_symlink() or not path.is_dir():
        raise TctError(
            ErrorCode.invalid_argument,
            f"there is no trash batch {name!r}",
            "List the batches with `tct purge --list`.",
        )
    count = count_files(layout, name)
    # The list of the batch goes last: a file in use can stop this half way, and what is left must
    # keep its date and its way back.
    for entry in path.iterdir():
        if entry.is_dir() and not entry.is_symlink() and not entry.is_junction():
            shutil.rmtree(entry, onexc=_clear_read_only)
    shutil.rmtree(path, onexc=_clear_read_only)
    return count


def _clear_read_only(function: Callable[..., Any], path: str, error: BaseException) -> None:
    """Windows keeps read-only files from being removed: clear the flag and try once more."""
    os.chmod(path, stat.S_IWRITE)
    function(path)
