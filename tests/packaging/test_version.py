"""The MSI and MCPB versions of the Windows packages (packaging/windows/version.py)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "version.py"
# Loaded by path: the folder name "packaging" is also the name of an installed library.
_spec = importlib.util.spec_from_file_location("windows_version", SCRIPT)
assert _spec and _spec.loader
version = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(version)


@pytest.mark.parametrize(
    ("pep440", "msi", "mcpb"),
    [
        ("2.0.0.dev0", "2.0.0", "2.0.0-dev.0"),
        ("2.0.0a1", "2.0.101", "2.0.0-a.1"),
        ("2.0.0b2", "2.0.202", "2.0.0-b.2"),
        ("2.0.0rc1", "2.0.301", "2.0.0-rc.1"),
        ("2.0.0", "2.0.900", "2.0.0"),
        ("2.0.1", "2.0.1900", "2.0.1"),
        ("2.1.0rc12", "2.1.312", "2.1.0-rc.12"),
    ],
)
def test_versions(pep440: str, msi: str, mcpb: str) -> None:
    assert version.msi_version(pep440) == msi
    assert version.mcpb_version(pep440) == mcpb


def test_msi_versions_keep_the_release_order() -> None:
    order = ["2.0.0.dev0", "2.0.0a1", "2.0.0a2", "2.0.0b1", "2.0.0rc1", "2.0.0", "2.0.1a1", "2.0.1"]
    built = [tuple(int(p) for p in version.msi_version(v).split(".")) for v in order]
    assert built == sorted(built) and len(set(built)) == len(built)


@pytest.mark.parametrize(
    "bad", ["2.0", "2.0.0.post1", "2.0.0+local", "2.0.0rc100", "256.0.0", "2.0.66", "v2.0.0"]
)
def test_what_an_msi_version_cannot_hold_is_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        version.msi_version(bad)


def test_the_script_prints_the_lines_of_the_workflow() -> None:
    out = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, check=True
    ).stdout
    lines = dict(line.split("=", 1) for line in out.splitlines())
    pyproject = tomllib.loads((SCRIPT.parents[2] / "pyproject.toml").read_text(encoding="utf-8"))
    current = pyproject["project"]["version"]
    assert lines == {
        "version": current,
        "msi": version.msi_version(current),
        "mcpb": version.mcpb_version(current),
    }


def test_issue_form_offers_the_released_versions() -> None:
    root = Path(__file__).parents[2]
    form = yaml.safe_load((root / ".github/ISSUE_TEMPLATE/report.yml").read_text("utf-8"))
    field = next(f["attributes"] for f in form["body"] if f.get("id") == "version")
    project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]
    # A shallow CI clone has no tags: the first assert still catches a forgotten bump.
    tags = subprocess.run(
        ["git", "tag", "--list", "v*"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split()

    assert field["options"][field["default"]] == project["version"]
    assert {t.removeprefix("v") for t in tags} <= set(field["options"])
