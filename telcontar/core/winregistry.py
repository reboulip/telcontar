"""The Windows registry behind one small seam: the Explorer verbs (AM1), the machine policy (AM2a).

``make_registry()`` gives the registry of this process, or ``None`` where there is none (not
Windows): the caller then reports ``not_supported``. Tests replace that one function with an
in-memory fake (``tests/support/registry.py``). With ``TCT_REGISTRY_ROOT`` set, every key of HKCU
and HKLM is mapped under ``HKCU\\<root>\\<hive>\\``: a test on Windows never touches a real key.

Paths are relative to the hive, with backslashes. The value name ``""`` is the key's default value.
Values are strings (``REG_SZ``) or integers (``REG_DWORD``); another kind reads as its ``repr``.
"""

from __future__ import annotations

import os
import sys
from typing import Literal, Protocol

ROOT_VAR = "TCT_REGISTRY_ROOT"
Hive = Literal["HKCU", "HKLM"]
Value = str | int


class Registry(Protocol):
    def get(self, hive: Hive, path: str, name: str) -> Value | None:
        """The value, or ``None`` when the key or the value is missing."""

    def set(self, hive: Hive, path: str, name: str, value: Value) -> None:
        """Write a value; the key and its parents are created."""

    def subkeys(self, hive: Hive, path: str) -> list[str]:
        """The names of the key's direct subkeys (none when the key is missing)."""

    def values(self, hive: Hive, path: str) -> dict[str, Value]:
        """The key's values by name (none when the key is missing)."""

    def delete_tree(self, hive: Hive, path: str) -> None:
        """Remove the key and everything under it. Only ``install/uninstall.py`` calls this."""


def make_registry() -> Registry | None:
    """The registry of this process, ``None`` off Windows. Tests replace this one function."""
    if sys.platform == "win32":
        return WindowsRegistry(os.environ.get(ROOT_VAR) or None)
    return None


if sys.platform == "win32":
    import winreg

    def _plain(data: object) -> Value:
        return data if isinstance(data, str | int) else repr(data)

    class WindowsRegistry:
        """``winreg``, with every key under ``HKCU\\<root>`` when a root is given (tests)."""

        def __init__(self, root: str | None) -> None:
            self.root = root

        def _key(self, hive: Hive, path: str) -> tuple[int, str]:
            if self.root:
                return winreg.HKEY_CURRENT_USER, f"{self.root}\\{hive}\\{path}"
            top = winreg.HKEY_CURRENT_USER if hive == "HKCU" else winreg.HKEY_LOCAL_MACHINE
            return top, path

        def get(self, hive: Hive, path: str, name: str) -> Value | None:
            try:
                with winreg.OpenKey(*self._key(hive, path)) as key:
                    return _plain(winreg.QueryValueEx(key, name)[0])
            except OSError:
                return None

        def set(self, hive: Hive, path: str, name: str, value: Value) -> None:
            kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
            with winreg.CreateKeyEx(*self._key(hive, path), 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, name, 0, kind, value)

        def subkeys(self, hive: Hive, path: str) -> list[str]:
            try:
                with winreg.OpenKey(*self._key(hive, path)) as key:
                    return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
            except OSError:
                return []

        def values(self, hive: Hive, path: str) -> dict[str, Value]:
            try:
                with winreg.OpenKey(*self._key(hive, path)) as key:
                    count = winreg.QueryInfoKey(key)[1]
                    listed = [winreg.EnumValue(key, i) for i in range(count)]
            except OSError:
                return {}
            return {name: _plain(data) for name, data, _kind in listed}

        def delete_tree(self, hive: Hive, path: str) -> None:
            for child in self.subkeys(hive, path):
                self.delete_tree(hive, f"{path}\\{child}")
            try:
                winreg.DeleteKey(*self._key(hive, path))
            except FileNotFoundError:
                pass
