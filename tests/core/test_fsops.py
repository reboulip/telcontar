"""The file system acts of a plan: they never overwrite and never cross a volume."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from telcontar.core.plans import fsops


def test_a_move_refuses_an_existing_file_and_leaves_both(tmp_path: Path) -> None:
    (tmp_path / "a").write_text("A")
    (tmp_path / "b").write_text("B")
    with pytest.raises(FileExistsError):
        fsops.move_no_clobber(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "a").read_text() == "A" and (tmp_path / "b").read_text() == "B"


def test_a_move_refuses_an_existing_folder(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "x").write_text("x")
    with pytest.raises(FileExistsError):
        fsops.move_no_clobber(tmp_path / "a", tmp_path / "b")


def test_a_move_renames_a_file_and_a_folder(tmp_path: Path) -> None:
    (tmp_path / "f").write_text("F")
    fsops.move_no_clobber(tmp_path / "f", tmp_path / "g")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "x").write_text("x")
    fsops.move_no_clobber(tmp_path / "d", tmp_path / "e")
    assert (tmp_path / "g").read_text() == "F" and (tmp_path / "e" / "x").read_text() == "x"
    assert not (tmp_path / "f").exists() and not (tmp_path / "d").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="needs /dev/shm on another volume")
def test_a_move_to_another_volume_is_not_supported(tmp_path: Path) -> None:
    other = Path("/dev/shm")
    if not other.is_dir() or other.stat().st_dev == tmp_path.stat().st_dev:
        pytest.skip("no second volume here")
    (tmp_path / "f").write_text("F")
    from telcontar.core.errors import ErrorCode, TctError

    with pytest.raises(TctError) as caught:
        fsops.move_no_clobber(tmp_path / "f", other / "tct-fsops-test")
    assert caught.value.code == ErrorCode.not_supported
    assert (tmp_path / "f").read_text() == "F"


def test_make_dirs_reports_what_it_created_and_stops_at_the_root(tmp_path: Path) -> None:
    (tmp_path / "keep").mkdir()
    created = fsops.make_dirs(tmp_path / "keep" / "a" / "b", tmp_path)
    assert created == [tmp_path / "keep" / "a", tmp_path / "keep" / "a" / "b"]
    assert fsops.make_dirs(tmp_path / "keep" / "a" / "b", tmp_path) == []


def test_write_new_never_overwrites(tmp_path: Path) -> None:
    fsops.write_new(tmp_path / "n", b"one")
    with pytest.raises(FileExistsError):
        fsops.write_new(tmp_path / "n", b"two")
    assert (tmp_path / "n").read_bytes() == b"one"
