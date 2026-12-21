"""The POSIX trust rules of the machine policy file, with stat results faked (no root needed)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from telcontar.core import machinepolicy

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the Windows rule is owner_sid")

FILE = Path("/etc/telcontar/policy.toml")


def trust(
    monkeypatch: pytest.MonkeyPatch, file: tuple[int, int], folder: tuple[int, int]
) -> str | None:
    found = {FILE: file, FILE.parent: folder}
    monkeypatch.setattr(
        Path,
        "stat",
        lambda self, **kw: SimpleNamespace(st_uid=found[self][0], st_mode=found[self][1]),
    )
    return machinepolicy.untrusted(FILE)


def test_a_root_file_in_a_root_folder_is_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    assert trust(monkeypatch, (0, 0o100644), (0, 0o040755)) is None


@pytest.mark.parametrize(
    ("file", "folder", "why"),
    [
        ((os.getuid() + 1000, 0o100644), (0, 0o040755), "is not owned by an administrator"),
        ((0, 0o100664), (0, 0o040755), "may be written by other users"),
        ((0, 0o100644), (1000, 0o040755), "sits in a folder an administrator does not own"),
        ((0, 0o100644), (0, 0o040777), "sits in a folder other users may write"),
    ],
)
def test_each_way_to_let_a_user_replace_the_file_is_untrusted(
    monkeypatch: pytest.MonkeyPatch, file: tuple[int, int], folder: tuple[int, int], why: str
) -> None:
    assert trust(monkeypatch, file, folder) == why


def test_a_sticky_shared_folder_keeps_the_file_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    assert trust(monkeypatch, (0, 0o100644), (0, 0o041777)) is None
