"""Property tests of the record store: compaction, a torn tail, and an interrupted compaction.

Every property replays random operation sequences against a plain dictionary model. The files
are also read back with plain ``json`` (not with the store's own reader), so the checks do not
trust the code under test. A record key is ``(kind, id)``; the model keeps the live records and
the tombstoned keys, because a compaction must keep a tombstone.

Test data: nine ids, three in each of three shards (so one file holds several ids), over three
kinds (two sharded, one single-file). The tests patch ``COMPACT_MIN_LINES`` to a few lines, so
the automatic compaction runs on short sequences.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from telcontar.core.ids import shard_of
from telcontar.core.repository import jsonl as jsonl_module
from telcontar.core.repository import store as store_module
from telcontar.core.repository.jsonl import read_shard
from telcontar.core.repository.layout import Layout
from telcontar.core.repository.store import COMPACT_MIN_LINES, RecordStore, inspect, record_files
from tests.support.clock import FakeClock
from tests.support.repository import WRITER, counter_ids, tree_snapshot

Key = tuple[str, str]
Fold = dict[Key, dict[str, Any] | None]
Op = tuple[str, int, int, int]  # (name, kind index, id index, value index)

KINDS_USED = ("doc", "content", "concept")
# Values with multi-byte characters: a torn line can then end in the middle of a character.
CAFE = "caf" + chr(0xE9)
NIHON = chr(0x65E5) + chr(0x672C)
VALUES: tuple[Any, ...] = (0, 1, 2, "plain", CAFE, NIHON)


def _ids_sharing_shards(shards: int, per_shard: int) -> tuple[str, ...]:
    groups: dict[str, list[str]] = {}
    number = 0
    while sum(len(group) == per_shard for group in groups.values()) < shards:
        candidate = f"K{number}"
        number += 1
        group = groups.setdefault(shard_of(candidate), [])
        if len(group) < per_shard:
            group.append(candidate)
    return tuple(i for group in groups.values() if len(group) == per_shard for i in group)


IDS = _ids_sharing_shards(3, 3)


WRITES = ["up", "up", "up", "del"]
STEPS = ["up", "up", "up", "del", "compact", "compact_kind", "soft", "reopen"]


@st.composite
def _sequences(draw: st.DrawFn, names: list[str], *, min_size: int, max_size: int) -> list[Op]:
    """Operations over a random number of kinds and ids: few ids make a file churn, many spread it."""
    kinds = draw(st.integers(1, len(KINDS_USED)))
    ids = draw(st.integers(1, len(IDS)))
    op = st.tuples(
        st.sampled_from(names),
        st.integers(0, kinds - 1),
        st.integers(0, ids - 1),
        st.integers(0, len(VALUES) - 1),
    )
    return draw(st.lists(op, min_size=min_size, max_size=max_size))


# -- helpers ----------------------------------------------------------------------------------------


def _open(
    base: Path, clock: FakeClock, *, auto_compact: bool = True, read_only: bool = False
) -> RecordStore:
    """A store over ``base`` with its own id factory (two stores must not share a bin batch name)."""
    return RecordStore(
        Layout(base),
        clock=clock,
        writer=WRITER,
        read_only=read_only,
        new_id=counter_ids().new,
        auto_compact=auto_compact,
    )


@contextmanager
def _threshold(lines: int) -> Iterator[None]:
    with mock.patch.object(store_module, "COMPACT_MIN_LINES", lines):
        yield


class _Model:
    """The expected state: live records, and the keys whose last operation was a tombstone."""

    def __init__(self) -> None:
        self.live: dict[Key, dict[str, Any]] = {}
        self.dead: set[Key] = set()

    def upsert(self, key: Key, data: dict[str, Any]) -> bool:
        changed = self.live.get(key) != data
        self.live[key] = data
        self.dead.discard(key)
        return changed

    def tombstone(self, key: Key) -> bool:
        if key not in self.live:
            return False
        del self.live[key]
        self.dead.add(key)
        return True

    def fold(self) -> Fold:
        folded: Fold = dict(self.live)
        folded.update({key: None for key in self.dead})
        return folded


def _write(store: RecordStore, model: _Model, op: Op, clock: FakeClock) -> None:
    """Apply one write to the store and to the model. The model goes first: a write that raises
    inside a compaction has already been appended, so the model must hold it."""
    name, kind_index, id_index, value_index = op
    key = (KINDS_USED[kind_index % len(KINDS_USED)], IDS[id_index % len(IDS)])
    clock.advance(milliseconds=1)
    if name == "up":
        data = {"value": VALUES[value_index % len(VALUES)]}
        changed = model.upsert(key, data)
        assert store.upsert(key[0], key[1], data) is changed
    elif name == "del":
        changed = model.tombstone(key)
        assert store.tombstone(key[0], key[1]) is changed


def _lines(path: Path) -> list[bytes]:
    return [piece for piece in path.read_bytes().split(b"\n") if piece]


def _fold(lines: Iterable[bytes]) -> Fold:
    """Last line wins, read with plain ``json``. A tombstone folds to ``None``."""
    folded: Fold = {}
    for raw in lines:
        entry = json.loads(raw)
        folded[(entry["kind"], entry["id"])] = entry["data"] if entry["op"] == "upsert" else None
    return folded


def _record_paths(layout: Layout) -> list[Path]:
    """Every ``*.jsonl`` file of the records folder (a ``.tmp`` leftover does not match)."""
    return sorted(layout.records.rglob("*.jsonl")) if layout.records.is_dir() else []


def _replay(layout: Layout) -> Fold:
    folded: Fold = {}
    for path in _record_paths(layout):
        folded.update(_fold(_lines(path)))
    return folded


def _live(folded: Fold) -> dict[Key, dict[str, Any]]:
    return {key: data for key, data in folded.items() if data is not None}


def _view(store: RecordStore) -> dict[Key, dict[str, Any]]:
    return {(kind, rid): data for kind in KINDS_USED for rid, data in store.live(kind)}


def _one_line_per_id(path: Path) -> bool:
    lines = _lines(path)
    return len(lines) == len(_fold(lines))


@lru_cache(maxsize=512)
def _paths_of_kind(layout: Layout, kind: str) -> tuple[Path, ...]:
    return tuple(sorted({layout.file_for_id(kind, rid) for rid in IDS}))


def _files_of(layout: Layout, kinds: tuple[str, ...]) -> list[Path]:
    paths = {path for kind in kinds for path in _paths_of_kind(layout, kind)}
    return sorted(path for path in paths if path.is_file())


def _due_files(
    layout: Layout, kinds: tuple[str, ...], *, forced: bool, threshold: int
) -> list[Path]:
    """The files that ``compact`` rewrites: any with a superseded line (forced), or only the
    ones over the threshold (more than twice as many lines as ids)."""
    due = []
    for path in _files_of(layout, kinds):
        lines = _lines(path)
        keys = len(_fold(lines))
        if len(lines) > keys if forced else len(lines) >= threshold and len(lines) > 2 * keys:
            due.append(path)
    return due


# -- 1. compaction equals the model -----------------------------------------------------------------


def _compact_and_check(
    store: RecordStore, layout: Layout, clock: FakeClock, model: _Model, step: Op, threshold: int
) -> None:
    name = step[0]
    kind = KINDS_USED[step[1] % len(KINDS_USED)] if name == "compact_kind" else None
    kinds = (kind,) if kind else KINDS_USED
    forced = name != "soft"
    due = _due_files(layout, kinds, forced=forced, threshold=threshold)
    assert store.compact(kind, force=forced) == len(due)
    assert all(_one_line_per_id(path) for path in due)
    if not forced:  # a plain compaction leaves no file over the threshold
        assert not _due_files(layout, kinds, forced=False, threshold=threshold)
        return
    assert all(_one_line_per_id(path) for path in _files_of(layout, kinds))
    # A second compaction is a no-op: same bytes, same size and mtime.
    stamps, snapshot = store.shard_stamps(), tree_snapshot(layout.records)
    assert store.compact(kind, force=True) == 0
    assert store.compact(kind) == 0
    assert store.shard_stamps() == stamps
    assert tree_snapshot(layout.records) == snapshot
    # A reopen of the compacted base gives the same live records.
    assert _view(_open(layout.root, clock, read_only=True)) == model.live


def _check(
    store: RecordStore, layout: Layout, model: _Model, *, auto: bool, threshold: int
) -> None:
    assert _view(store) == model.live
    for key in model.fold():  # a live record reads back, a tombstoned one reads as absent
        assert store.get(*key) == model.live.get(key)
    # Last-wins over the lines on disk is exactly the live records plus the tombstones.
    assert _replay(layout) == model.fold()
    if auto:  # the automatic compaction leaves no file over the threshold
        assert not _due_files(layout, KINDS_USED, forced=False, threshold=threshold)


@settings(max_examples=30, deadline=None)
@given(
    steps=_sequences(STEPS, min_size=10, max_size=60),
    threshold=st.sampled_from([2, 3, 5, COMPACT_MIN_LINES]),
    auto=st.booleans(),
)
def test_compaction_always_leaves_the_state_the_model_predicts(
    steps: list[Op], threshold: int, auto: bool
) -> None:
    with tempfile.TemporaryDirectory() as folder, _threshold(threshold):
        base = Path(folder) / "base"
        layout, clock, model = Layout(base), FakeClock(), _Model()
        store = _open(base, clock, auto_compact=auto)
        for step in steps:
            if step[0] == "reopen":
                store.close()
                seen = _view(store)
                store = _open(base, clock, auto_compact=auto)
                assert _view(store) == seen == model.live
            elif step[0] in ("compact", "compact_kind", "soft"):
                _compact_and_check(store, layout, clock, model, step, threshold)
            else:
                _write(store, model, step, clock)
            _check(store, layout, model, auto=auto, threshold=threshold)
        store.close()
        assert _view(_open(base, clock, read_only=True)) == model.live
        store.compact(force=True)
        assert all(_one_line_per_id(path) for path in _record_paths(layout))
        assert _replay(layout) == model.fold()
        assert _view(_open(base, clock, read_only=True)) == model.live


@settings(max_examples=6, deadline=None)
@given(
    churn=st.integers(COMPACT_MIN_LINES, 3 * COMPACT_MIN_LINES),
    spread=st.integers(1, 3),
)
def test_automatic_compaction_with_the_real_threshold_bounds_a_file(
    churn: int, spread: int
) -> None:
    """No patched threshold: a file that is rewritten over and over stays under the limit."""
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder) / "base"
        layout, clock, model = Layout(base), FakeClock(), _Model()
        store = _open(base, clock)
        ids = IDS[:spread]  # the first three ids share one shard
        for n in range(churn):
            clock.advance(milliseconds=1)
            data = {"n": n}
            model.upsert(("doc", ids[n % spread]), data)
            store.upsert("doc", ids[n % spread], data)
            for path in _record_paths(layout):
                lines = len(_lines(path))
                assert lines < COMPACT_MIN_LINES or lines <= 2 * len(_fold(_lines(path)))
        assert _view(store) == model.live
        assert _replay(layout) == model.fold()


# -- 2. a torn tail ---------------------------------------------------------------------------------


@dataclass
class _Torn:
    path: Path
    damaged: bytes  # the file as the crash left it
    expected: Fold  # what the surviving lines say
    torn: bool  # the file now ends with a fragment (not a clean end, not a whole last line)
    last_key: Key  # the record the cut line belonged to


def _build(base: Path, ops: list[Op], *, auto: bool) -> tuple[Layout, FakeClock]:
    clock = FakeClock()
    store, model = _open(base, clock, auto_compact=auto), _Model()
    for op in ops:
        _write(store, model, op, clock)
    store.close()
    return Layout(base), clock


def _tear(layout: Layout, pick: int, cut: Callable[[bytes], int]) -> _Torn:
    """Cut the last line of one record file after ``cut(last line)`` bytes (0 = the whole line
    is gone, its length = the line is whole but has no newline)."""
    paths = _record_paths(layout)
    path = paths[pick % len(paths)]
    raw = path.read_bytes()
    assert raw.endswith(b"\n")
    head, separator, last = raw[:-1].rpartition(b"\n")
    keep = cut(last)
    assert 0 <= keep <= len(last)
    last_entry = json.loads(last)
    lines = _lines(path)
    expected: Fold = {}
    for other in paths:
        if other != path:
            expected.update(_fold(_lines(other)))
    expected.update(_fold(lines if keep == len(last) else lines[:-1]))
    damaged = head + separator + last[:keep]
    path.write_bytes(damaged)
    return _Torn(
        path, damaged, expected, 0 < keep < len(last), (last_entry["kind"], last_entry["id"])
    )


def _torn_scenario(ops: list[Op], pick: int, cut: Callable[[bytes], int], *, auto: bool) -> None:
    with tempfile.TemporaryDirectory() as folder, _threshold(3):
        base = Path(folder) / "base"
        layout, clock = _build(base, ops, auto=auto)
        damage = _tear(layout, pick, cut)
        path, expected, torn = damage.path, damage.expected, damage.torn
        rel = layout.relative(path)
        untouched = tree_snapshot(base)
        records_before = tree_snapshot(layout.records)

        # Reading drops only the torn line, and writes nothing (not even from a read-only repair).
        read = read_shard(path)
        assert read.truncated_tail is torn and read.corrupt_lines == []
        reader = _open(base, clock, read_only=True)
        assert _view(reader) == _live(expected)
        report = reader.repair()
        assert report.truncated == ((rel,) if torn else ())
        assert not (report.corrupt or report.newer or report.merged or report.unmerged)
        assert tree_snapshot(base) == untouched

        # A writable repair keeps the original in the bin, then the file reopens clean.
        writer = _open(base, clock)
        report = writer.repair()
        assert _view(writer) == _live(expected)
        if torn:
            assert report.truncated == (rel,)
            assert not (report.corrupt or report.newer or report.merged or report.unmerged)
            (copy,) = (p for p in layout.bin.rglob(path.name) if p.is_file())
            assert copy.read_bytes() == damage.damaged
            (manifest_path,) = layout.bin.glob("*/manifest.json")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            assert manifest["reason"] == "repair"
            assert [entry["original"] for entry in manifest["entries"]] == [f".tct/records/{rel}"]
            repaired = read_shard(path)
            assert not (repaired.truncated_tail or repaired.corrupt_lines or repaired.newer_version)
            raw = path.read_bytes()
            assert raw == b"" or raw.endswith(b"\n")  # the rewrite ends every line
            assert _one_line_per_id(path)
        else:
            assert report.is_empty()
            assert not layout.bin.exists()
        assert _replay(layout) == expected
        after = tree_snapshot(layout.records)
        assert set(after) == set(records_before)  # no file added, none lost
        for name, stamp in after.items():
            if name != rel or not torn:
                assert stamp == records_before[name]  # only the torn file was rewritten

        # A second repair, by the same store or by a fresh one, finds nothing and writes nothing.
        settled = tree_snapshot(base)
        assert writer.repair().is_empty()
        again = _open(base, clock)
        assert again.repair().is_empty()
        assert _view(again) == _live(expected)
        assert inspect(layout).is_empty()
        assert tree_snapshot(base) == settled


@settings(max_examples=30, deadline=None)
@given(
    ops=_sequences(WRITES, min_size=5, max_size=50),
    pick=st.integers(0, 1000),
    auto=st.booleans(),
    data=st.data(),
)
def test_a_torn_tail_costs_only_the_torn_line(
    ops: list[Op], pick: int, auto: bool, data: st.DataObject
) -> None:
    def cut(last: bytes) -> int:
        return data.draw(st.integers(0, len(last)), label="cut offset")

    _torn_scenario([("up", 0, 0, 0), *ops], pick, cut, auto=auto)


_FIXED: list[Op] = [
    ("up", 0, 0, 3),
    ("up", 0, 0, 4),
    ("up", 0, 1, 5),
    ("del", 0, 0, 0),
    ("up", 0, 0, 5),
]
_CUTS: dict[str, Callable[[bytes], int]] = {
    "nothing-left": lambda last: 0,
    "one-byte": lambda last: 1,
    "half": lambda last: len(last) // 2,
    "inside-a-character": lambda last: last.index(NIHON.encode()) + 1,
    "all-but-the-brace": lambda last: len(last) - 1,
    "whole-line-no-newline": lambda last: len(last),
}


@pytest.mark.parametrize("auto", [False, True], ids=["plain", "auto-compact"])
@pytest.mark.parametrize("cut", list(_CUTS.values()), ids=list(_CUTS))
def test_a_torn_tail_at_the_edge_offsets(cut: Callable[[bytes], int], auto: bool) -> None:
    _torn_scenario(_FIXED, 0, cut, auto=auto)


@settings(max_examples=20, deadline=None)
@given(
    ops=_sequences(WRITES, min_size=5, max_size=40),
    pick=st.integers(0, 1000),
    data=st.data(),
)
def test_an_append_after_a_torn_tail_never_joins_the_fragment(
    ops: list[Op], pick: int, data: st.DataObject
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder) / "base"
        layout, clock = _build(base, [("up", 0, 0, 0), *ops], auto=False)
        damage = _tear(layout, pick, lambda last: data.draw(st.integers(0, len(last))))
        rel = layout.relative(damage.path)
        kind, rid = damage.last_key
        expected = dict(_live(damage.expected))
        expected[damage.last_key] = {"value": "after the tear"}

        store = _open(base, clock, auto_compact=False)
        clock.advance(seconds=1)
        store.upsert(kind, rid, {"value": "after the tear"})
        store.close()
        assert _view(_open(base, clock, read_only=True)) == expected
        read = read_shard(damage.path)
        assert read.truncated_tail is False
        assert len(read.corrupt_lines) == (1 if damage.torn else 0)  # the fragment, on its own line
        assert read.records[-1].data == {"value": "after the tear"}

        # The next writable open repairs the fragment, which is a corrupt middle line by now.
        report = _open(base, clock).repair()
        assert report.corrupt == ((rel,) if damage.torn else ())
        assert _view(_open(base, clock, read_only=True)) == expected
        assert inspect(layout).is_empty()
        assert _live(_replay(layout)) == expected


# -- 3. an interrupted compaction -------------------------------------------------------------------


class _Crash(Exception):
    """The simulated crash: raised in the place where ``os.replace`` would have run."""


@contextmanager
def _replace_fails_at(call: int) -> Iterator[list[int]]:
    """Make the ``call``-th atomic replace of a record file raise (nothing is replaced)."""
    real = jsonl_module.atomic_replace
    calls = [0]

    def flaky(source: Path, target: Path) -> None:
        calls[0] += 1
        if calls[0] == call:
            raise _Crash(f"crash before replacing {target.name}")
        real(source, target)

    with mock.patch.object(jsonl_module, "atomic_replace", flaky):
        yield calls


@settings(max_examples=30, deadline=None)
@given(
    ops=_sequences(WRITES, min_size=10, max_size=100),
    crash_at=st.integers(1, 4),
    garbage=st.one_of(st.none(), st.binary(max_size=80)),
    restart=st.booleans(),
)
def test_an_interrupted_forced_compaction_loses_nothing(
    ops: list[Op], crash_at: int, garbage: bytes | None, restart: bool
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder) / "base"
        layout, clock, model = Layout(base), FakeClock(), _Model()
        store = _open(base, clock, auto_compact=False)
        for op in ops:
            _write(store, model, op, clock)
        store.close()
        files = _record_paths(layout)
        before = {path: path.read_bytes() for path in files}
        due = _due_files(layout, KINDS_USED, forced=True, threshold=0)

        with _replace_fails_at(crash_at) as calls:
            try:
                store.compact(force=True)
                crashed = False
            except _Crash:
                crashed = True
        assert crashed == (len(due) >= crash_at)
        assert calls[0] == min(len(due), crash_at)

        # The files before the crash are compacted; the others are whole and unchanged.
        done = due[: crash_at - 1] if crashed else due
        for path in files:
            if path in done:
                assert _one_line_per_id(path)
            else:
                assert path.read_bytes() == before[path]
        leftover = None
        if crashed:
            target = due[crash_at - 1]
            leftover = target.with_name(target.name + ".tmp")
            assert leftover.is_file()
            assert _one_line_per_id(leftover)  # a whole compacted copy that never took its place
            assert _fold(_lines(leftover)) == _fold(_lines(target))
            if garbage is not None:  # the crash came while the temporary file was being written
                leftover.write_bytes(garbage)

        # The leftover is invisible to reads; no live data was lost.
        assert inspect(layout).is_empty()
        assert [p for p in record_files(layout) if p.name.endswith(".tmp")] == []
        assert _replay(layout) == model.fold()
        assert _view(store) == model.live  # the store that failed is still usable
        reader = _open(base, clock, read_only=True)
        assert _view(reader) == model.live
        assert set(reader.shard_stamps()) == {layout.relative(path) for path in files}

        # A later compaction succeeds, in the same process or after a restart.
        survivor = store
        if restart:
            survivor = _open(base, clock)
            assert survivor.repair().is_empty()
            assert _view(survivor) == model.live
        assert survivor.compact(force=True) == len(due) - len(done)
        assert leftover is None or not leftover.exists()  # the replace consumed it
        assert all(_one_line_per_id(path) for path in _record_paths(layout))
        assert _replay(layout) == model.fold()
        assert survivor.compact(force=True) == 0
        assert _view(_open(base, clock, read_only=True)) == model.live


@settings(max_examples=30, deadline=None)
@given(
    ops=_sequences(WRITES, min_size=10, max_size=100),
    crash_at=st.integers(1, 5),
    threshold=st.sampled_from([2, 3, 5]),
)
def test_a_crash_inside_automatic_compaction_loses_no_write(
    ops: list[Op], crash_at: int, threshold: int
) -> None:
    with tempfile.TemporaryDirectory() as folder, _threshold(threshold):
        base = Path(folder) / "base"
        layout, clock, model = Layout(base), FakeClock(), _Model()
        store = _open(base, clock)
        applied = 0
        with _replace_fails_at(crash_at):
            for op in ops:
                applied += 1
                try:
                    _write(store, model, op, clock)
                except _Crash:
                    break  # the line was appended before the compaction began: it is on disk

        # The process is gone. A restart sees every write, and ignores the temporary file.
        assert inspect(layout).is_empty()
        assert _replay(layout) == model.fold()
        restarted = _open(base, clock)
        assert restarted.repair().is_empty()
        assert _view(restarted) == model.live
        for op in ops[applied:]:
            _write(restarted, model, op, clock)
        restarted.close()
        assert _replay(layout) == model.fold()
        assert _view(_open(base, clock, read_only=True)) == model.live
        # A file whose compaction crashed stays over the threshold until the next compaction.
        due = _due_files(layout, KINDS_USED, forced=False, threshold=threshold)
        assert restarted.compact() == len(due)
        assert not _due_files(layout, KINDS_USED, forced=False, threshold=threshold)
        restarted.compact(force=True)
        assert all(_one_line_per_id(path) for path in _record_paths(layout))
        assert _replay(layout) == model.fold()
