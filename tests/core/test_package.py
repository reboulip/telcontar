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
