"""The right-click menu in the real Windows registry (``ci-windows.yml``). Every key goes under the
disposable ``HKCU\\<TCT_REGISTRY_ROOT>`` key the autouse fixture sets; it is removed afterwards."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from telcontar.core import winregistry
from telcontar.core.home import TctHome
from telcontar.install.explorer import ROOTS, install, keys, tree
from telcontar.install.uninstall import uninstall_explorer

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the real registry: Windows only")

TCT = r"C:\Program Files\telcontar\tct.exe"


def test_the_menu_round_trips_in_the_real_registry_under_the_test_root(tct_home: Path) -> None:
    home = TctHome(tct_home)
    root = os.environ[winregistry.ROOT_VAR]
    raw = winregistry.WindowsRegistry(None)  # unmapped: to see where the keys landed
    mapped = winregistry.make_registry()
    assert mapped is not None
    try:
        assert len(install(home, command=TCT).changes) == 18
        command = rf"{root}\HKCU\{ROOTS[0]}\shell\01-open\command"
        assert raw.get("HKCU", command, "") == f'"{TCT}" explorer open "%V"'
        wanted = keys(TCT, "en")
        for menu in ROOTS:
            assert tree(mapped, menu) == {k: v for k, v in wanted.items() if k.startswith(menu)}
        assert install(home, command=TCT).unchanged
        mapped.set("HKLM", r"Software\Policies\telcontar", "cap", 7)  # AM2a reads DWORDs
        assert mapped.get("HKLM", r"Software\Policies\telcontar", "cap") == 7
        assert uninstall_explorer(home).changes == [rf"remove HKCU\{menu}" for menu in ROOTS]
        assert raw.subkeys("HKCU", rf"{root}\HKCU\{ROOTS[0]}") == []
        assert raw.values("HKCU", rf"{root}\HKCU\{ROOTS[0]}") == {}
    finally:
        raw.delete_tree("HKCU", root)
    assert raw.subkeys("HKCU", root) == []
