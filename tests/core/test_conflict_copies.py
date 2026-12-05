"""Sync-conflict copies and damaged files: merge, repair, set aside, and what a read-only open does."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from telcontar.core.ids import shard_of
from telcontar.core.repository.jsonl import read_shard
from telcontar.core.repository.store import conflict_groups, inspect
from tests.support.repository import line, make_store, read_text_lines, tree_snapshot, write_lines


def _same_shard(record_id: str, count: int) -> list[str]:
    """Ids that live in the same record file as ``record_id`` (a file only holds its own ids)."""
    found = (f"ID{n}" for n in range(100_000) if shard_of(f"ID{n}") == shard_of(record_id))
    return [next(found) for _ in range(count)]


ID2, ID3 = _same_shard("01JD", 2)
EARLY = "2026-12-05T09:00:00.000Z"
LATE = "2026-12-05T10:00:00.000Z"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "base"


def _shard(root: Path, record_id: str = "01JD") -> Path:
    _, layout, _ = make_store(root)
    return layout.file_for_id("doc", record_id)


def _bin_files(root: Path) -> list[Path]:
    folder = root / ".tct" / "bin"
    return sorted(p for p in folder.rglob("*") if p.is_file()) if folder.exists() else []


def test_groups_pair_copies_with_their_canonical_file(root: Path) -> None:
    _, layout, _ = make_store(root)
    docs = layout.records / "docs"
    write_lines(docs / "3f.jsonl", ["x"])
    write_lines(docs / "3f (conflicted copy).jsonl", ["x"])
    write_lines(docs / "3f-PC-NAME.jsonl", ["x"])
    write_lines(docs / "9a-only-copy.jsonl", ["x"])  # no canonical file yet
    write_lines(docs / "3f2.jsonl", ["x"])  # not a copy
    write_lines(docs / "notes.jsonl", ["x"])  # not a copy
    write_lines(layout.records / "graph" / "concepts (conflicted copy).jsonl", ["x"])
    write_lines(layout.records / "bundles-PC.jsonl", ["x"])
    groups = {
        k.relative_to(layout.records).as_posix(): [c.name for c in v]
        for k, v in conflict_groups(layout).items()
    }
    assert groups == {
        "docs/3f.jsonl": ["3f (conflicted copy).jsonl", "3f-PC-NAME.jsonl"],
        "docs/9a.jsonl": ["9a-only-copy.jsonl"],
        "graph/concepts.jsonl": ["concepts (conflicted copy).jsonl"],
        "bundles.jsonl": ["bundles-PC.jsonl"],
    }


def test_the_highest_at_wins_the_merge_and_the_copy_goes_to_the_bin(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = layout.file_for_id("doc", "01JD")
    write_lines(
        canonical,
        [line("doc", "01JD", EARLY, {"v": "old"}), line("doc", ID2, LATE, {"v": "keep"})],
    )
    copy = write_lines(
        canonical.parent / f"{canonical.stem} (conflicted copy).jsonl",
        [line("doc", "01JD", LATE, {"v": "new"}), line("doc", ID3, EARLY, {"v": "extra"})],
    )
    report = store.repair()
    assert report.merged == (f"docs/{copy.name}",) and report.unmerged == ()
    assert store.get("doc", "01JD") == {"v": "new"}
    assert store.get("doc", ID2) == {"v": "keep"}
    assert store.get("doc", ID3) == {"v": "extra"}
    assert not copy.exists()
    stored = _bin_files(root)
    assert [p.name for p in stored if p.name != "manifest.json"] == [copy.name]
    assert read_shard(canonical).corrupt_lines == []


def test_the_manifest_records_what_was_set_aside(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = write_lines(layout.file_for_id("doc", "01JD"), [line("doc", "01JD", EARLY, {})])
    copy = write_lines(
        canonical.parent / f"{canonical.stem}-PC.jsonl", [line("doc", "01JD", LATE, {})]
    )
    store.repair()
    (manifest_path,) = [p for p in _bin_files(root) if p.name == "manifest.json"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["plan_id"] is None and manifest["reason"] == "repair"
    (entry,) = manifest["entries"]
    assert entry["original"] == copy.relative_to(root).as_posix()
    assert entry["why"] == "sync-conflict" and entry["content_id"] is None
    assert (manifest_path.parent / entry["stored"]).is_file()


def test_a_tie_keeps_the_canonical_file(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = write_lines(
        layout.file_for_id("doc", "01JD"), [line("doc", "01JD", LATE, {"v": "canonical"})]
    )
    write_lines(
        canonical.parent / f"{canonical.stem} (1).jsonl", [line("doc", "01JD", LATE, {"v": "copy"})]
    )
    store.repair()
    assert store.get("doc", "01JD") == {"v": "canonical"}


def test_a_newer_tombstone_in_a_copy_wins(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = write_lines(
        layout.file_for_id("doc", "01JD"), [line("doc", "01JD", EARLY, {"v": 1})]
    )
    write_lines(
        canonical.parent / f"{canonical.stem}-PC.jsonl", [line("doc", "01JD", LATE, op="tombstone")]
    )
    store.repair()
    assert store.get("doc", "01JD") is None


def test_second_precision_and_millisecond_timestamps_compare_by_time_not_text(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = write_lines(
        layout.file_for_id("doc", "01JD"),
        [line("doc", "01JD", "2026-12-05T09:00:00.500Z", {"v": "later"})],
    )
    write_lines(
        canonical.parent / f"{canonical.stem}-PC.jsonl",
        [
            line("doc", "01JD", "2026-12-05T09:00:00Z", {"v": "earlier"})
        ],  # text sorts after, time before
    )
    store.repair()
    assert store.get("doc", "01JD") == {"v": "later"}


def test_copies_without_a_canonical_file_become_the_canonical_file(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = layout.file_for_id("doc", "01JD")
    write_lines(
        canonical.parent / f"{canonical.stem}-A.jsonl", [line("doc", "01JD", EARLY, {"v": "a"})]
    )
    write_lines(
        canonical.parent / f"{canonical.stem}-B.jsonl", [line("doc", "01JD", LATE, {"v": "b"})]
    )
    report = store.repair()
    assert len(report.merged) == 2
    assert store.get("doc", "01JD") == {"v": "b"} and canonical.is_file()


def test_merging_is_idempotent(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = write_lines(layout.file_for_id("doc", "01JD"), [line("doc", "01JD", EARLY, {})])
    write_lines(canonical.parent / f"{canonical.stem}-PC.jsonl", [line("doc", ID2, LATE, {})])
    assert not store.repair().is_empty()
    snapshot = tree_snapshot(root)
    assert store.repair().is_empty()
    assert tree_snapshot(root) == snapshot


def test_a_read_only_open_reports_the_copies_and_changes_nothing(root: Path) -> None:
    writer, layout, clock = make_store(root)
    canonical = write_lines(
        layout.file_for_id("doc", "01JD"), [line("doc", "01JD", EARLY, {"v": 1})]
    )
    write_lines(
        canonical.parent / f"{canonical.stem}-PC.jsonl", [line("doc", "01JD", LATE, {"v": 2})]
    )
    snapshot = tree_snapshot(root)
    reader, _, _ = make_store(root, clock=clock, read_only=True)
    report = reader.repair()
    assert report.unmerged == (f"docs/{canonical.stem}-PC.jsonl",) and report.merged == ()
    assert tree_snapshot(root) == snapshot
    del writer


def test_a_copy_with_lines_of_a_newer_format_is_left_alone_and_reported(root: Path) -> None:
    store, layout, _ = make_store(root)
    canonical = write_lines(layout.file_for_id("doc", "01JD"), [line("doc", "01JD", EARLY, {})])
    copy = write_lines(
        canonical.parent / f"{canonical.stem}-PC.jsonl",
        [line("doc", ID2, LATE, {}), '{"v":2,"x":1}'],
    )
    report = store.repair()
    assert report.merged == () and report.unmerged == (f"docs/{copy.name}",)
    assert report.newer == (f"docs/{copy.name}",)
    assert copy.is_file()
    assert store.get("doc", ID2) is None


def test_a_torn_last_line_is_repaired_after_a_copy_goes_to_the_bin(root: Path) -> None:
    store, layout, _ = make_store(root)
    path = layout.file_for_id("doc", "01JD")
    path.parent.mkdir(parents=True)
    path.write_bytes(
        (line("doc", "01JD", EARLY, {"v": 1}) + "\n" + line("doc", ID2, LATE, {})[:30]).encode()
    )
    original = path.read_bytes()
    report = store.repair()
    assert report.truncated == (f"docs/{path.name}",)
    assert read_shard(path).truncated_tail is False and read_shard(path).corrupt_lines == []
    assert store.get("doc", "01JD") == {"v": 1}
    saved = [p for p in _bin_files(root) if p.name == path.name]
    assert (
        len(saved) == 1 and saved[0].read_bytes() == original
    )  # the damaged file is kept, untouched
    assert store.upsert("doc", ID3, {"v": 3}) in (True,)


def test_a_corrupt_middle_line_is_dropped_by_the_repair_but_kept_in_the_bin(root: Path) -> None:
    store, layout, _ = make_store(root)
    path = write_lines(
        layout.file_for_id("doc", "01JD"),
        [line("doc", "01JD", EARLY, {"v": 1}), "{garbage", line("doc", "01JD", LATE, {"v": 2})],
    )
    report = store.repair()
    assert report.corrupt == (f"docs/{path.name}",)
    assert read_text_lines(path) == [line("doc", "01JD", LATE, {"v": 2})]
    saved = [p for p in _bin_files(root) if p.name == path.name]
    assert b"{garbage" in saved[0].read_bytes()


def test_a_file_with_lines_of_a_newer_format_is_reported_and_not_touched(root: Path) -> None:
    store, layout, _ = make_store(root)
    path = write_lines(
        layout.file_for_id("doc", "01JD"), [line("doc", "01JD", EARLY, {}), "{bad", '{"v":2,"x":1}']
    )
    before = path.read_bytes()
    report = store.repair()
    assert report.newer == (f"docs/{path.name}",)
    assert path.read_bytes() == before and _bin_files(root) == []


def test_inspect_is_read_only_and_names_every_problem(root: Path) -> None:
    _, layout, _ = make_store(root)
    write_lines(
        layout.file_for_id("doc", "01JD"),
        [line("doc", "01JD", EARLY, {}), "{bad", line("doc", "01JD", LATE, {})],
    )
    snapshot = tree_snapshot(root)
    report = inspect(layout)
    assert len(report.corrupt) == 1 and not report.truncated
    assert tree_snapshot(root) == snapshot
    assert inspect(make_store(root / "other")[1]).is_empty()


def test_repair_report_dict_form() -> None:
    from telcontar.core.repository.store import RepairReport

    report = RepairReport(truncated=("a",), merged=("b",))
    assert report.to_dict() == {
        "truncated": ["a"],
        "corrupt": [],
        "merged": ["b"],
        "unmerged": [],
        "newer": [],
    }
    assert not report.is_empty() and RepairReport().is_empty()
