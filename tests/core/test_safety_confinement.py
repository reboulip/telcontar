"""Path confinement: lexical rules, links and junctions, the reserved ``.tct`` folder."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.safety import confine, is_reserved, relative_posix, windows_path_problem


@pytest.fixture
def base(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "a.txt").write_text("a", encoding="utf-8")
    return root


def _refused(root: Path, path: str, *, allow_reserved: bool = False) -> TctError:
    with pytest.raises(TctError) as caught:
        confine(root, path, allow_reserved=allow_reserved)
    assert caught.value.code == ErrorCode.path_outside_base
    return caught.value


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("cannot create symlinks here")


def test_a_relative_path_inside_the_base_is_accepted(base: Path) -> None:
    result = confine(base, "docs/a.txt")
    assert result.abs == base / "docs" / "a.txt"
    assert result.rel == "docs/a.txt"


def test_a_path_that_does_not_exist_yet_is_accepted(base: Path) -> None:
    assert confine(base, "new/folder/file.md").rel == "new/folder/file.md"


def test_an_absolute_path_inside_the_base_is_accepted(base: Path) -> None:
    result = confine(base, str(base / "docs" / "a.txt"))
    assert result.rel == "docs/a.txt"


def test_dot_segments_that_stay_put_are_folded(base: Path) -> None:
    assert confine(base, "docs/./a.txt").rel == "docs/a.txt"


@pytest.mark.parametrize("path", ["../x", "a/../b", "docs/..", "..", "docs/../../x"])
def test_any_dotdot_segment_is_refused(base: Path, path: str) -> None:
    error = _refused(base, path)
    assert error.data == {"path": path, "reason": "dotdot"}


def test_an_absolute_path_outside_the_base_is_refused(base: Path, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere" / "x.txt"
    assert _refused(base, str(outside)).data == {"path": str(outside), "reason": "outside"}
    sibling = tmp_path / "base-evil" / "x"  # shares a prefix with the base, but is not inside it
    assert _refused(base, str(sibling)).data == {"path": str(sibling), "reason": "outside"}


@pytest.mark.parametrize("path", ["", ".", "./", "bad\x00name"])
def test_empty_dot_and_nul_are_invalid(base: Path, path: str) -> None:
    assert _refused(base, path).data == {"path": path, "reason": "invalid"}


def test_the_base_itself_is_not_an_operand(base: Path) -> None:
    assert _refused(base, str(base)).data is not None


@pytest.mark.parametrize("path", [".tct", ".tct/records/x.jsonl", "a/.TCT/b", "docs/.Tct"])
def test_the_reserved_folder_is_refused_at_any_depth(base: Path, path: str) -> None:
    assert _refused(base, path).data == {"path": path, "reason": "reserved"}


def test_the_reserved_folder_can_be_allowed_explicitly(base: Path) -> None:
    assert confine(base, ".tct/records/x.jsonl", allow_reserved=True).rel == ".tct/records/x.jsonl"


def test_a_name_that_only_contains_tct_is_not_reserved(base: Path) -> None:
    assert confine(base, "docs/.tctignore").rel == "docs/.tctignore"
    assert confine(base, "my.tct/x").rel == "my.tct/x"
    assert is_reserved("a/.tct/b") and not is_reserved("a/tct/b")


def test_a_link_that_leaves_the_base_is_refused_without_naming_its_target(
    base: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "secret-outside"
    outside.mkdir()
    (outside / "x.txt").write_text("secret", encoding="utf-8")
    _symlink(base / "docs" / "escape", outside)
    for path in ("docs/escape", "docs/escape/x.txt", "docs/escape/new.txt"):
        error = _refused(base, path)
        assert error.data == {"path": path, "reason": "symlink_escape"}
        assert "secret-outside" not in error.message + error.hint + str(error.data)


def test_a_link_that_stays_inside_is_accepted_and_returned_lexically(base: Path) -> None:
    _symlink(base / "alias", base / "docs")
    result = confine(base, "alias/a.txt")
    assert result.abs == base / "alias" / "a.txt"  # the link path, not the target
    assert result.rel == "alias/a.txt"


def test_a_link_into_the_reserved_folder_is_refused(base: Path) -> None:
    (base / ".tct").mkdir()
    _symlink(base / "docs" / "sneak", base / ".tct")
    assert _refused(base, "docs/sneak/records").data == {
        "path": "docs/sneak/records",
        "reason": "reserved",
    }


def test_a_base_reached_through_a_link_alias_still_confines(tmp_path: Path) -> None:
    real = tmp_path / "real"
    (real / "docs").mkdir(parents=True)
    alias = tmp_path / "alias"
    _symlink(alias, real)
    assert confine(alias, str(real / "docs" / "a.txt")).rel == "docs/a.txt"
    assert confine(real, str(alias / "docs" / "a.txt")).rel == "docs/a.txt"
    _refused(alias, str(tmp_path / "other" / "a.txt"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions")
def test_a_junction_that_leaves_the_base_is_refused(base: Path, tmp_path: Path) -> None:
    import _winapi  # type: ignore[import-not-found,unused-ignore]

    outside = tmp_path / "outside"
    outside.mkdir()
    _winapi.CreateJunction(str(outside), str(base / "docs" / "junction"))
    assert _refused(base, "docs/junction/x.txt").data == {
        "path": "docs/junction/x.txt",
        "reason": "symlink_escape",
    }


@pytest.mark.parametrize(
    "raw",
    [
        "C:foo",
        "C:",
        "\\\\server\\share\\x",
        "//server/share/x",
        "\\\\?\\C:\\base\\x",
        "\\\\.\\COM1",
        "file.txt:hidden",
        "docs\\a.txt:stream",
        "C:\\base\\f.txt:ads",
        "trailing-dot.",
        "folder \\file.txt",
        "docs/name ",
    ],
)
def test_windows_syntax_problems_are_detected(raw: str) -> None:
    assert windows_path_problem(raw) == "invalid"


@pytest.mark.parametrize(
    "raw", ["docs/a.txt", "docs\\a.txt", "C:\\base\\docs\\a.txt", "C:/base/a.txt", "..\\x", "a/./b"]
)
def test_ordinary_windows_paths_pass_the_syntax_check(raw: str) -> None:
    assert windows_path_problem(raw) is None


def test_confine_applies_the_windows_rules_only_on_windows(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert _refused(base, "evil.txt:stream").data == {
        "path": "evil.txt:stream",
        "reason": "invalid",
    }


def test_relative_posix_gives_the_record_path(base: Path) -> None:
    assert relative_posix(base, base / "docs" / "a.txt") == "docs/a.txt"
    assert relative_posix(base, str(base / "x")) == "x"


def test_relative_posix_refuses_a_path_outside_and_the_root_itself(
    base: Path, tmp_path: Path
) -> None:
    for outside in (tmp_path / "other" / "a.txt", base):
        with pytest.raises(TctError) as caught:
            relative_posix(base, outside)
        assert caught.value.code == ErrorCode.path_outside_base


def test_relative_posix_does_not_follow_links(base: Path) -> None:
    _symlink(base / "alias", base / "docs")
    assert relative_posix(base, base / "alias" / "a.txt") == "alias/a.txt"


_PIECES = ["a", "b", "..", ".", ".tct", "x y", "é", "/", "\\", ":", "\x00", "~", "C:", "//"]


@settings(max_examples=150, deadline=None)
@given(st.lists(st.sampled_from(_PIECES), min_size=1, max_size=8))
def test_confine_never_returns_a_path_outside_the_base(pieces: list[str]) -> None:
    raw = "".join(pieces)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "base"
        root.mkdir()
        try:
            result = confine(root, raw)
        except TctError as error:
            assert error.code == ErrorCode.path_outside_base
            return
        resolved_root = root.resolve()
        assert Path(os.path.abspath(result.abs)).resolve().is_relative_to(resolved_root)
        assert ".." not in result.rel.split("/") and not is_reserved(result.rel)
