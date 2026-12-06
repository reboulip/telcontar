"""``FileSystemSource``: a walk that prunes, reports and never follows; confined open and stat."""

from __future__ import annotations

import os
import sys
import unicodedata
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import content_id_from_hex, hash_stream
from telcontar.core.repository.ignore import IgnoreMatcher
from telcontar.core.source import (
    FILE_ATTRIBUTE_OFFLINE,
    FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS,
    FILE_ATTRIBUTE_RECALL_ON_OPEN,
    FileSystemSource,
    is_offline,
)
from tests.support.corpora import copy_corpus
from benchmarks.corpusgen.cache import ensure_corpus


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _nothing(rel: str, is_dir: bool) -> bool:
    return False


@pytest.fixture
def base(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    _write(root / "a.txt", b"hello")
    _write(root / "docs" / "b.docx", b"bb")
    _write(root / "docs" / "deep" / "c.md", b"")
    (root / "empty").mkdir()
    return root


def test_walk_lists_files_sorted_with_size_and_mtime(base: Path) -> None:
    report = FileSystemSource(base).walk(_nothing)
    assert [item.rel for item in report.items] == ["a.txt", "docs/b.docx", "docs/deep/c.md"]
    sizes = {item.rel: item.size for item in report.items}
    assert sizes == {"a.txt": 5, "docs/b.docx": 2, "docs/deep/c.md": 0}  # an empty file is listed
    assert report.items[0].mtime_ns == (base / "a.txt").stat().st_mtime_ns
    assert not any(item.offline for item in report.items)
    assert report.dirs == ("docs", "docs/deep", "empty")
    assert report.skipped == () and report.sub_bases == ()


def test_the_repository_folder_is_never_visited_or_reported(base: Path) -> None:
    _write(base / ".tct" / "kb.toml")
    _write(base / "docs" / ".tct" / "x")
    report = FileSystemSource(base).walk(_nothing)
    assert not [i for i in report.items if ".tct" in i.rel]
    assert not any(".tct" in d for d in report.dirs)
    assert report.skipped == ()


def test_ignored_folders_and_files_are_pruned_not_reported(base: Path) -> None:
    _write(base / "archive" / "old.txt")
    _write(base / "archive" / "deep" / "older.txt")
    _write(base / "x.tmp")
    matcher = IgnoreMatcher(["/archive/", "*.tmp"])
    report = FileSystemSource(base).walk(matcher.is_ignored)
    assert [i.rel for i in report.items] == ["a.txt", "docs/b.docx", "docs/deep/c.md"]
    assert "archive" not in report.dirs and report.skipped == ()


def test_a_nested_base_stops_the_walk_and_is_reported(base: Path) -> None:
    _write(base / "sub" / ".tct" / "kb.toml")
    _write(base / "sub" / "inner.txt")
    report = FileSystemSource(base).walk(_nothing)
    assert "sub/inner.txt" not in [i.rel for i in report.items]
    assert report.sub_bases == ("sub",)
    assert [(s.rel, s.reason) for s in report.skipped] == [("sub", "sub_base")]


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("cannot create symlinks here")


def test_links_are_never_followed_and_are_reported(base: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _write(outside / "secret.txt")
    _symlink(base / "dirlink", outside)
    _symlink(base / "filelink.txt", base / "a.txt")
    report = FileSystemSource(base).walk(_nothing)
    assert not any("secret" in i.rel or "dirlink" in i.rel for i in report.items)
    assert "filelink.txt" not in [i.rel for i in report.items]
    assert {(s.rel, s.reason) for s in report.skipped} == {
        ("dirlink", "link"),
        ("filelink.txt", "link"),
    }


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_an_unreadable_folder_is_reported_and_the_walk_goes_on(base: Path) -> None:
    locked = base / "locked"
    _write(locked / "hidden.txt")
    locked.chmod(0o000)
    try:
        report = FileSystemSource(base).walk(_nothing)
    finally:
        locked.chmod(0o755)
    assert ("locked", "unreadable") in {(s.rel, s.reason) for s in report.skipped}
    assert "a.txt" in [i.rel for i in report.items]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file names are bytes")
def test_a_name_the_json_files_cannot_hold_is_skipped(base: Path) -> None:
    bad = os.fsencode(base) + b"/bad-\xff-name.txt"
    try:
        with open(bad, "wb") as handle:
            handle.write(b"x")
    except OSError:
        pytest.skip("this file system refuses invalid UTF-8 names")
    report = FileSystemSource(base).walk(_nothing)
    assert [s.reason for s in report.skipped] == ["undecodable"]
    assert all("\udcff" not in i.rel for i in report.items)


def test_names_are_kept_exactly_as_the_os_returns_them(base: Path) -> None:
    nfd = unicodedata.normalize("NFD", "résumé.txt")
    path = _write(base / nfd)
    names = os.listdir(base)
    spelled = next(n for n in names if n.startswith("r") and n.endswith(".txt"))
    assert spelled == path.name  # whatever the file system did, rel must equal it
    assert spelled in [i.rel for i in FileSystemSource(base).walk(_nothing).items]


def test_offline_attributes_mean_a_cloud_placeholder() -> None:
    assert not is_offline(0)
    assert not is_offline(0x20)  # ARCHIVE
    for flag in (
        FILE_ATTRIBUTE_OFFLINE,
        FILE_ATTRIBUTE_RECALL_ON_OPEN,
        FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS,
    ):
        assert is_offline(flag) and is_offline(flag | 0x20)


def test_open_reads_a_file_and_confines_the_path(base: Path) -> None:
    source = FileSystemSource(base)
    with source.open("docs/b.docx") as handle:
        assert handle.read() == b"bb"
    for bad in ("../outside.txt", "docs/../../x", ".tct/kb.toml"):
        with pytest.raises(TctError) as caught:
            source.open(bad)
        assert caught.value.code == ErrorCode.path_outside_base
    with pytest.raises(FileNotFoundError):
        source.open("missing.txt")


def test_open_and_stat_find_a_file_under_either_unicode_spelling(base: Path) -> None:
    nfd = unicodedata.normalize("NFD", "café.txt")
    nfc = unicodedata.normalize("NFC", "café.txt")
    created = _write(base / nfd, b"coffee")
    on_disk = created.name
    source = FileSystemSource(base)
    other = nfc if on_disk == nfd else nfd  # the spelling the file system does NOT hold
    with source.open(other) as handle:
        assert handle.read() == b"coffee"
    assert source.stat(other).size == 6


def test_stat_does_not_follow_a_link(base: Path) -> None:
    _symlink(base / "ln.txt", base / "a.txt")
    info = FileSystemSource(base).stat("ln.txt")
    assert info.size == os.lstat(base / "ln.txt").st_size  # the link itself (0 on Windows)


@pytest.mark.parametrize("name", ["sirh", "household", "labo"])
def test_the_walk_sees_every_file_of_a_synthetic_corpus(name: str, tmp_path: Path) -> None:
    truth = copy_corpus(ensure_corpus(name, "S"), tmp_path / "base")
    source = FileSystemSource(tmp_path / "base")
    report = source.walk(_nothing)
    expected = {d["path"] for d in truth["documents"]} | {c["path"] for c in truth["clutter"]}
    seen = {unicodedata.normalize("NFC", item.rel) for item in report.items}
    assert seen == {unicodedata.normalize("NFC", p) for p in expected}
    by_rel = {unicodedata.normalize("NFC", i.rel): i for i in report.items}
    for document in truth["documents"]:
        item = by_rel[unicodedata.normalize("NFC", document["path"])]
        assert item.size == document["size_bytes"]
        with source.open(item.rel) as handle:
            assert content_id_from_hex(hash_stream(handle)) == document["content_id"]
