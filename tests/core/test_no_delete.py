"""Never delete (safety-policy acceptance 2, brought forward from Phase 32).

No code under ``telcontar/`` may call a deletion API. Clutter goes to the trash folder, repairs
copy first, and rewrites go through a temporary file and ``os.replace``. The allow-list is
the purge module (``tct purge``) and the uninstall module (telcontar's own files in a runtime) delete.
"""

from __future__ import annotations

import ast
from pathlib import Path

import telcontar

PACKAGE_DIR = Path(telcontar.__file__).parent
ALLOWED: frozenset[str] = frozenset(
    {"core/repository/purge.py", "install/uninstall.py"}
)  # relative to telcontar/

OS_DELETERS = {"remove", "unlink", "rmdir", "removedirs"}
SHUTIL_DELETERS = {"rmtree", "move"}  # move copies, then removes the source across volumes
ANY_RECEIVER_DELETERS = {"unlink", "rmdir"}  # Path.unlink / Path.rmdir, whatever the receiver


def deletions(source: str) -> list[tuple[int, str]]:
    """Every use of a deletion API in ``source``, as ``(line, description)``."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module in ("os", "shutil"):
            banned = OS_DELETERS if node.module == "os" else SHUTIL_DELETERS
            found += [
                (node.lineno, f"from {node.module} import {a.name}")
                for a in node.names
                if a.name in banned
            ]
        elif isinstance(node, ast.Attribute):
            receiver = node.value.id if isinstance(node.value, ast.Name) else None
            if receiver == "os" and node.attr in OS_DELETERS:
                found.append((node.lineno, f"os.{node.attr}"))
            elif receiver == "shutil" and node.attr in SHUTIL_DELETERS:
                found.append((node.lineno, f"shutil.{node.attr}"))
            elif node.attr in ANY_RECEIVER_DELETERS:
                found.append((node.lineno, f".{node.attr}"))
    return found


def test_no_deletion_api_is_used_in_the_package() -> None:
    offenders = {}
    for path in PACKAGE_DIR.rglob("*.py"):
        name = path.relative_to(PACKAGE_DIR).as_posix()
        if name in ALLOWED:
            continue
        if found := deletions(path.read_text(encoding="utf-8")):
            offenders[name] = found
    assert offenders == {}


def test_the_detector_catches_every_form() -> None:
    forms = {
        "import os\nos.remove(p)": "os.remove",
        "import os\nos.unlink(p)": "os.unlink",
        "import os\nos.rmdir(p)": "os.rmdir",
        "import os\nos.removedirs(p)": "os.removedirs",
        "import shutil\nshutil.rmtree(p)": "shutil.rmtree",
        "import shutil\nshutil.move(a, b)": "shutil.move",
        "from shutil import move": "from shutil import move",
        "from pathlib import Path\nPath(p).unlink()": ".unlink",
        "p.rmdir()": ".rmdir",
        "from os import remove": "from os import remove",
        "from os import unlink as u": "from os import unlink",
        "from shutil import rmtree": "from shutil import rmtree",
    }
    for source, description in forms.items():
        assert description in [d for _, d in deletions(source)], source


def test_the_detector_leaves_harmless_code_alone() -> None:
    harmless = (
        "import os\n"
        "items = [1, 2]\n"
        "items.remove(1)\n"
        "os.replace(a, b)\n"
        "name = 'unlink'\n"
        "def unlink_later(): pass\n"
        "unlink_later()\n"
    )
    assert deletions(harmless) == []
