"""The record store: last write wins, tombstones, batches, sync, read-only, persistence."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import shard_of
from telcontar.core.repository import store as store_module
from telcontar.core.repository.jsonl import read_shard
from tests.support.clock import FakeClock
from tests.support.repository import make_store, read_text_lines

CONTENT_ID = "sha256:" + "ab" * 32


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "base"


def test_a_new_store_is_empty_and_creates_nothing(root: Path) -> None:
    store, layout, _ = make_store(root)
    assert store.get("doc", "01JD") is None
    assert list(store.live("doc")) == []
    assert store.shard_stamps() == {}
    assert not layout.tct.exists()


def test_upsert_then_get_returns_the_data(root: Path) -> None:
    store, layout, _ = make_store(root)
    assert store.upsert("doc", "01JD", {"path": "a.txt"}) is True
    assert store.get("doc", "01JD") == {"path": "a.txt"}
    expected = layout.records / "docs" / f"{shard_of('01JD')}.jsonl"
    assert expected.is_file()
    assert len(read_text_lines(expected)) == 1


def test_an_identical_upsert_writes_nothing(root: Path) -> None:
    store, layout, clock = make_store(root)
    store.upsert("doc", "01JD", {"path": "a.txt"})
    path = layout.file_for_id("doc", "01JD")
    before = path.read_bytes()
    clock.advance(seconds=5)
    assert store.upsert("doc", "01JD", {"path": "a.txt"}) is False
    assert path.read_bytes() == before


def test_a_changed_upsert_appends_a_line_and_the_last_one_wins(root: Path) -> None:
    store, layout, clock = make_store(root)
    store.upsert("doc", "01JD", {"v": 1})
    clock.advance(seconds=1)
    assert store.upsert("doc", "01JD", {"v": 2}) is True
    assert store.get("doc", "01JD") == {"v": 2}
    assert len(read_text_lines(layout.file_for_id("doc", "01JD"))) == 2


def test_lines_carry_the_clock_and_the_writer(root: Path) -> None:
    store, layout, clock = make_store(root)
    clock.advance(milliseconds=123)
    store.upsert("doc", "01JD", {})
    (record,) = read_shard(layout.file_for_id("doc", "01JD")).records
    assert (record.at, record.by, record.v) == ("2026-12-05T09:00:00.123Z", "tct/test", 1)


def test_a_tombstone_hides_the_record_and_keeps_the_line(root: Path) -> None:
    store, layout, _ = make_store(root)
    store.upsert("doc", "01JD", {"a": 1})
    assert store.tombstone("doc", "01JD") is True
    assert store.get("doc", "01JD") is None
    assert list(store.live("doc")) == []
    assert len(read_text_lines(layout.file_for_id("doc", "01JD"))) == 2
    assert store.tombstone("doc", "01JD") is False  # already gone
    assert store.tombstone("doc", "never-existed") is False
    assert store.upsert("doc", "01JD", {"a": 1}) is True  # it can come back


def test_get_and_live_return_copies(root: Path) -> None:
    store, _, _ = make_store(root)
    store.upsert("doc", "01JD", {"tags": ["a"]})
    store.get("doc", "01JD")["tags"].append("hacked")  # type: ignore[index]
    dict(store.live("doc"))["01JD"]["tags"].append("hacked")
    assert store.get("doc", "01JD") == {"tags": ["a"]}
    passed = {"tags": ["x"]}
    store.upsert("doc", "02JD", passed)
    passed["tags"].append("later")
    assert store.get("doc", "02JD") == {"tags": ["x"]}


def test_live_is_sorted_by_id_across_shards(root: Path) -> None:
    store, layout, _ = make_store(root)
    ids = [f"ID{n:03d}" for n in range(40)]
    for record_id in reversed(ids):
        store.upsert("doc", record_id, {"n": record_id})
    assert [i for i, _ in store.live("doc")] == ids
    assert len({layout.file_for_id("doc", i) for i in ids}) > 5


def test_kinds_are_routed_to_their_own_files(root: Path) -> None:
    store, layout, _ = make_store(root)
    store.upsert("content", CONTENT_ID, {"size": 1})
    store.upsert("fragment", f"{CONTENT_ID}#page=1", {"text": "a"})
    store.upsert("fragment", f"{CONTENT_ID}#page=2", {"text": "b"})
    store.upsert("concept", "C1", {"label": "x"})
    store.upsert("bundle", "B1", {})
    relative = set(store.shard_stamps())
    assert layout.relative(layout.file_for_id("content", CONTENT_ID)) in relative
    assert "graph/concepts.jsonl" in relative and "bundles.jsonl" in relative
    fragments = [r for r in relative if r.startswith("fragments/")]
    assert len(fragments) == 1  # both fragments follow their content id
    assert len(read_text_lines(layout.records / fragments[0])) == 2
    assert [i for i, _ in store.live("fragment")] == [
        f"{CONTENT_ID}#page=1",
        f"{CONTENT_ID}#page=2",
    ]


def test_the_kind_filter_of_live(root: Path) -> None:
    store, _, _ = make_store(root)
    store.upsert("concept", "C1", {"a": 1})
    store.upsert("entity", "E1", {"a": 2})
    assert [i for i, _ in store.live("concept")] == ["C1"]
    assert [i for i, _ in store.live("entity")] == ["E1"]


def test_invalid_kind_or_id_is_refused_without_writing(root: Path) -> None:
    store, layout, _ = make_store(root)
    for kind, record_id in (("nope", "1"), ("doc", ""), ("doc", "a\nb"), ("doc", "a\x00b")):
        with pytest.raises(TctError) as caught:
            store.upsert(kind, record_id, {})
        assert caught.value.code == ErrorCode.invalid_argument
    assert not layout.records.exists()


def test_data_that_json_cannot_hold_is_refused_and_leaves_no_trace(root: Path) -> None:
    store, layout, _ = make_store(root)
    store.upsert("doc", "01JD", {"ok": 1})
    for bad in ({"x": object()}, {"x": float("nan")}, {"x": {1, 2}}):
        with pytest.raises(TctError) as caught:
            store.upsert("doc", "01JD", bad)
        assert caught.value.code == ErrorCode.invalid_argument
    assert store.get("doc", "01JD") == {"ok": 1}
    assert len(read_text_lines(layout.file_for_id("doc", "01JD"))) == 1


def test_a_new_store_replays_the_files(root: Path) -> None:
    first, layout, clock = make_store(root)
    first.upsert("doc", "01JD", {"v": 1})
    first.upsert("doc", "01JD", {"v": 2})
    first.upsert("doc", "02JD", {"v": 3})
    first.tombstone("doc", "02JD")
    second, _, _ = make_store(root, clock=clock)
    assert second.get("doc", "01JD") == {"v": 2}
    assert second.get("doc", "02JD") is None
    assert [i for i, _ in second.live("doc")] == ["01JD"]


def test_a_store_notices_a_file_changed_by_another_writer(root: Path) -> None:
    first, _, clock = make_store(root)
    first.upsert("doc", "01JD", {"v": 1})
    assert first.get("doc", "01JD") == {"v": 1}
    other, _, _ = make_store(root, clock=clock)
    clock.advance(seconds=1)
    other.upsert("doc", "01JD", {"v": 99})
    assert first.get("doc", "01JD") == {"v": 99}


def test_a_batch_writes_each_file_once(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, layout, _ = make_store(root)
    calls: list[tuple[Path, int]] = []
    real = store_module.append_lines
    monkeypatch.setattr(
        store_module,
        "append_lines",
        lambda p, lines: (calls.append((p, len(lines))), real(p, lines))[1],
    )
    with store.batch():
        for n in range(30):
            store.upsert("doc", f"ID{n:02d}", {"n": n})
        assert store.get("doc", "ID05") == {"n": 5}  # reads inside a batch see pending writes
        assert not layout.records.exists()  # nothing is on disk yet
    paths = [p for p, _ in calls]
    assert len(paths) == len(set(paths)) > 1
    assert sum(n for _, n in calls) == 30


def test_batches_nest_and_flush_at_the_outermost_exit(root: Path) -> None:
    store, layout, _ = make_store(root)
    with store.batch():
        with store.batch():
            store.upsert("doc", "01JD", {})
        assert not layout.file_for_id("doc", "01JD").exists()
    assert layout.file_for_id("doc", "01JD").exists()


def test_a_batch_that_raises_still_writes_what_it_applied(root: Path) -> None:
    store, layout, _ = make_store(root)
    with pytest.raises(RuntimeError):
        with store.batch():
            store.upsert("doc", "01JD", {"a": 1})
            raise RuntimeError("boom")
    assert layout.file_for_id("doc", "01JD").exists()
    assert store.get("doc", "01JD") == {"a": 1}


def test_sync_fsyncs_touched_files_once(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, _, _ = make_store(root)
    synced: list[Path] = []
    monkeypatch.setattr(store_module, "fsync_file", synced.append)
    store.upsert("doc", "01JD", {})
    store.upsert("concept", "C1", {})
    store.sync()
    assert len(synced) == 2
    store.sync()
    assert len(synced) == 2  # nothing new since the last sync
    store.upsert("doc", "02JD", {})
    store.close()
    assert len(synced) == 3


def test_a_read_only_store_reads_but_refuses_every_write(root: Path) -> None:
    writer, _, clock = make_store(root)
    writer.upsert("doc", "01JD", {"a": 1})
    reader, _, _ = make_store(root, clock=clock, read_only=True)
    assert reader.get("doc", "01JD") == {"a": 1}
    for action in (
        lambda: reader.upsert("doc", "02JD", {}),
        lambda: reader.tombstone("doc", "01JD"),
        lambda: reader.compact(),
    ):
        with pytest.raises(TctError) as caught:
            action()
        assert caught.value.code == ErrorCode.kb_read_only


def test_shard_stamps_and_read_records_feed_the_state_db(root: Path) -> None:
    store, layout, clock = make_store(root)
    store.upsert("doc", "01JD", {"v": 1})
    clock.advance(seconds=1)
    store.upsert("doc", "01JD", {"v": 2})
    rel = layout.relative(layout.file_for_id("doc", "01JD"))
    stamps = store.shard_stamps()
    path = layout.records / rel
    assert stamps[rel] == (path.stat().st_size, path.stat().st_mtime_ns)
    replay = store.read_records(rel)
    assert [r.data for r in replay] == [{"v": 1}, {"v": 2}]  # a full replay, superseded lines too
    assert store.read_records("docs/00.jsonl") == []
    with pytest.raises(TctError):
        store.read_records("../kb.toml")


Operation = tuple[str, int, int]  # (op, id number, value)


@settings(max_examples=40, deadline=None)
@given(
    st.lists(
        st.tuples(st.sampled_from(["up", "up", "del"]), st.integers(0, 6), st.integers(0, 3)),
        max_size=60,
    ),
    st.integers(1, 8),
)
def test_replaying_the_files_always_equals_a_dictionary_model(
    operations: list[Operation], reopen_every: int
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder) / "base"
        clock = FakeClock()
        model: dict[str, dict[str, Any]] = {}
        store, _, _ = make_store(base, clock=clock, auto_compact=False)
        for index, (op, number, value) in enumerate(operations, start=1):
            record_id = f"ID{number}"
            clock.advance(milliseconds=1)
            if op == "up":
                store.upsert("doc", record_id, {"value": value})
                model[record_id] = {"value": value}
            else:
                store.tombstone("doc", record_id)
                model.pop(record_id, None)
            if index % reopen_every == 0:
                store.close()
                store, _, _ = make_store(base, clock=clock, auto_compact=False)
        store.close()
        reopened, _, _ = make_store(base, clock=clock)
        assert dict(reopened.live("doc")) == model
