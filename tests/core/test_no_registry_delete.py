"""Registry keys are deleted only by the uninstall module (the seam itself defines the call)."""

from __future__ import annotations

import ast
from pathlib import Path

import telcontar

PACKAGE_DIR = Path(telcontar.__file__).parent
ALLOWED = {"install/uninstall.py", "core/winregistry.py"}
DELETERS = {"delete_tree", "DeleteKey", "DeleteKeyEx", "DeleteValue", "delete_value"}


def registry_deletions(source: str) -> list[int]:
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Attribute) and node.attr in DELETERS
    ]


def test_only_the_uninstall_module_deletes_registry_keys() -> None:
    offenders = {
        name: lines
        for path in PACKAGE_DIR.rglob("*.py")
        if (name := path.relative_to(PACKAGE_DIR).as_posix()) not in ALLOWED
        and (lines := registry_deletions(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}


def test_the_detector_catches_the_calls() -> None:
    assert registry_deletions("registry.delete_tree(h, p)") == [1]
    assert registry_deletions("import winreg\nwinreg.DeleteKey(k, 'x')") == [2]
    assert registry_deletions("registry.read(h, p)") == []
