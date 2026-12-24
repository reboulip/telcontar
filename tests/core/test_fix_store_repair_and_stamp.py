"""Two data-loss holes of the record store: a damaged canonical shard that has a sync-conflict copy
must still be kept in the bin, and a file changed by a sync client during a ``batch()`` must not
be hidden from the store or rewritten from memory."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.ids import shard_of
from telcontar.core.repository.jsonl import append_lines, read_shard
from tests.support.repository import line, make_store, write_lines

EARLY = "2026-12-05T09:00:00.000Z"
LATE = "2026-12-05T10:00:00.000Z"
MAIN = "01JD"


def same_shard(count: int) -> list[str]:
    """Ids that live in the same record file as ``MAIN``."""
    found = (f"ID{n}" for n in range(100_000) if shard_of(f"ID{n}") == shard_of(MAIN))
    return [next(found) for _ in range(count)]


def bin_files(root: Path) -> list[Path]:
    folder = root / ".tct" / "bin"
    return sorted(p for p in folder.rglob("*") if p.is_file()) if folder.exists() else []


@pytest.mark.parametrize("damage", ["torn tail", "corrupt middle line"])
def test_a_damaged_canonical_shard_with_a_conflict_copy_is_kept_in_the_bin(
    tmp_path: Path, damage: str
) -> None:
    root = tmp_path / "base"
    other, extra = same_shard(2)
    store, layout, _ = make_store(root)
    canonical = layout.file_for_id("doc", MAIN)
    good = [line("doc", MAIN, EARLY, {"v": 1}), line("doc", other, EARLY, {"v": 2})]
    if damage == "torn tail":
        write_lines(canonical, [*good, line("doc", extra, EARLY, {})[:30]], trailing_newline=False)
    else:
        write_lines(canonical, [good[0], "{garbage", good[1]])
    damaged = canonical.read_bytes()
    write_lines(
        canonical.parent / f"{canonical.stem} (conflicted copy).jsonl",
        [line("doc", MAIN, LATE, {"v": "new"})],
    )

    report = store.repair()

    assert len(report.merged) == 1
    kept = [p for p in bin_files(root) if p.name == canonical.name]
    assert len(kept) == 1 and kept[0].read_bytes() == damaged  # the damaged bytes, untouched
    merged = read_shard(canonical)
    assert merged.truncated_tail is False and merged.corrupt_lines == []
    assert store.get("doc", MAIN) == {"v": "new"} and store.get("doc", other) == {"v": 2}


@pytest.mark.parametrize("compaction_due", [False, True])
def test_a_file_changed_by_a_sync_client_during_a_batch_is_not_lost(
    tmp_path: Path, compaction_due: bool
) -> None:
    other, foreign = same_shard(2)
    store, layout, _ = make_store(tmp_path / "base")
    path = layout.file_for_id("doc", MAIN)
    with store.batch():
        # Many superseded lines make a compaction due when the batch is written.
        for n in range(70 if compaction_due else 1):
            store.upsert("doc", MAIN, {"n": n})
        # A sync client adds a record of another id to the same file meanwhile.
        append_lines(path, [line("doc", foreign, LATE, {"from": "elsewhere"})])
    assert store.upsert("doc", other, {"v": 1})
    on_disk = {(r.kind, r.id) for r in read_shard(path).records}
    assert on_disk == {("doc", MAIN), ("doc", foreign), ("doc", other)}
    assert store.get("doc", foreign) == {"from": "elsewhere"}
