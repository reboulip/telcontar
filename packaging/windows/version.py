"""The version strings of the Windows packages, from the PEP 440 version in ``pyproject.toml``.

    python packaging/windows/version.py   # version=, msi= and mcpb= lines, for $GITHUB_OUTPUT

MSI: ``major.minor.build``. Windows Installer compares only these three numbers (build at most
65535) and knows no pre-release, so the stage goes into the build number:
``patch*1000 + stage*100 + n`` with dev 0, a 1, b 2, rc 3, final 9
(2.0.0rc1 -> 2.0.301, 2.0.0 -> 2.0.900, 2.0.1 -> 2.0.1900).
MCPB: semver (2.0.0rc1 -> 2.0.0-rc.1). Standard library only: it also runs outside the project env.
"""

import re
import tomllib
from pathlib import Path

# The canonical forms this project releases; a post or local version is refused.
PATTERN = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+)|\.(dev)(\d+))?")
STAGES = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 9}


def _parts(version: str) -> tuple[int, int, int, str | None, int]:
    match = PATTERN.fullmatch(version)
    if match is None:
        raise ValueError(f"{version!r}: expected X.Y.Z, X.Y.ZaN, X.Y.ZbN, X.Y.ZrcN or X.Y.Z.devN")
    major, minor, patch, pre, pre_n, dev, dev_n = match.groups()
    return int(major), int(minor), int(patch), pre or dev, int(pre_n or dev_n or 0)


def msi_version(version: str) -> str:
    major, minor, patch, stage, n = _parts(version)
    build = patch * 1000 + STAGES[stage] * 100 + n
    if major > 255 or minor > 255 or n > 99 or build > 65535:
        raise ValueError(f"{version!r} does not fit an MSI version (major.minor.build)")
    return f"{major}.{minor}.{build}"


def mcpb_version(version: str) -> str:
    major, minor, patch, stage, n = _parts(version)
    core = f"{major}.{minor}.{patch}"
    # shortcut: "dev" sorts after "a", "b" and "rc" in semver (ASCII order); no dev build is released
    return f"{core}-{stage}.{n}" if stage else core


def main() -> None:
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    version = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    print(f"version={version}\nmsi={msi_version(version)}\nmcpb={mcpb_version(version)}")


if __name__ == "__main__":
    main()
