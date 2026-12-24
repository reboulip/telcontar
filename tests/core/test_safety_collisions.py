"""No overwrite: collisions by NFC + casefold on every OS, numbered free names, policies."""

from __future__ import annotations

import tempfile
import unicodedata
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.safety import (
    CollisionPolicy,
    check_no_overwrite,
    collision_key,
    free_path,
    is_taken,
    resolve_collision,
)


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_key_is_nfc_then_casefold() -> None:
    nfd = unicodedata.normalize("NFD", "Café.docx")
    assert nfd != "Café.docx"
    assert collision_key(nfd) == collision_key("CAFÉ.DOCX") == collision_key("café.docx")
    assert collision_key("ß") == collision_key("SS")  # casefold, not lower


def test_a_missing_destination_is_free(tmp_path: Path) -> None:
    assert not is_taken(tmp_path / "new.txt")
    assert not is_taken(tmp_path / "no-such-folder" / "new.txt")


def test_an_existing_file_or_folder_is_taken(tmp_path: Path) -> None:
    _touch(tmp_path / "a.txt")
    (tmp_path / "d").mkdir()
    assert is_taken(tmp_path / "a.txt")
    assert is_taken(tmp_path / "d")


def test_a_name_that_differs_only_by_case_is_taken_on_every_os(tmp_path: Path) -> None:
    _touch(tmp_path / "Report.docx")
    assert is_taken(tmp_path / "report.docx")
    assert is_taken(tmp_path / "REPORT.DOCX")


def test_a_name_that_differs_only_by_unicode_form_is_taken(tmp_path: Path) -> None:
    _touch(tmp_path / unicodedata.normalize("NFC", "résumé.pdf"))
    assert is_taken(tmp_path / unicodedata.normalize("NFD", "résumé.pdf"))


def test_a_dangling_symlink_counts_as_taken(tmp_path: Path) -> None:
    link = tmp_path / "ghost"
    try:
        link.symlink_to(tmp_path / "nowhere")
    except OSError:
        pytest.skip("cannot create symlinks here")
    assert not link.exists()
    assert is_taken(link)


def test_a_destination_reserved_by_a_plan_is_taken(tmp_path: Path) -> None:
    claimed = tmp_path / "Moved.txt"
    assert not is_taken(tmp_path / "other.txt", reserved=[claimed])
    assert is_taken(tmp_path / "moved.TXT", reserved=[claimed])


def test_free_path_returns_a_free_destination_unchanged(tmp_path: Path) -> None:
    assert free_path(tmp_path / "a.txt") == tmp_path / "a.txt"


def test_files_are_numbered_before_their_last_extension(tmp_path: Path) -> None:
    _touch(tmp_path / "a.txt")
    assert free_path(tmp_path / "a.txt") == tmp_path / "a (2).txt"
    _touch(tmp_path / "a (2).txt")
    assert free_path(tmp_path / "a.txt") == tmp_path / "a (3).txt"
    _touch(tmp_path / "b.tar.gz")
    assert free_path(tmp_path / "b.tar.gz") == tmp_path / "b.tar (2).gz"
    _touch(tmp_path / "README")
    assert free_path(tmp_path / "README") == tmp_path / "README (2)"
    _touch(tmp_path / ".hidden")
    assert free_path(tmp_path / ".hidden") == tmp_path / ".hidden (2)"


def test_folders_are_numbered_after_their_whole_name(tmp_path: Path) -> None:
    (tmp_path / "v1.2").mkdir()
    assert free_path(tmp_path / "v1.2", is_dir=True) == tmp_path / "v1.2 (2)"


def test_numbering_skips_names_a_plan_already_claimed(tmp_path: Path) -> None:
    _touch(tmp_path / "a.txt")
    reserved = [tmp_path / "a (2).txt"]
    assert free_path(tmp_path / "a.txt", reserved=reserved) == tmp_path / "a (3).txt"


def test_check_no_overwrite_raises_path_exists(tmp_path: Path) -> None:
    check_no_overwrite(tmp_path / "free.txt")
    _touch(tmp_path / "taken.txt")
    with pytest.raises(TctError) as caught:
        check_no_overwrite(tmp_path / "TAKEN.txt")
    assert caught.value.code == ErrorCode.path_exists
    assert caught.value.data == {"path": str(tmp_path / "TAKEN.txt")}


def test_policies(tmp_path: Path) -> None:
    _touch(tmp_path / "a.txt")
    taken, free = tmp_path / "a.txt", tmp_path / "b.txt"
    assert resolve_collision(taken, CollisionPolicy.suffix) == tmp_path / "a (2).txt"
    assert resolve_collision(taken, CollisionPolicy.skip) is None
    with pytest.raises(TctError) as caught:
        resolve_collision(taken, CollisionPolicy.fail)
    assert caught.value.code == ErrorCode.path_exists
    for policy in CollisionPolicy:
        assert resolve_collision(free, policy) == free


@settings(max_examples=50, deadline=None)
@given(st.sets(st.sampled_from(["a.txt", "A.TXT", "a (2).txt", "a (3).txt", "b.txt", "a (4).TXT"])))
def test_a_free_path_is_never_a_taken_key(existing: set[str]) -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        created = set()
        for name in existing:
            if collision_key(name) not in created:  # a case-insensitive disk keeps one of them
                _touch(root / name)
                created.add(collision_key(name))
        chosen = free_path(root / "a.txt")
        assert collision_key(chosen.name) not in {
            collision_key(entry.name) for entry in root.iterdir()
        }
