"""``open_base``: finding a base, read-only reasons, repair at open, local state, close."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.ids import new_ulid
from telcontar.core.repository.base import (
    KnowledgeBase,
    find_base_root,
    init_base,
    open_base,
    resolve_base,
)
from telcontar.core.repository.kbtoml import update_kb_toml
from tests.support.clock import FakeClock
from tests.support.repository import counter_ids, line, lock_is_free, tree_snapshot, write_lines

AT = "2026-12-05T09:00:00.000Z"


@pytest.fixture
def home(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def base(tmp_path: Path, home: TctHome, clock: FakeClock) -> Path:
    root = tmp_path / "base"
    (root / "docs").mkdir(parents=True)
    write_lines(root / "docs" / "a.txt", ["hello"])
    init_base(home, root, clock=clock, new_id=counter_ids().new, version="2.0.0-test")
    return root


def _open(home: TctHome, ref: str | Path, clock: FakeClock) -> KnowledgeBase:
    return open_base(home, ref, clock=clock, new_id=counter_ids().new, version="2.0.0-test")


def test_a_base_is_found_from_its_root_a_subfolder_or_a_file_inside(base: Path) -> None:
    assert find_base_root(base) == base
    assert find_base_root(base / "docs") == base
    assert find_base_root(base / "docs" / "a.txt") == base
    assert find_base_root(base.parent) is None


def test_open_by_path_gives_a_writable_handle(home: TctHome, base: Path, clock: FakeClock) -> None:
    kb = _open(home, base / "docs", clock)
    try:
        assert kb.root == base and not kb.read_only and kb.read_only_reason is None
        assert kb.settings.name == "base" and kb.kb_id == kb.settings.kb_id
        assert kb.repair_report.is_empty()
    finally:
        kb.close()


def test_open_by_id_after_the_base_was_opened_once(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    first = _open(home, base, clock)
    kb_id = first.kb_id
    first.close()
    again = _open(home, kb_id.lower(), clock)
    try:
        assert again.root == base
    finally:
        again.close()


def test_open_errors(home: TctHome, tmp_path: Path, base: Path, clock: FakeClock) -> None:
    for ref in (str(tmp_path / "nowhere"), str(tmp_path), new_ulid()):
        with pytest.raises(TctError) as caught:
            _open(home, ref, clock)
        assert caught.value.code == ErrorCode.kb_not_found
    with pytest.raises(TctError):
        resolve_base(home, new_ulid())


def test_a_base_whose_folder_moved_is_not_found_by_id(
    home: TctHome, base: Path, clock: FakeClock, tmp_path: Path
) -> None:
    kb = _open(home, base, clock)
    kb_id = kb.kb_id
    kb.close()
    base.rename(tmp_path / "moved")
    with pytest.raises(TctError) as caught:
        _open(home, kb_id, clock)
    assert caught.value.code == ErrorCode.kb_not_found
    assert _open(home, tmp_path / "moved", clock).root == tmp_path / "moved"


def test_a_second_open_while_the_first_holds_the_writer_lock_is_read_only(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    first = _open(home, base, clock)
    second = _open(home, base, clock)
    try:
        assert not first.read_only and second.read_only
        assert "another telcontar process" in (second.read_only_reason or "")
    finally:
        second.close()
        first.close()
    third = _open(home, base, clock)  # the lock was released by close
    try:
        assert not third.read_only
    finally:
        third.close()


def test_the_writer_lock_lives_in_the_local_state_not_in_the_shared_folder(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    kb = _open(home, base, clock)
    try:
        lock_path = home.kb_dir(kb.kb_id) / "writer.lock"
        assert lock_path.is_file() and kb.local_dir == home.kb_dir(kb.kb_id)
        assert not lock_is_free(lock_path)
    finally:
        kb.close()
    assert not list((base / ".tct").rglob("*.lock"))


def test_a_newer_schema_opens_read_only_with_a_reason_and_no_lock(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    update_kb_toml(base / ".tct" / "kb.toml", {"schema": 2})
    kb = _open(home, base, clock)
    try:
        assert kb.read_only and "schema 2" in (kb.read_only_reason or "")
        assert lock_is_free(home.kb_dir(kb.kb_id) / "writer.lock")  # not held by us
        with pytest.raises(TctError) as caught:
            kb.records.upsert("doc", "01JD", {})
        assert caught.value.code == ErrorCode.kb_read_only
    finally:
        kb.close()


def test_record_files_of_a_newer_format_open_read_only_and_stay_untouched(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    probe = _open(home, base, clock)
    path = probe.layout.file_for_id("doc", "01JD")
    probe.close()
    write_lines(path, [line("doc", "01JD", AT, {"a": 1}), '{"v":2,"future":true}'])
    before = tree_snapshot(base)
    kb = _open(home, base, clock)
    try:
        assert kb.read_only and "newer format" in (kb.read_only_reason or "")
        assert kb.repair_report.newer == (f"docs/{path.name}",)
        assert kb.records.get("doc", "01JD") == {"a": 1}
    finally:
        kb.close()
    assert tree_snapshot(base) == before


def test_a_writable_open_repairs_a_torn_file_and_keeps_the_original_in_the_bin(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    probe = _open(home, base, clock)
    path = probe.layout.file_for_id("doc", "01JD")
    probe.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        (line("doc", "01JD", AT, {"a": 1}) + "\n" + line("doc", "01JD", AT, {"a": 2})[:20]).encode()
    )
    kb = _open(home, base, clock)
    try:
        assert kb.repair_report.truncated == (f"docs/{path.name}",)
        assert kb.records.get("doc", "01JD") == {"a": 1}
        assert any(p.name == path.name for p in (base / ".tct" / "bin").rglob("*.jsonl"))
    finally:
        kb.close()


def test_a_read_only_open_does_not_repair(home: TctHome, base: Path, clock: FakeClock) -> None:
    holder = _open(home, base, clock)
    path = holder.layout.file_for_id("doc", "01JD")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(line("doc", "01JD", AT, {"a": 1}).encode() + b"\n{torn")
    before = tree_snapshot(base)
    reader = _open(home, base, clock)
    try:
        assert reader.read_only and reader.repair_report.truncated == (f"docs/{path.name}",)
    finally:
        reader.close()
        holder.close()
    assert tree_snapshot(base) == before


def test_kb_json_remembers_roots_and_the_last_open_time(
    home: TctHome, base: Path, clock: FakeClock, tmp_path: Path
) -> None:
    kb = _open(home, base, clock)
    info = home.kb_dir(kb.kb_id) / "kb.json"
    first = json.loads(info.read_text(encoding="utf-8"))
    assert first == {
        "kb_id": kb.kb_id,
        "roots": [str(base)],
        "last_open": "2026-12-05T09:00:00.000Z",
    }
    kb.close()
    clock.advance(hours=1)
    _open(home, base, clock).close()
    again = json.loads(info.read_text(encoding="utf-8"))
    assert again["roots"] == [str(base)] and again["last_open"] == "2026-12-05T10:00:00.000Z"
    # a copy of the folder elsewhere is another root of the same base id
    copy = tmp_path / "copy"
    (copy / ".tct").mkdir(parents=True)
    (copy / ".tct" / "kb.toml").write_bytes((base / ".tct" / "kb.toml").read_bytes())
    _open(home, copy, clock).close()
    both = json.loads(info.read_text(encoding="utf-8"))["roots"]
    assert both == [str(copy), str(base)]


def test_opening_leaves_the_shared_folder_untouched(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    before = tree_snapshot(base)
    _open(home, base, clock).close()
    assert tree_snapshot(base) == before


def test_close_flushes_releases_the_lock_and_is_idempotent(
    home: TctHome, base: Path, clock: FakeClock
) -> None:
    kb = _open(home, base, clock)
    with kb.records.batch():
        kb.records.upsert("doc", "01JD", {"a": 1})
    kb.close()
    kb.close()
    assert lock_is_free(home.kb_dir(kb.kb_id) / "writer.lock")
    reopened = _open(home, base, clock)
    try:
        assert reopened.records.get("doc", "01JD") == {"a": 1}
    finally:
        reopened.close()


def test_source_and_ignore_serve_the_scanner(home: TctHome, base: Path, clock: FakeClock) -> None:
    write_lines(base / ".tctignore", ["/docs/"])
    kb = _open(home, base, clock)
    try:
        report = kb.source().walk(kb.ignore().is_ignored)
        assert [i.rel for i in report.items] == []  # a.txt is under docs/, which is ignored
        assert kb.ignore().is_ignored(".tct/kb.toml") and kb.ignore().is_ignored(".tctignore")
    finally:
        kb.close()


def test_the_data_folder_inside_the_base_is_ignored(tmp_path: Path, clock: FakeClock) -> None:
    root = tmp_path / "base"
    root.mkdir()
    inner_home = TctHome(root / "tct-state")
    init_base(inner_home, root, clock=clock, new_id=counter_ids().new, version="t")
    kb = open_base(inner_home, root, clock=clock, new_id=counter_ids().new, version="t")
    try:
        assert kb.ignore().is_ignored("tct-state/kbs/x/state.db")
        assert [i.rel for i in kb.source().walk(kb.ignore().is_ignored).items] == []
    finally:
        kb.close()
