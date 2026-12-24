""".tctignore: gitignore semantics, plus the exclusions that no pattern can undo."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from telcontar.core.repository.ignore import IgnoreMatcher


def _matcher(*lines: str, data_dir_rel: str | None = None) -> IgnoreMatcher:
    return IgnoreMatcher(lines, data_dir_rel=data_dir_rel)


def test_nothing_is_ignored_without_patterns() -> None:
    matcher = _matcher()
    assert not matcher.is_ignored("docs/a.txt")
    assert not matcher.is_ignored("docs", True)


def test_a_folder_pattern_ignores_the_folder_and_everything_below() -> None:
    matcher = _matcher("/archive/")  # the shape the corpus mutator writes
    assert matcher.is_ignored("archive", True)
    assert matcher.is_ignored("archive/a.txt")
    assert matcher.is_ignored("archive/deep/er/b.docx")
    assert not matcher.is_ignored("archive2/a.txt")
    assert not matcher.is_ignored("sub/archive/a.txt")  # anchored at the root
    assert not matcher.is_ignored("archive")  # a *file* named archive is not the folder


def test_file_patterns_and_negation() -> None:
    matcher = _matcher("*.tmp", "!keep.tmp", "# a comment", "", "drafts/")
    assert matcher.is_ignored("a.tmp")
    assert matcher.is_ignored("x/y/z.tmp")
    assert not matcher.is_ignored("keep.tmp")
    assert matcher.is_ignored("drafts/note.md")
    assert not matcher.is_ignored("a.txt")


def test_a_negation_cannot_bring_back_a_file_under_an_excluded_folder() -> None:
    matcher = _matcher("/private/", "!/private/ok.txt")
    assert matcher.is_ignored("private/ok.txt")


@pytest.mark.parametrize(
    "rel",
    [
        ".tct",
        ".tct/kb.toml",
        ".tct/records/docs/3f.jsonl",
        "sub/.tct/kb.toml",
        "a/b/.TCT/x",
        ".Tct",
    ],
)
def test_the_repository_is_excluded_at_any_depth(rel: str) -> None:
    assert _matcher().is_ignored(rel)
    assert _matcher().is_ignored(rel, True)


def test_no_pattern_can_re_include_the_repository() -> None:
    matcher = _matcher("!.tct/", "!.tct/**", "!/.tct", "!.tctignore")
    assert matcher.is_ignored(".tct/kb.toml")
    assert matcher.is_ignored(".tct", True)
    assert matcher.is_ignored(".tctignore")


def test_only_the_root_tctignore_is_excluded() -> None:
    matcher = _matcher()
    assert matcher.is_ignored(".tctignore")
    assert not matcher.is_ignored("sub/.tctignore")
    assert not matcher.is_ignored("docs/my.tct/x")


def test_the_data_folder_inside_the_base_is_excluded() -> None:
    matcher = _matcher(data_dir_rel="tct-home")
    assert matcher.is_ignored("tct-home", True)
    assert matcher.is_ignored("tct-home/kbs/x/state.db")
    assert not matcher.is_ignored("tct-home-notes/a.txt")


def test_load_reads_the_file_with_a_bom_and_a_missing_file_means_no_patterns(
    tmp_path: Path,
) -> None:
    assert not IgnoreMatcher.load(tmp_path).is_ignored("a.txt")
    (tmp_path / ".tctignore").write_bytes(b"\xef\xbb\xbf/archive/\n*.bak\n")
    matcher = IgnoreMatcher.load(tmp_path)
    assert matcher.is_ignored("archive/a.txt")  # the BOM did not spoil the first pattern
    assert matcher.is_ignored("old.bak")


def test_load_excludes_the_data_dir_only_when_it_is_inside_the_base(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    inside = IgnoreMatcher.load(base, data_dir=base / "state")
    outside = IgnoreMatcher.load(base, data_dir=tmp_path / "state")
    assert inside.is_ignored("state/kbs/x")
    assert not outside.is_ignored("state/kbs/x")
    assert not IgnoreMatcher.load(base, data_dir=base).is_ignored("a.txt")  # the base itself


def test_windows_matching_ignores_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    matcher = IgnoreMatcher(["/Archive/"])
    assert matcher.is_ignored("archive/a.txt")
    assert matcher.is_ignored("ARCHIVE/a.txt")


@pytest.mark.parametrize(
    "rel",
    [
        ".organizer",
        ".organizer/registry.json",
        ".organizer.migrated-20261205/registry.json",
        ".organizer.migrated-20261205-2",
        "sub/.organizer/x",
    ],
)
def test_the_1x_state_folders_are_excluded(rel: str) -> None:
    assert _matcher("!.organizer/", "!.organizer.migrated-*/**").is_ignored(rel)


def test_a_folder_that_only_looks_like_the_1x_one_is_scanned() -> None:
    for rel in (".organizers/x", "my.organizer/x", ".organizer-notes/x"):
        assert not _matcher().is_ignored(rel)


def test_the_root_readme_with_the_sheet_markers_is_not_a_document(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Mine\n\nPlain.\n", encoding="utf-8")
    assert not IgnoreMatcher.load(tmp_path).is_ignored("README.md")  # no markers: an ordinary file
    (tmp_path / "README.md").write_text("# Mine\n<!-- tct:begin x -->\n<!-- tct:end -->\n", "utf-8")
    matcher = IgnoreMatcher.load(tmp_path)
    assert matcher.is_ignored("README.md")
    assert not matcher.is_ignored("docs/README.md")  # only the root one
