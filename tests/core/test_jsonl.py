"""The JSONL layer: codec, tolerant reader, appends, atomic writes, conflict-copy names."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.repository import jsonl
from telcontar.core.repository.jsonl import (
    Record,
    append_lines,
    atomic_replace,
    decode_line,
    encode_line,
    find_conflict_copies,
    read_shard,
    valid_record_id,
    write_atomic,
)
from tests.support.repository import line, write_lines

AT = "2026-12-05T09:00:00.000Z"


def test_encode_is_compact_ordered_and_keeps_non_ascii() -> None:
    record = Record(
        1, "upsert", "doc", "01JD", AT, "tct/2.0.0", {"title": "Compte rendu — é", "n": 1}
    )
    assert encode_line(record) == (
        '{"v":1,"op":"upsert","kind":"doc","id":"01JD","at":"2026-12-05T09:00:00.000Z",'
        '"by":"tct/2.0.0","data":{"title":"Compte rendu — é","n":1}}'
    )


def test_a_tombstone_has_no_data() -> None:
    text = encode_line(Record(1, "tombstone", "doc", "01JD", AT, "tct/2.0.0"))
    assert text == (
        '{"v":1,"op":"tombstone","kind":"doc","id":"01JD","at":"2026-12-05T09:00:00.000Z",'
        '"by":"tct/2.0.0"}'
    )
    assert decode_line(text).data is None


def test_decode_round_trips() -> None:
    record = Record(
        1, "upsert", "content", "sha256:ab", AT, "tct/x", {"size": 3, "tags": ["a", "b"]}
    )
    assert decode_line(encode_line(record)) == record


def test_not_a_number_is_refused_at_encode_time() -> None:
    with pytest.raises(ValueError):
        encode_line(Record(1, "upsert", "doc", "1", AT, "b", {"x": float("nan")}))


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[1, 2]",
        '{"op":"upsert","kind":"doc","id":"1","at":"a","by":"b","data":{}}',  # no v
        '{"v":true,"op":"upsert","kind":"doc","id":"1","at":"a","by":"b","data":{}}',
        '{"v":1,"op":"merge","kind":"doc","id":"1","at":"a","by":"b","data":{}}',
        '{"v":1,"op":"upsert","kind":"doc","id":"","at":"a","by":"b","data":{}}',
        '{"v":1,"op":"upsert","kind":"doc","id":"1","at":"a","by":"b"}',  # upsert without data
    ],
)
def test_decode_refuses_malformed_lines(text: str) -> None:
    with pytest.raises(ValueError):
        decode_line(text)


def test_reading_a_missing_file_gives_an_empty_result(tmp_path: Path) -> None:
    result = read_shard(tmp_path / "nope.jsonl")
    assert result.records == [] and result.lines == 0
    assert not (result.truncated_tail or result.corrupt_lines or result.newer_version)


def test_reading_a_clean_file(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "a.jsonl", [line("doc", "1", data={"a": 1}), line("doc", "2", data={})]
    )
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1", "2"]
    assert result.lines == 2
    assert not (result.truncated_tail or result.corrupt_lines or result.newer_version)


def test_a_valid_last_line_without_a_newline_is_not_truncated(tmp_path: Path) -> None:
    path = write_lines(tmp_path / "a.jsonl", [line("doc", "1", data={})], trailing_newline=False)
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1"] and not result.truncated_tail


def test_a_torn_last_line_is_reported_and_skipped(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes((line("doc", "1", data={}) + "\n" + line("doc", "2", data={})[:25]).encode())
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1"]
    assert result.truncated_tail and result.corrupt_lines == []


def test_a_bad_line_in_the_middle_is_corrupt_not_truncated(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "a.jsonl", [line("doc", "1", data={}), "{broken", line("doc", "3", data={})]
    )
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1", "3"]
    assert result.corrupt_lines == [2] and not result.truncated_tail


def test_invalid_utf8_is_a_corrupt_line(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(
        line("doc", "1", data={}).encode()
        + b"\n\xff\xfe\n"
        + line("doc", "3", data={}).encode()
        + b"\n"
    )
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1", "3"] and result.corrupt_lines == [2]


def test_blank_lines_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(f"\n{line('doc', '1', data={})}\n\n   \n".encode())
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1"] and not result.corrupt_lines


def test_a_line_of_a_newer_format_is_skipped_and_flagged(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "a.jsonl",
        [line("doc", "1", data={}), '{"v":2,"future":"shape"}', line("doc", "3", data={})],
    )
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1", "3"]
    assert result.newer_version and result.corrupt_lines == []


def test_append_creates_parents_and_writes_complete_lines(tmp_path: Path) -> None:
    path = tmp_path / "x" / "y" / "a.jsonl"
    append_lines(path, ["one", "two"])
    assert path.read_bytes() == b"one\ntwo\n"
    append_lines(path, ["three"])
    assert path.read_bytes() == b"one\ntwo\nthree\n"
    append_lines(path, [])
    assert path.read_bytes() == b"one\ntwo\nthree\n"


def test_append_after_a_torn_line_starts_a_new_line(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    path.write_bytes(b'{"v":1,"op":"upsert","kind"')
    append_lines(path, [line("doc", "1", data={})])
    result = read_shard(path)
    assert [r.id for r in result.records] == ["1"]
    assert result.corrupt_lines == [
        1
    ]  # the fragment is now a bad middle line, not glued to new data


def test_append_is_one_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    writes: list[bytes] = []
    real_open = Path.open

    class Spy:
        def __init__(self, handle: Any) -> None:
            self._handle = handle

        def __enter__(self) -> Spy:
            self._handle.__enter__()
            return self

        def __exit__(self, *args: object) -> None:
            self._handle.__exit__(*args)

        def write(self, data: bytes) -> int:
            writes.append(data)
            return self._handle.write(data)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._handle, name)

    def spying_open(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        handle = real_open(self, mode, *args, **kwargs)
        return Spy(handle) if mode == "ab" else handle

    monkeypatch.setattr(Path, "open", spying_open)
    append_lines(tmp_path / "a.jsonl", ["a", "b", "c"])
    assert writes == [b"a\nb\nc\n"]


def test_write_atomic_replaces_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "a.jsonl"
    write_atomic(path, b"first\n")
    write_atomic(path, b"second\n")
    assert path.read_bytes() == b"second\n"
    assert [p.name for p in path.parent.iterdir()] == ["a.jsonl"]


def test_replace_retries_on_a_sharing_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jsonl, "RETRY_DELAYS", (0, 0, 0))
    source, target = tmp_path / "s", tmp_path / "t"
    source.write_bytes(b"new")
    real = os.replace
    failures = {"left": 2}

    def flaky(src: Any, dst: Any) -> None:
        if failures["left"]:
            failures["left"] -= 1
            raise PermissionError(32, "sharing violation")
        real(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    atomic_replace(source, target)
    assert target.read_bytes() == b"new"


def test_replace_gives_up_after_the_last_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jsonl, "RETRY_DELAYS", (0, 0))
    calls = {"n": 0}

    def always(src: Any, dst: Any) -> None:
        calls["n"] += 1
        raise PermissionError(32, "sharing violation")

    monkeypatch.setattr(os, "replace", always)
    (tmp_path / "s").write_bytes(b"x")
    with pytest.raises(PermissionError):
        atomic_replace(tmp_path / "s", tmp_path / "t")
    assert calls["n"] == 3  # the first try plus two retries


@pytest.mark.parametrize(
    "name",
    [
        "3f (conflicted copy).jsonl",
        "3f-PC-NAME.jsonl",
        "3f.sync-conflict-20261205-090000-ABCDEFG.jsonl",
        "3f (1).jsonl",
        "3f_old.jsonl",
    ],
)
def test_conflict_copy_names_are_recognised(tmp_path: Path, name: str) -> None:
    canonical = write_lines(tmp_path / "3f.jsonl", ["x"])
    copy = write_lines(tmp_path / name, ["y"])
    assert find_conflict_copies(canonical) == [copy]


@pytest.mark.parametrize(
    "name",
    [
        "3f.jsonl",
        "3f2.jsonl",
        "3fa.jsonl",
        "notes.jsonl",
        "3f.jsonl.tmp",
        "3f (conflicted copy).txt",
        "4a-PC.jsonl",
    ],
)
def test_other_files_are_not_conflict_copies(tmp_path: Path, name: str) -> None:
    canonical = write_lines(tmp_path / "3f.jsonl", ["x"])
    write_lines(tmp_path / name, ["y"])
    assert find_conflict_copies(canonical) == []


def test_conflict_copies_are_sorted_and_directories_are_skipped(tmp_path: Path) -> None:
    canonical = tmp_path / "bundles.jsonl"
    b = write_lines(tmp_path / "bundles-b.jsonl", ["1"])
    a = write_lines(tmp_path / "bundles-a.jsonl", ["1"])
    (tmp_path / "bundles-dir.jsonl").mkdir()
    assert find_conflict_copies(canonical) == [a, b]
    assert find_conflict_copies(tmp_path / "missing-folder" / "x.jsonl") == []


@pytest.mark.parametrize("value", ["01JD", "sha256:ab#page=1", "é", "a b"])
def test_valid_record_ids(value: str) -> None:
    assert valid_record_id(value)


@pytest.mark.parametrize("value", ["", "a\nb", "a\x00b", "tab\there", None, 5])
def test_invalid_record_ids(value: object) -> None:
    assert not valid_record_id(value)
