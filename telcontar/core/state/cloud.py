"""Cloud-only files (OneDrive, SharePoint): free the local copy that a scan had to download.

A scan must read every file it does not know, so a cloud placeholder is downloaded to be hashed.
Once the scan is done with it, the local copy can go back to the cloud: on Windows that means
setting the "unpinned" attribute (and clearing "pinned"), the same as ``attrib +U -P``. The content
is never changed or deleted, only the sync state of the local copy.

The scanner releases only files that were cloud-only when the scan started, and only if their
size and modification time are the same as when it hashed them. A file that was on disk before
the scan is never touched. A failure is reported by the scanner and never stops the scan.

``CloudPolicy`` is a small interface so tests use a fake. ``WindowsCloudPolicy`` needs ``ctypes``
and ``kernel32``: both are loaded when a file is released, never at import, so the module imports
on every OS. Nothing here was run against a real OneDrive folder (see the Phase 29 report).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Protocol

FILE_ATTRIBUTE_PINNED = 0x80000
FILE_ATTRIBUTE_UNPINNED = 0x100000
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF
_LONG_PATH = 259


class CloudPolicy(Protocol):
    """What the scanner may ask of the cloud sync client."""

    def release(self, path: Path) -> None:
        """Let the local copy of ``path`` go back to the cloud. Raise ``OSError`` on failure."""
        ...


class NullCloudPolicy:
    """Does nothing: every OS but Windows has no cloud placeholders in the walk."""

    def release(self, path: Path) -> None:
        return None


class WindowsCloudPolicy:
    """Set ``FILE_ATTRIBUTE_UNPINNED`` and clear ``FILE_ATTRIBUTE_PINNED``; keep the other bits."""

    def __init__(self, kernel32: Any = None) -> None:
        self._kernel32 = kernel32

    def _api(self) -> Any:
        if self._kernel32 is None:
            import ctypes
            from ctypes import wintypes

            kernel32 = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)
            kernel32.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetFileAttributesW.restype = wintypes.DWORD
            kernel32.SetFileAttributesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
            kernel32.SetFileAttributesW.restype = wintypes.BOOL
            self._kernel32 = kernel32
        return self._kernel32

    def release(self, path: Path) -> None:
        kernel32 = self._api()
        name = _extended(path)
        attributes = kernel32.GetFileAttributesW(name)
        if attributes in (INVALID_FILE_ATTRIBUTES, -1):
            raise OSError(f"cannot read the file attributes of {path.name}")
        wanted = (attributes | FILE_ATTRIBUTE_UNPINNED) & ~FILE_ATTRIBUTE_PINNED
        if wanted == attributes:
            return
        if not kernel32.SetFileAttributesW(name, wanted):
            raise OSError(f"cannot change the sync state of {path.name}")


def _extended(path: Path) -> str:
    """The path as a string, with the ``\\\\?\\`` prefix when it is too long for the old API."""
    text = str(path)
    if len(text) > _LONG_PATH and not text.startswith("\\\\"):
        return "\\\\?\\" + text
    return text


def default_cloud_policy() -> CloudPolicy:
    """The policy for this OS: Windows releases, everything else does nothing."""
    return WindowsCloudPolicy() if sys.platform == "win32" else NullCloudPolicy()
