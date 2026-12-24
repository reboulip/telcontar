"""Compaction: when it runs, what it keeps, and what it never touches."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.repository.jsonl import read_shard
from telcontar.core.repository.store import COMPACT_MIN_LINES
from tests.support.repository import line, make_store, read_text_lines, write_lines


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "base"


def _churn(store, record_id: str, times: int) -> None:  # type: ignore[no-untyped-def]
    for n in range(times):
        store.upsert("doc", record_id, {"n": n})


def test_small_files_are_left_alone(root: Path) -> None:
    store, layout, _ = make_store(root, auto_compact=False)
    _churn(store, "01JD", COMPACT_MIN_LINES - 1)
    assert store.compact() == 0
    assert len(read_text_lines(layout.file_for_id("doc", "01JD"))) == COMPACT_MIN_LINES - 1


def test_a_file_over_the_threshold_is_rewritten_to_one_line_per_id(root: Path) -> None:
    store, layout, _ = make_store(root, auto_compact=False)
    _churn(store, "01JD", COMPACT_MIN_LINES + 6)
    store.upsert("doc", "02JD", {"n": "other"})
    assert store.compact() >= 1
    for record_id in ("01JD", "02JD"):
        lines = read_text_lines(layout.file_for_id("doc", record_id))
        assert len(lines) <= 2
    assert store.get("doc", "01JD") == {"n": COMPACT_MIN_LINES + 5}
    assert store.get("doc", "02JD") == {"n": "other"}


def test_compaction_keeps_tombstones_at_and_by(root: Path) -> None:
    store, layout, clock = make_store(root, auto_compact=False)
    store.upsert("doc", "01JD", {"a": 1})
    clock.advance(seconds=3)
    store.tombstone("doc", "01JD")
    path = layout.file_for_id("doc", "01JD")
    before = read_shard(path).records[-1]
    assert store.compact(force=True) == 1
    (only,) = read_shard(path).records
    assert only == before and only.op == "tombstone"
    assert (only.at, only.by) == ("2026-12-05T09:00:03.000Z", "tct/test")
    assert store.get("doc", "01JD") is None


def test_forced_compaction_skips_files_with_no_superseded_line(root: Path) -> None:
    store, _, _ = make_store(root, auto_compact=False)
    store.upsert("doc", "01JD", {"a": 1})
    assert store.compact(force=True) == 0


def test_the_rewrite_is_atomic_and_leaves_no_temporary_file(root: Path) -> None:
    store, layout, _ = make_store(root, auto_compact=False)
    _churn(store, "01JD", 5)
    store.compact(force=True)
    folder = layout.file_for_id("doc", "01JD").parent
    assert [p.suffix for p in folder.iterdir()] == [".jsonl"]


def test_a_leftover_temporary_file_is_ignored_and_overwritten(root: Path) -> None:
    store, layout, _ = make_store(root, auto_compact=False)
    _churn(store, "01JD", 5)
    path = layout.file_for_id("doc", "01JD")
    (path.parent / (path.name + ".tmp")).write_bytes(b"garbage from a crashed compaction")
    assert [i for i, _ in store.live("doc")] == ["01JD"]
    assert store.compact(force=True) == 1
    assert read_shard(path).corrupt_lines == []


def test_auto_compaction_runs_after_a_flush_when_due(root: Path) -> None:
    store, layout, _ = make_store(root)  # auto_compact is on
    _churn(store, "01JD", COMPACT_MIN_LINES + 10)
    lines = read_text_lines(layout.file_for_id("doc", "01JD"))
    assert len(lines) < COMPACT_MIN_LINES
    assert store.get("doc", "01JD") == {"n": COMPACT_MIN_LINES + 9}


def test_a_file_with_lines_of_a_newer_format_is_never_rewritten(root: Path) -> None:
    store, layout, _ = make_store(root, auto_compact=False)
    path = layout.file_for_id("doc", "01JD")
    lines = [line("doc", "01JD", data={"n": n}) for n in range(COMPACT_MIN_LINES + 2)]
    write_lines(path, lines + ['{"v":2,"future":"shape"}'])
    before = path.read_bytes()
    assert store.compact(force=True) == 0
    assert path.read_bytes() == before  # the unknown line was not dropped


def test_compaction_per_kind(root: Path) -> None:
    store, _, _ = make_store(root, auto_compact=False)
    _churn(store, "01JD", 5)
    store.upsert("concept", "C1", {"a": 1})
    store.upsert("concept", "C1", {"a": 2})
    assert store.compact("concept", force=True) == 1
    assert store.compact("doc", force=True) == 1
    assert store.compact(force=True) == 0
