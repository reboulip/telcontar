"""The scanner end to end, through the engine: first scan, rescans, errors, protected paths,
the racy rule, cancellation and the rebuild identity of the state it leaves."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode
from telcontar.core.ids import content_id_from_hex, hash_stream
from telcontar.core.repository.layout import TCT_DIR
from telcontar.core.state.scan import ScanResult
from tests.support.corpora import copy_corpus
from tests.support.scan import (
    LONG_AGO,
    build_tree,
    by_path,
    base_of,
    install,
    iter_files,
    listing,
    mutate_tree,
    normalized_projection,
    open_client,
    put,
    scan,
    scan_ids,
    scan_result,
    source_factory,
    start,
    state_counts,
    table_count,
)


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
def base(tmp_path: Path) -> Path:
    return tmp_path / "base"


async def test_the_first_scan_of_a_corpus_records_every_file(
    client: InProcessClient, base: Path
) -> None:
    truth = copy_corpus(ensure_corpus("household", "S"), base)
    kb = await start(client, base)
    result = await scan_result(client, kb)
    ScanResult.model_validate(result)  # the documented schema
    entries = [*truth["documents"], *truth["clutter"]]
    assert result["counts"]["new"] == len(entries)
    assert sum(result["counts"].values()) - result["counts"]["duplicate"] == len(entries)
    assert result["hashed_files"] == len(entries)
    assert result["hashed_bytes"] == sum(e["size_bytes"] for e in truth["documents"]) + sum(
        len((base / c["path"]).read_bytes()) for c in truth["clutter"]
    )
    assert result["errors"] == [] and result["skipped"] == dict.fromkeys(
        ("links", "sub_bases", "unreadable", "undecodable"), 0
    )
    items = by_path(await listing(client, kb))
    assert len(items) == len(entries)
    for entry in truth["documents"]:
        assert items[entry["path"]]["content_id"] == entry["content_id"]
        assert items[entry["path"]]["state"] == "new"
    # one scan event, tied to the job, with the shape the history documents
    handle = base_of(client, kb)
    [event] = handle.history.query(kinds=["scan"]).events
    assert event.data["scan_id"] == event.data["job_id"] == result["scan_id"]
    assert event.data["status"] == "completed" and event.actor == "in-process"
    assert event.data["counts"] == result["counts"]
    assert event.data["hashed"] == {
        "files": result["hashed_files"],
        "bytes": result["hashed_bytes"],
    }
    contents = {e["content_id"] for e in truth["documents"]}
    for entry in truth["clutter"]:
        with (base / entry["path"]).open("rb") as handle:
            contents.add(content_id_from_hex(hash_stream(handle)))
    assert event.data["records"] == {"doc": len(entries), "content": len(contents)}


async def test_an_unchanged_rescan_writes_nothing_hashes_nothing_and_adds_one_event(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = build_tree(base, 8)
    kb = await start(client, base)
    first = await scan_result(client, kb)
    assert first["hashed_files"] == len(files)
    handle = base_of(client, kb)
    stamps = handle.records.shard_stamps()
    assert stamps  # the first scan wrote records
    source = source_factory()
    install(monkeypatch, source=source)
    second = await scan_result(client, kb)
    assert handle.records.shard_stamps() == stamps  # zero lines written
    assert second["hashed_files"] == 0 and second["hashed_bytes"] == 0
    assert source.made[0].opened == []  # not one file was opened
    assert second["counts"]["unchanged"] == len(files)
    assert second["counts"]["new"] == second["counts"]["modified"] == 0
    assert len(scan_ids(handle)) == 2 and scan_ids(handle)[1] == second["scan_id"]
    assert table_count(handle, "scan_work") == 0  # the work of a finished scan is gone


async def test_a_rescan_hashes_only_what_changed_and_classifies_every_kind(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 8)
    kb = await start(client, base)
    await scan_result(client, kb)
    mutate_tree(base)
    result = await scan_result(client, kb)
    items = by_path(await listing(client, kb))
    assert items["notes/file-0.txt"]["state"] == "moved"
    assert items["notes/file-0.txt"]["from"] == "docs/file-0.txt"
    assert items["docs/renamed-2.txt"]["state"] == "moved"
    assert items["docs/renamed-2.txt"]["from"] == "docs/file-2.txt"
    assert items["docs/file-4.txt"]["state"] == "modified"
    assert items["docs/file-6.txt"]["state"] == "missing"
    assert (
        items["docs/copy-of-1.txt"]["state"] == "new" and items["docs/copy-of-1.txt"]["duplicate"]
    )
    assert (
        items["notes/file-1.txt"]["state"] == "unchanged" and items["notes/file-1.txt"]["duplicate"]
    )
    assert items["docs/brand-new.txt"]["state"] == "new"
    assert result["counts"] == {
        "new": 2,
        "unchanged": 4,
        "modified": 1,
        "moved": 2,
        "missing": 1,
        "ignored": 0,
        "duplicate": 2,
    }
    # a moved file keeps its mtime but not its path: moves, the edit, the copy and the new file
    assert result["hashed_files"] == 2 + 1 + 1 + 1
    # the next scan sees nothing new: last time's changes are now plain "unchanged"
    third = await scan_result(client, kb)
    assert third["counts"]["unchanged"] == 9 and third["counts"]["missing"] == 1
    assert third["hashed_files"] == 0
    assert state_counts(await listing(client, kb))["moved"] == 0


async def test_counts_and_the_listing_agree(client: InProcessClient, base: Path) -> None:
    build_tree(base, 8)
    kb = await start(client, base)
    await scan_result(client, kb)
    mutate_tree(base)
    result = await scan_result(client, kb)
    items = await listing(client, kb)
    counts = state_counts(items)
    assert {name: counts[name] for name in result["counts"] if name != "duplicate"} == {
        name: value for name, value in result["counts"].items() if name != "duplicate"
    }
    assert result["counts"]["duplicate"] == sum(1 for item in items if item["duplicate"])


async def test_a_file_that_comes_back_at_its_own_path_is_unchanged_again(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 4)
    kb = await start(client, base)
    await scan_result(client, kb)
    saved = base / "docs" / "file-0.txt"
    kept = saved.read_bytes()
    saved.rename(base.parent / "away.txt")
    assert (await scan_result(client, kb))["counts"]["missing"] == 1
    put(base, "docs/file-0.txt", kept.decode())
    result = await scan_result(client, kb)
    assert result["counts"]["missing"] == 0 and result["counts"]["unchanged"] == 4
    items = by_path(await listing(client, kb))
    assert items["docs/file-0.txt"]["state"] == "unchanged"


async def test_a_missing_file_that_returns_elsewhere_is_a_move_of_the_same_document(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 4)
    kb = await start(client, base)
    await scan_result(client, kb)
    before = by_path(await listing(client, kb))["docs/file-0.txt"]["doc_id"]
    (base / "docs" / "file-0.txt").rename(base.parent / "away.txt")
    await scan_result(client, kb)
    put(base, "elsewhere/back.txt", "content of file 0")
    await scan_result(client, kb)
    items = by_path(await listing(client, kb))
    assert items["elsewhere/back.txt"]["doc_id"] == before
    assert items["elsewhere/back.txt"]["state"] == "moved"
    assert items["elsewhere/back.txt"]["from"] == "docs/file-0.txt"


async def test_tctignore_hides_a_folder_and_removing_it_brings_the_documents_back(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 8)
    kb = await start(client, base)
    await scan_result(client, kb)
    (base / ".tctignore").write_text("/notes/\n", encoding="utf-8")
    source = source_factory()
    install(monkeypatch, source=source)
    result = await scan_result(client, kb)
    assert result["counts"]["ignored"] == 4 and result["counts"]["unchanged"] == 4
    assert result["hashed_files"] == 0 and not any(
        r.startswith("notes/") for r in source.made[0].opened
    )
    items = by_path(await listing(client, kb))
    assert {p for p, i in items.items() if i["state"] == "ignored"} == {
        f"notes/file-{n}.txt" for n in (1, 3, 5, 7)
    }
    (base / ".tctignore").write_text("", encoding="utf-8")
    result = await scan_result(client, kb)
    assert result["counts"]["ignored"] == 0 and result["counts"]["unchanged"] == 8
    assert result["counts"]["missing"] == 0 and result["hashed_files"] == 0


async def test_a_locked_file_is_reported_and_never_fails_the_scan(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 4)
    kb = await start(client, base)
    install(monkeypatch, source=source_factory(unreadable=("docs/file-2.txt",)))
    first = await scan_result(client, kb)
    assert first["counts"]["new"] == 3  # the locked file is not recorded: nothing is known of it
    assert [e["path"] for e in first["errors"]] == ["docs/file-2.txt"]
    assert "PermissionError" in first["errors"][0]["reason"]
    assert str(base) not in first["errors"][0]["reason"]
    install(monkeypatch)  # the lock is gone
    second = await scan_result(client, kb)
    assert second["counts"]["new"] == 1 and second["errors"] == []
    assert second["hashed_files"] == 1
    # now it is tracked, it was edited, and it is locked again: neither missing nor modified
    put(base, "docs/file-2.txt", "an edit nobody could read", mtime=LONG_AGO + 50)
    install(monkeypatch, source=source_factory(unreadable=("docs/file-2.txt",)))
    third = await scan_result(client, kb)
    assert third["counts"]["missing"] == 0 and third["counts"]["unchanged"] == 4
    assert [e["path"] for e in third["errors"]] == ["docs/file-2.txt"]
    assert by_path(await listing(client, kb))["docs/file-2.txt"]["state"] == "unchanged"


async def test_documents_under_an_unreadable_folder_are_not_missing(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 6)
    kb = await start(client, base)
    await scan_result(client, kb)
    install(monkeypatch, source=source_factory(hide_dir="docs"))
    result = await scan_result(client, kb)
    assert result["counts"]["missing"] == 0 and result["counts"]["unchanged"] == 6
    assert result["skipped"]["unreadable"] == 1
    assert {"path": "docs", "reason": "unreadable"} in result["errors"]


async def test_a_nested_base_protects_what_was_tracked_below_it(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 6)
    kb = await start(client, base)
    await scan_result(client, kb)
    (base / "docs" / TCT_DIR).mkdir()
    (base / "docs" / TCT_DIR / "kb.toml").write_text("kb_id = 'x'\n", encoding="utf-8")
    result = await scan_result(client, kb)
    assert result["skipped"]["sub_bases"] == 1
    assert result["counts"]["missing"] == 0 and result["counts"]["unchanged"] == 6


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs a privilege")
async def test_a_link_is_skipped_and_counted(client: InProcessClient, base: Path) -> None:
    build_tree(base, 2)
    os.symlink(base / "docs" / "file-0.txt", base / "alias.txt")
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["skipped"]["links"] == 1 and result["counts"]["new"] == 2


@pytest.mark.skipif(sys.platform != "linux", reason="needs names that are not valid UTF-8")
async def test_a_name_that_cannot_be_recorded_is_skipped_and_counted(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 2)
    with open(os.path.join(os.fsencode(base), b"bad-\xff-name.txt"), "wb") as handle:
        handle.write(b"x")
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["skipped"]["undecodable"] == 1 and result["counts"]["new"] == 2


async def test_empty_files_are_documents_and_duplicates_of_each_other(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 2)
    put(base, "empty-1.txt", "")
    put(base, "empty-2.txt", "")
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["counts"]["new"] == 4 and result["counts"]["duplicate"] == 2
    items = by_path(await listing(client, kb))
    assert items["empty-1.txt"]["duplicate"] and items["empty-2.txt"]["duplicate"]


async def test_batches_do_not_change_the_outcome(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 8)
    kb = await start(client, base)
    install(monkeypatch, fingerprint_batch=3, commit_batch=2)
    await scan_result(client, kb)
    mutate_tree(base)
    result = await scan_result(client, kb)
    assert result["counts"]["moved"] == 2 and result["counts"]["new"] == 2
    assert len(await listing(client, kb)) == 10


async def test_racy_files_are_hashed_again_until_they_are_old_enough(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 3)
    stamp = put(base, "docs/file-0.txt", "content of file 0", mtime=LONG_AGO + 1000)
    racy_now = stamp.stat().st_mtime_ns + 500_000_000  # the scan starts half a second later
    kb = await start(client, base)
    handle = base_of(client, kb)
    install(monkeypatch, now_ns=lambda: racy_now)
    assert (await scan_result(client, kb))["hashed_files"] == 3
    assert [r["path"] for r in handle.state.query("SELECT path FROM fp_untrusted")] == [
        "docs/file-0.txt"
    ]
    # the clock has moved on: the racy file is hashed once more, the others are trusted
    install(monkeypatch, now_ns=lambda: racy_now + 60_000_000_000)
    second = await scan_result(client, kb)
    assert second["hashed_files"] == 1 and second["counts"]["unchanged"] == 3
    assert handle.state.query("SELECT path FROM fp_untrusted") == []
    assert (await scan_result(client, kb))["hashed_files"] == 0


async def test_a_racy_file_is_not_trusted_even_when_the_cache_matches(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 2)
    stamp = put(base, "docs/file-0.txt", "content of file 0", mtime=LONG_AGO + 1000)
    kb = await start(client, base)
    await scan_result(client, kb)
    mtime = stamp.stat().st_mtime_ns
    install(monkeypatch, now_ns=lambda: mtime + 1_000_000_000)
    result = await scan_result(client, kb)
    assert result["hashed_files"] == 1  # file-0 looks racy now, so the cache is not used


async def test_cancel_during_the_fingerprint_phase_leaves_nothing_behind(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 8)
    kb = await start(client, base)
    jobs = client.engine.jobs

    def hook(point: str) -> None:
        if point == "fp_batch:1":
            for job in jobs.jobs(kb):
                jobs.cancel(job["job_id"])

    install(monkeypatch, hook=hook, fingerprint_batch=3)
    status = await scan(client, kb)
    assert status["state"] == "cancelled"
    handle = base_of(client, kb)
    assert await listing(client, kb) == [] and scan_ids(handle) == []
    assert handle.records.shard_stamps() == {}  # no record was written
    assert table_count(handle, "scan_work") == 0
    install(monkeypatch)
    result = await scan_result(client, kb)  # a new scan works from scratch
    assert result["counts"]["new"] == 8


async def test_cancel_after_the_commit_began_is_ignored_and_the_scan_completes(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_tree(base, 8)
    kb = await start(client, base)
    jobs = client.engine.jobs

    def hook(point: str) -> None:
        if point == "commit_batch:1":
            for job in jobs.jobs(kb):
                jobs.cancel(job["job_id"])

    install(monkeypatch, hook=hook, commit_batch=3)
    status = await scan(client, kb)
    assert status["state"] == "succeeded" and status["result"]["counts"]["new"] == 8
    assert len(scan_ids(base_of(client, kb))) == 1


async def test_a_second_scan_event_records_the_actor_and_scan_id(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 2)
    kb = await start(client, base)
    first = await scan_result(client, kb)
    second = await scan_result(client, kb)
    handle = base_of(client, kb)
    events = handle.history.query(kinds=["scan"], order="asc").events
    assert [e.data["scan_id"] for e in events] == [first["scan_id"], second["scan_id"]]
    assert {e.actor for e in events} == {"in-process"}


async def test_the_state_a_scan_leaves_survives_a_rebuild_and_a_lost_index(
    client: InProcessClient, base: Path, tct_home: Path
) -> None:
    build_tree(base, 8)
    (base / ".tctignore").write_text("/notes/file-5.txt\n", encoding="utf-8")
    kb = await start(client, base)
    await scan_result(client, kb)
    mutate_tree(base)
    await scan_result(client, kb)
    handle = base_of(client, kb)
    before = handle.state.dump_projection()
    assert before["documents"]
    await client.call("kb.rebuild", {"kb": kb})
    assert handle.state.dump_projection() == before
    listed = await listing(client, kb)
    # set the index aside (a test may move files inside tmp_path) and open the base again
    local = handle.local_dir
    await client.close_kb(kb)
    for suffix in ("", "-wal", "-shm"):
        source = local / f"state.db{suffix}"
        if source.exists():
            shutil.move(source, local / f"aside.db{suffix}")
    await client.open_kb(base)
    reopened = base_of(client, kb)
    assert reopened.state.dump_projection() == before
    assert await listing(client, kb) == listed
    # the lost fingerprints cost one full rehash, never another state
    again = await scan_result(client, kb)
    assert again["hashed_files"] == 8 and again["counts"]["missing"] == 1
    assert normalized_projection(reopened)["documents"]  # (used by the resume tests)


async def test_the_scan_works_on_a_tree_with_nothing_in_it(
    client: InProcessClient, base: Path
) -> None:
    base.mkdir()
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["counts"] == dict.fromkeys(
        ("new", "unchanged", "modified", "moved", "missing", "ignored", "duplicate"), 0
    )
    assert await listing(client, kb) == []
    assert len(scan_ids(base_of(client, kb))) == 1


async def test_the_scan_never_changes_a_user_file(client: InProcessClient, base: Path) -> None:
    files = build_tree(base, 6)
    before = {p: (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes()) for p in iter_files(base)}
    kb = await start(client, base)
    await scan_result(client, kb)
    await scan_result(client, kb)
    after = {p: (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes()) for p in iter_files(base)}
    assert after == before and len(after) == len(files)
    assert all(p.stat().st_mtime == LONG_AGO for p in after)


async def test_a_hash_is_the_sha256_of_the_bytes(client: InProcessClient, base: Path) -> None:
    build_tree(base, 2)
    kb = await start(client, base)
    await scan_result(client, kb)
    for item in await listing(client, kb):
        with (base / item["path"]).open("rb") as handle:
            assert item["content_id"] == content_id_from_hex(hash_stream(handle))


async def test_an_unreadable_tctignore_fails_the_job_with_a_clear_error(
    client: InProcessClient, base: Path
) -> None:
    build_tree(base, 2)
    kb = await start(client, base)
    (base / ".tctignore").mkdir()  # not a file
    status = await scan(client, kb)
    assert status["state"] == "failed" and status["error"]["code"] == ErrorCode.kb_invalid
    shutil.rmtree(base / ".tctignore")  # test code may remove its own files
    (base / ".tctignore").write_bytes(b"\xff\xfe\xfa")  # not UTF-8
    status = await scan(client, kb)
    assert status["state"] == "failed" and status["error"]["code"] == ErrorCode.kb_invalid
    (base / ".tctignore").write_text("*.tmp\n", encoding="utf-8")
    assert (await scan_result(client, kb))["counts"]["new"] == 2  # a failed scan blocks nothing
