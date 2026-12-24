"""Scaffold of the 2.x package: imports, layering and test isolation."""

import ast
import importlib
import os
from pathlib import Path

import pytest

import telcontar

PACKAGE_DIR = Path(telcontar.__file__).parent
FORBIDDEN_IMPORTS = {"host", "server", "config", "benchmarks", "spikes", "tests"}


@pytest.mark.parametrize("name", ["core", "cli", "daemon", "mcp", "web", "agent"])
def test_subpackage_imports(name: str) -> None:
    importlib.import_module(f"telcontar.{name}")


def _imported_roots(path: Path) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_package_never_imports_1x_or_dev_code() -> None:
    offenders = {
        str(path.relative_to(PACKAGE_DIR)): sorted(bad)
        for path in PACKAGE_DIR.rglob("*.py")
        if (bad := _imported_roots(path) & FORBIDDEN_IMPORTS)
    }
    assert offenders == {}


def test_tct_home_is_isolated(tct_home: Path, tmp_path: Path) -> None:
    assert os.environ["TCT_HOME"] == str(tct_home)
    assert tct_home.is_relative_to(tmp_path)


def _modules() -> dict[str, ast.Module]:
    return {
        path.relative_to(PACKAGE_DIR).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
        for path in PACKAGE_DIR.rglob("*.py")
    }


def test_only_home_reads_the_tct_home_variable() -> None:
    offenders = [
        name
        for name, tree in _modules().items()
        if name != "core/home.py"
        and any(isinstance(n, ast.Constant) and n.value == "TCT_HOME" for n in ast.walk(tree))
    ]
    assert offenders == []


def test_only_home_uses_platformdirs() -> None:
    offenders = [
        name
        for name, path in (
            (p.relative_to(PACKAGE_DIR).as_posix(), p) for p in PACKAGE_DIR.rglob("*.py")
        )
        if name != "core/home.py" and "platformdirs" in _imported_roots(path)
    ]
    assert offenders == []


def _is_home_lookup(node: ast.AST) -> bool:
    """``Path.home()`` (also ``pathlib.Path.home()``) or any ``expanduser`` attribute."""
    if isinstance(node, ast.Attribute) and node.attr == "expanduser":
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        func = node.func
        target = func.value
        named_path = isinstance(target, ast.Name) and target.id == "Path"
        dotted_path = isinstance(target, ast.Attribute) and target.attr == "Path"
        return func.attr == "home" and (named_path or dotted_path)
    return False


def test_nothing_looks_up_the_home_directory_on_its_own() -> None:
    """``Path.home()`` and ``expanduser`` would bypass ``TCT_HOME`` and leak into real user dirs."""
    offenders = [
        f"{name}:{node.lineno}"
        for name, tree in _modules().items()
        if name != "core/home.py"
        for node in ast.walk(tree)
        if _is_home_lookup(node)
    ]
    assert offenders == []
