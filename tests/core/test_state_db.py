"""``StateDB``: projection, catch-up, rebuild, crash and corruption recovery, threads, busy errors."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.documents import ContentRepository, DocumentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.repository.base import KnowledgeBase, init_base, open_base
from telcontar.core.repository.kbtoml import update_kb_toml
from telcontar.core.state import db as db_module
from telcontar.core.state.db import StateDB
from telcontar.core.state.migrations import LOCAL_TABLES, PROJECTION_TABLES, SCHEMA_VERSION
from tests.support.clock import FakeClock
from tests.support.documents import SCAN_1, SCAN_2, Repos, content_id, make_repos
from tests.support.repository import counter_ids, line, lock_is_free, write_lines
from tests.support.state import open_state, populate

AT = "2026-12-05T09:00:00.000Z"


class Boom(BaseException):
    """Stands for a crash: not an ``Exception``, so nothing may swallow it."""


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    (tmp_path / "base").mkdir()
    return make_repos(tmp_path / "base")


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "local" / "state.db"


@pytest.fixture
def opened() -> Iterator[Callable[..., StateDB]]:
    """``open_state`` that closes everything it opened when the test ends."""
    created: list[StateDB] = []

    def factory(repos: Repos, path: Path, **kwargs: Any) -> StateDB:
        state = open_state(repos, path, **kwargs)
        created.append(state)
        return state

    yield factory
    for state in created:
        state.close()


def remove_db_files(path: Path) -> None:
    """Delete ``state.db`` and its sidecars (test code only: the package never deletes)."""
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def rows_of(db: StateDB, table: str) -> list[dict[str, Any]]:
    return db.dump_projection()[table]


def replayed(db: StateDB) -> set[str]:
    return {row["rel"] for row in db.query("SELECT rel FROM record_shards")}


# -- the projection -------------------------------------------------------------------------------


def test_open_projects_documents_versions_contents_and_fields(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    made = populate(repos)
    db = opened(repos, db_path)
    dump = db.dump_projection()
    docs = {row["path"]: row for row in dump["documents"]}
    assert set(docs) == {
        "contracts/alpha.pdf",
        "reports/beta.docx",
        "reports/copy of beta.docx",
        "archive/gamma.txt",
        "notes/delta.md",
        "old/epsilon.txt",
    }
    alpha = docs["contracts/alpha.pdf"]
    assert alpha["doc_id"] == made.docs["plain"] and alpha["content_id"] == made.contents["plain"]
    assert alpha["excluded"] == 1 and alpha["quarantined"] == 0 and alpha["ignored"] == 0
    assert alpha["shard"] == f"docs/{repos.layout.file_for_id('doc', alpha['doc_id']).name}"
    assert (alpha["first_seen_scan"], alpha["last_change_kind"]) == (
        docs["reports/beta.docx"]["first_seen_scan"],
        "new",
    )
    moved = docs["archive/gamma.txt"]
    assert moved["last_change_kind"] == "moved" and moved["last_change_from"] == "inbox/gamma.txt"
    assert moved["last_change_scan"] == SCAN_2
    gone = docs["old/epsilon.txt"]
    assert gone["missing_since"] is not None and gone["missing_scan"] == SCAN_2
    assert alpha["missing_since"] is None
    edited = docs["notes/delta.md"]
    assert edited["content_id"] == made.contents["edit-v2"]
    [version] = [v for v in dump["doc_versions"] if v["doc_id"] == edited["doc_id"]]
    assert (version["seq"], version["content_id"]) == (0, made.contents["edit"])
    assert version["scan"] == SCAN_2 and version["until"] is not None


def test_contents_and_fields_are_projected_with_their_provenance(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    made = populate(repos)
    dump = opened(repos, db_path).dump_projection()
    contents = {row["content_id"]: row for row in dump["contents"]}
    plain = contents[made.contents["plain"]]
    assert plain["size"] == 105 and json.loads(plain["embedded_json"]) == {
        "title": "Alpha deck",
        "author": "Ada",
    }
    assert contents[made.contents["lose"]]["failed_reason"] == "unreadable"
    assert contents[made.contents["lose"]]["embedded_json"] is None
    fields = {(f["owner_kind"], f["name"]): f for f in dump["fields"]}
    title = fields[("doc", "title")]
    assert title["owner_id"] == made.docs["plain"] and json.loads(title["value_json"]) == "Alpha"
    assert title["source"] == "filename" and title["confidence"] == 0.9
    author = fields[("content", "author")]
    assert author["owner_id"] == made.contents["plain"]
    assert json.loads(author["value_json"]) == {"name": "Ada"}
    date = fields[("content", "date")]
    assert json.loads(date["basis_json"])["prompt_version"] == "p1"
    assert date["basis_content_id"] == made.contents["plain"]
    assert date["shard"].startswith("contents/") and title["shard"].startswith("docs/")


def test_the_dump_holds_the_projection_tables_only_in_primary_key_order(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos, extra=8)
    dump = opened(repos, db_path).dump_projection()
    assert set(dump) == set(PROJECTION_TABLES)
    assert json.loads(json.dumps(dump)) == dump  # plain JSON values
    ids = [row["doc_id"] for row in dump["documents"]]
    assert ids == sorted(ids) and len(ids) == 14
    keys = [(f["owner_kind"], f["owner_id"], f["name"]) for f in dump["fields"]]
    assert keys == sorted(keys)


def test_the_local_tables_are_not_in_the_dump(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    db = opened(repos, db_path)
    with db.transaction() as conn:
        conn.execute("INSERT INTO fp_untrusted(path) VALUES('a.txt')")
    dump = db.dump_projection()
    assert not set(dump) & set(LOCAL_TABLES) and "meta" not in dump and "record_shards" not in dump


def test_a_base_with_no_records_opens_empty(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    db = opened(repos, db_path)
    assert all(rows == [] for rows in db.dump_projection().values())
    assert db.catch_up().shards_replayed == 0


# -- catch-up -------------------------------------------------------------------------------------


def test_unchanged_shards_are_not_replayed_again(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    first = db.query("SELECT value FROM meta WHERE key = 'last_catch_up_at'")
    again = db.catch_up()
    assert (again.shards_replayed, again.shards_removed, again.ignored_changed) == (0, 0, 0)
    assert db.query("SELECT value FROM meta WHERE key = 'last_catch_up_at'") == first
    db.close()
    reopened = opened(repos, db_path)
    assert reopened.catch_up().shards_replayed == 0


def test_only_the_changed_shard_is_replayed(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    made = populate(repos, extra=10)
    db = opened(repos, db_path)
    before = db.dump_projection()
    assert repos.docs.mark_present(made.docs["to_lose"], scan=SCAN_2)
    report = db.catch_up()
    assert report.shards_replayed == 1 and report.shards_removed == 0
    after = db.dump_projection()
    changed = [
        new for old, new in zip(before["documents"], after["documents"], strict=True) if old != new
    ]
    assert [row["doc_id"] for row in changed] == [made.docs["to_lose"]]
    assert changed[0]["missing_since"] is None


def test_new_records_are_picked_up_by_catch_up_and_by_a_reopen(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    doc_id = repos.docs.create("late/zeta.txt", content_id("zeta"), scan=SCAN_2)
    repos.contents.ensure(content_id("zeta"), size=7)
    report = db.catch_up()
    assert report.shards_replayed >= 2 and (report.documents, report.contents) == (7, 7)
    live = db.dump_projection()
    db.close()
    assert opened(repos, db_path).dump_projection() == live
    assert any(row["doc_id"] == doc_id for row in live["documents"])


def test_a_tombstone_removes_the_rows_of_its_record(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    made = populate(repos)
    db = opened(repos, db_path)
    assert repos.store.tombstone("doc", made.docs["to_edit"])
    assert repos.store.tombstone("content", made.contents["plain"])
    db.catch_up()
    dump = db.dump_projection()
    assert made.docs["to_edit"] not in {row["doc_id"] for row in dump["documents"]}
    assert not [v for v in dump["doc_versions"] if v["doc_id"] == made.docs["to_edit"]]
    assert made.contents["plain"] not in {row["content_id"] for row in dump["contents"]}
    assert not [f for f in dump["fields"] if f["owner_id"] == made.contents["plain"]]
    assert [f["name"] for f in dump["fields"] if f["owner_kind"] == "doc"] == ["title"]


def test_the_last_line_of_a_record_wins(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    doc_id = repos.docs.create("a.txt", content_id("a"), scan=SCAN_2)
    repos.clock.advance(minutes=1)
    repos.docs.record_move(doc_id, "b.txt", scan=SCAN_2)
    repos.clock.advance(minutes=1)
    repos.docs.record_move(doc_id, "c.txt", scan=SCAN_2)
    db = opened(repos, db_path)
    [row] = rows_of(db, "documents")
    assert row["path"] == "c.txt" and row["last_change_from"] == "b.txt"


def test_a_record_file_that_vanished_loses_its_rows_and_its_watermark(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    made = populate(repos, extra=10)
    db = opened(repos, db_path)
    victim = repos.layout.file_for_id("doc", made.docs["plain"])
    rel = f"docs/{victim.name}"
    expected = {row["doc_id"] for row in rows_of(db, "documents") if row["shard"] == rel}
    assert made.docs["plain"] in expected and rel in replayed(db)
    victim.unlink()
    report = db.catch_up()
    assert report.shards_removed == 1 and report.shards_replayed == 0
    remaining = {row["doc_id"] for row in rows_of(db, "documents")}
    assert not remaining & expected and remaining
    assert rel not in replayed(db)
    assert not [f for f in rows_of(db, "fields") if f["shard"] == rel]


def test_replaying_every_shard_twice_gives_the_same_dump(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos, extra=6)
    db = opened(repos, db_path)
    once = db.dump_projection()
    with db.transaction() as conn:
        conn.execute("DELETE FROM record_shards")  # forget every watermark: all shards replay
    report = db.catch_up()
    assert report.shards_replayed == len(replayed(db)) > 0
    assert db.dump_projection() == once
    with db.transaction() as conn:
        conn.execute("DELETE FROM record_shards")
    db.catch_up()
    assert db.dump_projection() == once


def test_stamps_are_recorded_per_shard(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    stamps = repos.store.shard_stamps()
    marks = {
        row["rel"]: (row["size"], row["mtime_ns"])
        for row in db.query("SELECT * FROM record_shards")
    }
    assert marks == {
        rel: stamp for rel, stamp in stamps.items() if rel.startswith(("docs/", "contents/"))
    }


def test_shards_of_other_kinds_are_not_watermarked(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    repos.store.upsert("bundle", "01JBUNDLE", {"members": []})
    repos.store.upsert("ku", "01JKU", {"text": "x"})
    db = opened(repos, db_path)
    assert all(rel.startswith(("docs/", "contents/", "fragments/")) for rel in replayed(db))
    assert db.catch_up().shards_replayed == 0


def test_fragment_records_are_projected_replaced_and_rebuilt(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    cid = content_id("plain")
    data = {"seq": 0, "locator": "page=1", "text_hash": "sha256:aa", "chars": 40, "tokens": 10}
    repos.store.upsert("fragment", f"{cid}#page=1", data)
    repos.store.upsert("fragment", f"{cid}#page=2", {**data, "seq": 1, "locator": "page=2"})
    db = opened(repos, db_path)
    rows = db.query("SELECT fragment_id, content_id, seq, tokens FROM fragments ORDER BY seq")
    assert [(r["fragment_id"], r["content_id"], r["seq"]) for r in rows] == [
        (f"{cid}#page=1", cid, 0),
        (f"{cid}#page=2", cid, 1),
    ]
    repos.store.tombstone("fragment", f"{cid}#page=2")
    db.catch_up()
    assert [r["locator"] for r in db.query("SELECT locator FROM fragments")] == ["page=1"]
    before = db.dump_projection()
    db.rebuild()
    assert db.dump_projection() == before


# -- crash, delete, rebuild ----------------------------------------------------------------------


def test_deleting_state_db_and_reopening_gives_the_same_dump(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos, extra=5)
    (repos.layout.root / ".tctignore").write_text("extra/file 3.txt\n", encoding="utf-8")
    db = opened(repos, db_path)
    before = db.dump_projection()
    assert any(row["ignored"] for row in before["documents"])
    db.close()
    remove_db_files(db_path)
    assert not db_path.exists()
    assert opened(repos, db_path).dump_projection() == before


def test_rebuild_in_place_gives_the_same_dump_and_keeps_the_file(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos, extra=5)
    db = opened(repos, db_path)
    before = db.dump_projection()
    inode = os.stat(db_path).st_ino
    report = db.rebuild()
    assert db.dump_projection() == before
    assert report.shards_replayed == len(replayed(db)) > 0
    assert (report.documents, report.contents) == (
        len(before["documents"]),
        len(before["contents"]),
    )
    if sys.platform != "win32":
        assert os.stat(db_path).st_ino == inode
    assert db_path.exists() and not list(db_path.parent.glob("state.db.corrupt-*"))


def test_rebuild_repairs_a_damaged_projection_and_keeps_local_tables(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    good = db.dump_projection()
    with db.transaction() as conn:
        conn.execute("DELETE FROM documents WHERE path LIKE 'reports/%'")
        conn.execute("UPDATE contents SET size = -1")
        conn.execute("INSERT INTO fingerprints(path, size, mtime_ns) VALUES('a.txt', 1, 2)")
        conn.execute("INSERT INTO fp_untrusted(path) VALUES('a.txt')")
        conn.execute(
            "INSERT INTO search_fts(text, kind, ref, locator) VALUES('hello', 'doc', 'x', 'p1')"
        )
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('last_catch_up_at', 'old')"
            " ON CONFLICT(key) DO NOTHING"
        )
    assert db.dump_projection() != good
    db.rebuild("index")
    assert db.dump_projection() == good
    # the index is cleared (and refilled from the field values by the replay)
    assert db.query("SELECT COUNT(*) FROM search_fts WHERE kind = 'doc'")[0][0] == 0
    assert [tuple(r) for r in db.query("SELECT path, size FROM fingerprints")] == [("a.txt", 1)]
    assert [r[0] for r in db.query("SELECT path FROM fp_untrusted")] == ["a.txt"]
    assert db.query("SELECT value FROM meta WHERE key = 'last_rebuild_at'")


def test_the_graph_projection_cannot_be_rebuilt_and_nothing_is_locked_or_touched(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    before = db.dump_projection()
    held = threading.Event()
    release = threading.Event()

    def hold_the_lock() -> None:
        with db._lock:
            held.set()
            release.wait(10)

    holder = threading.Thread(target=hold_the_lock)
    holder.start()
    assert held.wait(5)
    try:
        # if rebuild("graph") waited for the lock, this would time out: it must answer at once
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(db.rebuild, "graph")
            with pytest.raises(TctError) as caught:
                future.result(timeout=2)
    finally:
        release.set()
        holder.join(5)
    assert caught.value.code == ErrorCode.not_supported
    assert db.dump_projection() == before


def test_a_crash_in_the_middle_of_a_catch_up_changes_nothing(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB], monkeypatch: pytest.MonkeyPatch
) -> None:
    populate(repos, extra=12)
    db = opened(repos, db_path)
    old_marks = {tuple(r) for r in db.query("SELECT rel, size, mtime_ns FROM record_shards")}
    with repos.store.batch():
        for number in range(12):
            repos.docs.create(
                f"later/file {number}.txt", content_id(f"later-{number}"), scan=SCAN_2
            )
    before_crash = db.dump_projection()
    original = StateDB._replay_shard
    calls = []

    def crashing(self: StateDB, conn: sqlite3.Connection, rel: str) -> None:
        calls.append(rel)
        if len(calls) == 3:
            raise Boom
        original(self, conn, rel)

    monkeypatch.setattr(StateDB, "_replay_shard", crashing)
    with pytest.raises(Boom):
        db.catch_up()
    assert len(calls) == 3
    monkeypatch.undo()
    # the transaction rolled back: neither rows nor watermarks moved
    assert db.dump_projection() == before_crash
    assert {
        tuple(r) for r in db.query("SELECT rel, size, mtime_ns FROM record_shards")
    } == old_marks
    db.close()
    recovered = opened(repos, db_path).dump_projection()
    fresh = opened(repos, db_path.with_name("fresh.db")).dump_projection()
    assert recovered == fresh
    assert len(recovered["documents"]) == 18 + 12


def test_a_crash_during_the_first_catch_up_leaves_a_usable_empty_database(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB], monkeypatch: pytest.MonkeyPatch
) -> None:
    populate(repos, extra=4)

    def crash(self: StateDB, conn: sqlite3.Connection, rel: str) -> None:
        raise Boom

    monkeypatch.setattr(StateDB, "_replay_shard", crash)
    with pytest.raises(Boom):
        opened(repos, db_path)
    monkeypatch.undo()
    assert db_path.exists()
    db = opened(repos, db_path)
    fresh = opened(repos, db_path.with_name("fresh.db"))
    assert db.dump_projection() == fresh.dump_projection()
    assert len(db.dump_projection()["documents"]) == 10


def test_a_failed_rebuild_keeps_the_previous_projection(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB], monkeypatch: pytest.MonkeyPatch
) -> None:
    populate(repos, extra=4)
    db = opened(repos, db_path)
    before = db.dump_projection()
    original = StateDB._replay_shard
    calls = []

    def crashing(self: StateDB, conn: sqlite3.Connection, rel: str) -> None:
        calls.append(rel)
        if len(calls) == 2:
            raise Boom
        original(self, conn, rel)

    monkeypatch.setattr(StateDB, "_replay_shard", crashing)
    with pytest.raises(Boom):
        db.rebuild()
    monkeypatch.undo()
    assert db.dump_projection() == before


# -- .tctignore ----------------------------------------------------------------------------------


def test_a_changed_tctignore_flips_the_flags_with_no_record_write(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    ignore_file = repos.layout.root / ".tctignore"
    db = opened(repos, db_path)
    clean = db.dump_projection()
    assert not any(row["ignored"] for row in clean["documents"])
    ignore_file.write_text("/reports/\n*.md\n", encoding="utf-8")
    report = db.catch_up()
    assert (report.shards_replayed, report.ignored_changed) == (0, 3)
    ignored = {row["path"] for row in rows_of(db, "documents") if row["ignored"]}
    assert ignored == {"reports/beta.docx", "reports/copy of beta.docx", "notes/delta.md"}
    after = db.dump_projection()
    db.rebuild()
    assert db.dump_projection() == after
    ignore_file.write_text("", encoding="utf-8")
    assert db.catch_up().ignored_changed == 3
    assert db.dump_projection() == clean


def test_the_ignore_rules_are_applied_to_documents_projected_by_a_replay(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    (repos.layout.root / ".tctignore").write_text("/secret/\n", encoding="utf-8")
    db = opened(repos, db_path)
    repos.docs.create("secret/plan.txt", content_id("plan"), scan=SCAN_2)
    repos.docs.create("open/plan.txt", content_id("open"), scan=SCAN_2)
    db.catch_up()
    flags = {row["path"]: row["ignored"] for row in rows_of(db, "documents")}
    assert flags == {"secret/plan.txt": 1, "open/plan.txt": 0}


def test_an_unreadable_tctignore_keeps_the_flags_and_does_not_stop_the_open(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    (repos.layout.root / ".tctignore").write_text("old/\n", encoding="utf-8")
    db = opened(repos, db_path)
    flagged = {row["path"] for row in rows_of(db, "documents") if row["ignored"]}
    assert flagged == {"old/epsilon.txt"}

    def broken() -> Any:
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    db.close()
    again = opened(repos, db_path, ignore=broken)
    assert {row["path"] for row in rows_of(again, "documents") if row["ignored"]} == flagged


# -- damaged and incompatible files --------------------------------------------------------------


def test_a_damaged_file_is_set_aside_with_its_bytes_and_a_new_one_is_built(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    first = opened(repos, db_path)
    expected = first.dump_projection()
    first.close()
    garbage = b"this is not a sqlite database " * 40
    junk_wal = b"stale write-ahead log " * 10
    db_path.write_bytes(garbage)
    Path(str(db_path) + "-wal").write_bytes(junk_wal)
    Path(str(db_path) + "-shm").write_bytes(b"\x00" * 64)
    db = opened(
        repos, db_path
    )  # (SQLite itself drops an unusable -wal when the failed open closes)
    stamp = repos.clock().strftime("%Y%m%dT%H%M%S%fZ")  # populate() moved the clock on
    aside = db_path.with_name(f"state.db.corrupt-{stamp}")
    assert aside.read_bytes() == garbage
    assert ":" not in aside.name
    assert db.dump_projection() == expected
    stale = Path(str(db_path) + "-wal")
    assert not stale.exists() or stale.read_bytes() != junk_wal
    assert db.query("PRAGMA user_version")[0][0] == SCHEMA_VERSION


def test_set_aside_moves_the_file_and_its_sidecars_together(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    for suffix, payload in (("", b"main"), ("-wal", b"wal"), ("-shm", b"shm")):
        Path(str(path) + suffix).write_bytes(payload)
    aside = db_module._set_aside(path, FakeClock())
    assert aside.name == "state.db.corrupt-20261205T090000000000Z"
    assert [p.name for p in tmp_path.iterdir() if "corrupt" not in p.name] == []
    for suffix, payload in (("", b"main"), ("-wal", b"wal"), ("-shm", b"shm")):
        assert Path(str(aside) + suffix).read_bytes() == payload
    assert not path.exists()


def test_a_second_damage_at_the_same_instant_does_not_overwrite_the_first(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    opened(repos, db_path).close()
    db_path.write_bytes(b"first damage" * 50)
    opened(repos, db_path).close()
    db_path.write_bytes(b"second damage" * 50)
    opened(repos, db_path).close()
    kept = sorted(db_path.parent.glob("state.db.corrupt-*"))
    assert [p.read_bytes()[:6] for p in kept] == [b"first ", b"second"]


def test_a_file_with_a_damaged_page_is_set_aside_and_rebuilt(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos, extra=30)
    first = opened(repos, db_path)
    expected = first.dump_projection()
    first.close()
    data = bytearray(db_path.read_bytes())
    assert len(data) > 8192
    for offset in range(4096 * 2, len(data), 97):  # break the data pages, keep page 1 readable
        data[offset] ^= 0xFF
    db_path.write_bytes(bytes(data))
    db = opened(repos, db_path)
    assert db.dump_projection() == expected
    assert list(db_path.parent.glob("state.db.corrupt-*"))


def test_a_newer_schema_refuses_the_open_and_leaves_the_file(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    opened(repos, db_path).close()
    with sqlite3.connect(db_path) as raw:
        raw.execute("PRAGMA user_version = 99")
    size = db_path.stat().st_size
    with pytest.raises(TctError) as caught:
        opened(repos, db_path)
    assert caught.value.code == ErrorCode.not_supported and caught.value.hint
    assert db_path.stat().st_size == size
    assert not list(db_path.parent.glob("state.db.corrupt-*"))
    with sqlite3.connect(db_path) as raw:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 99


def test_a_sqlite_without_fts5_refuses_the_open(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        db_module, "FTS5_PROBE", "CREATE VIRTUAL TABLE temp.tct_fts5_probe USING fts5_gone(x)"
    )
    with pytest.raises(TctError) as caught:
        opened(repos, db_path)
    assert caught.value.code == ErrorCode.not_supported and "FTS5" in caught.value.message
    assert not list(db_path.parent.glob("state.db.corrupt-*"))


def test_other_sqlite_problems_are_an_internal_error_not_a_raw_one(
    repos: Repos, tmp_path: Path, opened: Callable[..., StateDB]
) -> None:
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    (blocked / "state.db").mkdir()  # a folder where the database file should be
    with pytest.raises(TctError) as caught:
        opened(repos, blocked / "state.db")
    assert caught.value.code == ErrorCode.internal


# -- records the code does not expect ------------------------------------------------------------


def test_odd_records_are_projected_without_a_crash(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    bad_cid = content_id("odd")
    path = repos.layout.file_for_id("content", bad_cid)
    raw = (
        '{"v":1,"op":"upsert","kind":"content","id":"%s","at":"%s","by":"x","data":'
        '{"size":1e30,"fields":{"f":{"value":NaN,"confidence":NaN,"source":5,"basis":7}},'
        '"future_key":{"a":1},"markers":"not an object"}}' % (bad_cid, AT)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw + "\n", encoding="utf-8")
    doc_path = repos.layout.file_for_id("doc", "01JODD")
    surrogate = (
        '{"v":1,"op":"upsert","kind":"doc","id":"\\ud800x","at":"%s","by":"x","data":{}}' % AT
    )
    write_lines(
        doc_path,
        [
            line(
                "doc", "01JODD", AT, {"path": 12, "content_id": None, "missing": {}, "versions": 3}
            ),
            surrogate,
            line("content", "01JWRONGKIND", AT, {"size": 1}),  # a content record in a doc file
        ],
    )
    db = opened(repos, db_path)
    [doc] = rows_of(db, "documents")
    assert doc["doc_id"] == "01JODD" and doc["path"] == "" and doc["missing_since"] == ""
    [content] = rows_of(db, "contents")
    assert content["size"] == 0
    [odd_field] = rows_of(db, "fields")
    assert odd_field["confidence"] == 0.0 and odd_field["source"] == ""


def test_a_record_that_moves_between_files_is_not_kept_twice(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    doc_id = repos.docs.create("a.txt", content_id("a"), scan=SCAN_2)
    home_file = repos.layout.file_for_id("doc", doc_id)
    other = home_file.with_name("ff.jsonl" if home_file.name != "ff.jsonl" else "ee.jsonl")
    other.write_bytes(home_file.read_bytes())  # a hand-made copy of the line in another shard
    db = opened(repos, db_path)
    assert [row["doc_id"] for row in rows_of(db, "documents")] == [doc_id]


# -- the connection ------------------------------------------------------------------------------


def test_the_connection_serves_other_threads(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    expected = db.dump_projection()

    def work(number: int) -> Any:
        if number % 3 == 0:
            return db.query("SELECT COUNT(*) FROM documents")[0][0]
        if number % 3 == 1:
            return db.dump_projection() == expected
        return db.catch_up().shards_replayed

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(work, range(30)))
    assert results[0] == 6 and all(r is True for r in results[1::3])
    assert all(r == 0 for r in results[2::3])


def test_writes_from_many_threads_are_serialised(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    db = opened(repos, db_path)
    with db.transaction() as conn:
        conn.execute("INSERT INTO meta(key, value) VALUES('counter', '0')")

    def bump(_: int) -> None:
        with db.transaction() as conn:
            value = int(conn.execute("SELECT value FROM meta WHERE key = 'counter'").fetchone()[0])
            conn.execute("UPDATE meta SET value = ? WHERE key = 'counter'", (str(value + 1),))

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(bump, range(40)))
    assert db.query("SELECT value FROM meta WHERE key = 'counter'")[0][0] == "40"


def test_a_transaction_commits_rolls_back_and_nests(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    db = opened(repos, db_path)
    with db.transaction() as conn:
        conn.execute("INSERT INTO fp_untrusted(path) VALUES('kept')")
        with db.transaction() as inner:  # joins the outer transaction
            assert inner is conn
            inner.execute("INSERT INTO fp_untrusted(path) VALUES('inner')")
        assert len(db.query("SELECT * FROM fp_untrusted")) == 2  # query sees uncommitted writes
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO fp_untrusted(path) VALUES('lost')")
            raise RuntimeError("stop")
    assert sorted(r[0] for r in db.query("SELECT path FROM fp_untrusted")) == ["inner", "kept"]
    with pytest.raises(TctError) as caught:  # a raw sqlite error comes out as a TctError
        with db.transaction() as conn:
            conn.execute("INSERT INTO fp_untrusted(path) VALUES('kept')")  # duplicate key
    assert caught.value.code == ErrorCode.internal
    assert len(db.query("SELECT * FROM fp_untrusted")) == 2
    assert db.query("SELECT 1")  # the connection is usable and no transaction is left open


def test_query_takes_parameters_and_returns_named_rows(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    [row] = db.query("SELECT path, ignored FROM documents WHERE path = ?", ("notes/delta.md",))
    assert row["path"] == "notes/delta.md" and row["ignored"] == 0
    [named] = db.query("SELECT COUNT(*) AS n FROM documents WHERE path = :p", {"p": "nope"})
    assert named["n"] == 0


def test_a_closed_database_says_so_and_close_is_idempotent(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    db = opened(repos, db_path)
    db.close()
    db.close()
    for call in (
        lambda: db.query("SELECT 1"),
        db.dump_projection,
        db.catch_up,
        db.rebuild,
        lambda: db.documents_with_state(None),
    ):
        with pytest.raises(TctError) as caught:
            call()
        assert caught.value.code == ErrorCode.internal
    with pytest.raises(TctError):
        with db.transaction():
            pass
    assert db.path == db_path


def test_the_database_uses_wal_and_enforces_foreign_keys(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    db = opened(repos, db_path)
    assert db.query("PRAGMA journal_mode")[0][0] == "wal"
    assert db.query("PRAGMA foreign_keys")[0][0] == 1
    assert db.query("PRAGMA busy_timeout")[0][0] == 5000
    assert db.query("PRAGMA synchronous")[0][0] == 1  # NORMAL


def test_the_local_state_folder_is_created_when_missing(
    repos: Repos, tmp_path: Path, opened: Callable[..., StateDB]
) -> None:
    nested = tmp_path / "does" / "not" / "exist" / "state.db"
    opened(repos, nested)
    assert nested.is_file()


# -- a busy database -----------------------------------------------------------------------------


@pytest.fixture
def quick_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_module, "BUSY_TIMEOUT_MS", 50)


def test_a_database_locked_by_another_process_is_job_running_not_a_raw_error(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB], quick_busy: None
) -> None:
    populate(repos)
    db = opened(repos, db_path)
    other = sqlite3.connect(db_path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")  # another process holds the write lock

    def enter_transaction() -> None:
        with db.transaction():
            pass

    try:
        for call in (db.catch_up, db.rebuild, enter_transaction):
            with pytest.raises(TctError) as caught:
                call()
            assert caught.value.code == ErrorCode.job_running
            assert "another telcontar process" in caught.value.hint
        assert db.query("SELECT COUNT(*) FROM documents")[0][0] == 6  # reads still work in WAL
        assert db.dump_projection()["documents"]
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert db.catch_up().shards_replayed == 0  # and the database is usable again


def test_opening_while_another_process_writes_is_job_running_and_keeps_the_file(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB], quick_busy: None
) -> None:
    populate(repos)
    opened(repos, db_path).close()
    other = sqlite3.connect(db_path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        repos.docs.create(
            "new/one.txt", content_id("one"), scan=SCAN_2
        )  # a shard changed: needs a write
        with pytest.raises(TctError) as caught:
            opened(repos, db_path)
        assert caught.value.code == ErrorCode.job_running
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert not list(db_path.parent.glob("state.db.corrupt-*"))
    assert opened(repos, db_path).catch_up().shards_replayed == 0


def test_two_connections_to_one_base_agree(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    """Two processes (a read-only open beside the writer) share one ``state.db``."""
    populate(repos)
    first = opened(repos, db_path)
    second = opened(repos, db_path)
    assert first.dump_projection() == second.dump_projection()
    repos.docs.create("more/one.txt", content_id("more"), scan=SCAN_2)
    first.catch_up()
    assert second.catch_up().shards_replayed == 0  # the first connection already replayed it
    assert first.dump_projection() == second.dump_projection()


def test_the_clock_names_the_set_aside_file(
    repos: Repos, db_path: Path, opened: Callable[..., StateDB]
) -> None:
    clock = FakeClock()
    clock.advance(days=3, hours=4, minutes=5, seconds=6, milliseconds=7)
    db_path.parent.mkdir(parents=True)
    db_path.write_bytes(b"x" * 4096)
    opened(repos, db_path, clock=clock)
    assert (db_path.parent / "state.db.corrupt-20261208T130506007000Z").exists()


# -- wired into open_base ------------------------------------------------------------------------


@pytest.fixture
def home(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
def base(tmp_path: Path, home: TctHome) -> Path:
    root = tmp_path / "base"
    (root / "docs").mkdir(parents=True)
    write_lines(root / "docs" / "a.txt", ["hello"])
    init_base(home, root, clock=FakeClock(), new_id=counter_ids().new, version="2.0.0-test")
    return root


def open_kb(home: TctHome, base: Path, clock: FakeClock | None = None) -> KnowledgeBase:
    return open_base(
        home, base, clock=clock or FakeClock(), new_id=counter_ids().new, version="2.0.0-test"
    )


def write_documents(kb: KnowledgeBase, count: int = 4, *, first: int = 0) -> list[str]:
    """Records written through the open base, as a scan would write them (real, unique ids)."""
    docs = DocumentRepository(kb.records, clock=kb.clock)
    contents = ContentRepository(kb.records, clock=kb.clock)
    ids = []
    with kb.records.batch():
        for number in range(first, first + count):
            contents.ensure(content_id(f"w{number}"), size=number)
            ids.append(docs.create(f"docs/w{number}.txt", content_id(f"w{number}"), scan=SCAN_1))
    return ids


def test_open_base_creates_state_db_in_the_local_state_and_close_closes_it(
    home: TctHome, base: Path
) -> None:
    kb = open_kb(home, base)
    state_path = home.kb_dir(kb.kb_id) / "state.db"
    assert state_path.is_file() and kb.state.path == state_path
    assert kb.state.query("PRAGMA user_version")[0][0] == SCHEMA_VERSION
    kb.close()
    kb.close()
    with pytest.raises(TctError) as caught:
        kb.state.query("SELECT 1")
    assert caught.value.code == ErrorCode.internal
    assert not list(base.rglob("state.db*"))  # nothing of it in the shared folder
    assert not list((base / ".tct").rglob("*.db*"))


def test_a_second_open_sees_the_same_projection(home: TctHome, base: Path) -> None:
    kb = open_kb(home, base)
    ids = write_documents(kb)
    assert kb.state.catch_up().shards_replayed >= 2
    first = kb.state.dump_projection()
    kb.close()
    again = open_kb(home, base)
    try:
        assert again.state.dump_projection() == first
        assert {row["doc_id"] for row in first["documents"]} == set(ids)
        assert again.state.catch_up().shards_replayed == 0
    finally:
        again.close()


def test_records_written_while_the_base_was_closed_are_caught_up_at_the_next_open(
    home: TctHome, base: Path
) -> None:
    kb = open_kb(home, base)
    write_documents(kb, 3)
    kb.close()
    remove_db_files(home.kb_dir(kb.kb_id) / "state.db")  # the index is gone, the records are not
    again = open_kb(home, base)
    try:
        assert len(again.state.dump_projection()["documents"]) == 3
        extra = write_documents(again, 5, first=3)
        assert len(extra) == 5
    finally:
        again.close()
    third = open_kb(home, base)
    try:
        assert len(third.state.dump_projection()["documents"]) == 3 + 5
    finally:
        third.close()


def test_a_read_only_open_still_catches_up_the_local_index(home: TctHome, base: Path) -> None:
    holder = open_kb(home, base)
    write_documents(holder, 3)
    reader = open_kb(home, base)  # the writer lock is held: read-only
    try:
        assert reader.read_only
        assert len(reader.state.dump_projection()["documents"]) == 3
        holder.state.catch_up()
        assert reader.state.dump_projection() == holder.state.dump_projection()
    finally:
        reader.close()
        holder.close()


def test_a_read_only_open_over_a_missing_index_builds_it(home: TctHome, base: Path) -> None:
    kb = open_kb(home, base)
    write_documents(kb, 2)
    kb.close()
    remove_db_files(home.kb_dir(kb.kb_id) / "state.db")
    update_kb_toml(base / ".tct" / "kb.toml", {"schema": 2})  # a newer schema: read-only
    reader = open_kb(home, base)
    try:
        assert reader.read_only and len(reader.state.dump_projection()["documents"]) == 2
    finally:
        reader.close()


def test_tctignore_is_read_from_the_base_root_at_open(home: TctHome, base: Path) -> None:
    kb = open_kb(home, base)
    write_documents(kb, 2)
    kb.close()
    write_lines(base / ".tctignore", ["docs/w0.txt"])
    again = open_kb(home, base)
    try:
        flags = {row["path"]: row["ignored"] for row in again.state.dump_projection()["documents"]}
        assert flags == {"docs/w0.txt": 1, "docs/w1.txt": 0}
    finally:
        again.close()


def test_a_newer_state_db_refuses_the_whole_open_and_releases_the_lock(
    home: TctHome, base: Path
) -> None:
    kb = open_kb(home, base)
    kb_id = kb.kb_id
    kb.close()
    state_path = home.kb_dir(kb_id) / "state.db"
    with sqlite3.connect(state_path) as raw:
        raw.execute("PRAGMA user_version = 99")
    with pytest.raises(TctError) as caught:
        open_kb(home, base)
    assert caught.value.code == ErrorCode.not_supported
    assert lock_is_free(home.kb_dir(kb_id) / "writer.lock")  # the failed open let go of it
    with sqlite3.connect(state_path) as raw:
        raw.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    reopened = open_kb(home, base)  # the file was left alone: moving it back makes the open work
    reopened.close()


def test_a_damaged_state_db_is_set_aside_when_the_base_opens(home: TctHome, base: Path) -> None:
    kb = open_kb(home, base)
    write_documents(kb, 2)
    kb.state.catch_up()
    before = kb.state.dump_projection()
    assert len(before["documents"]) == 2
    kb.close()
    state_path = home.kb_dir(kb.kb_id) / "state.db"
    state_path.write_bytes(b"not a database" * 100)
    again = open_kb(home, base)
    try:
        assert again.state.dump_projection() == before
        assert list(state_path.parent.glob("state.db.corrupt-*"))
    finally:
        again.close()


def test_a_failure_while_opening_the_index_closes_the_records_and_frees_the_lock(
    home: TctHome, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> StateDB:
        raise TctError(ErrorCode.not_supported, "no index today")

    monkeypatch.setattr(StateDB, "open", refuse)
    with pytest.raises(TctError):
        open_kb(home, base)
    monkeypatch.undo()
    kb = open_kb(home, base)  # the writer lock was released: this open is not read-only
    try:
        assert not kb.read_only
    finally:
        kb.close()
