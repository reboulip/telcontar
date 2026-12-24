"""TOML files: read with ``tomllib``, round-trip with ``tomlkit``.

Windows editors (Notepad) may save a UTF-8 BOM: both readers strip it. A write goes to a
temporary file first, then replaces the target, so a crash never leaves half a file.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.toml_document import TOMLDocument

from telcontar.core.errors import ErrorCode, TctError


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig")


def read_toml(path: Path, *, error_code: ErrorCode = ErrorCode.config_invalid) -> dict[str, Any]:
    """Parse a TOML file into plain data. A syntax or encoding error raises ``error_code``."""
    try:
        return tomllib.loads(_text(path))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise TctError(
            error_code,
            f"{path.name} is not valid TOML: {exc}",
            f"Fix or delete {path}.",
        ) from exc


def load_toml_document(
    path: Path, *, error_code: ErrorCode = ErrorCode.config_invalid
) -> TOMLDocument:
    """Parse a TOML file for editing: comments, order and unknown keys survive a rewrite."""
    try:
        return tomlkit.parse(_text(path))
    except (TOMLKitError, UnicodeDecodeError) as exc:
        raise TctError(
            error_code,
            f"{path.name} is not valid TOML: {exc}",
            f"Fix or delete {path}.",
        ) from exc


def dump_toml_document(path: Path, document: TOMLDocument) -> None:
    """Write a TOML document atomically (temporary file, then ``os.replace``)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as handle:
        handle.write(tomlkit.dumps(document).encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
