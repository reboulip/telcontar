"""Phase 29 acceptance (ROADMAP AD9, ``specs/document-state.md`` acceptance 1-3), in one place.

Each journey copies a synthetic corpus, creates a base, scans it with the PRODUCT scan handler
(its L1 pre-qualification hook included), applies a seeded mutation set, scans again and compares
every path with the states ``benchmarks/corpusgen/mutate.py`` says it must get. Then it checks that
an unchanged rescan does nothing, that the local index can be thrown away and rebuilt, and that no
user directory outside ``TCT_HOME`` was touched.

The journeys run in the default suite on the S corpora. The M corpus is the same journey behind the
``slow`` mark (``pytest -m slow -k phase29``).
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import shutil
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from benchmarks.corpusgen import mutate
from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.client import InProcessClient
from telcontar.core.home import TctHome
from telcontar.core.state.scan import RACY_NS
from telcontar.core.state.status import PREQUAL_PRODUCER
from tests.support.corpora import copy_corpus
from tests.support.repository import tree_snapshot
from tests.support.scan import (
    base_of,
    build_tree,
    by_path,
    listing,
    open_client,
    scan_ids,
    scan_result,
    start,
)

if TYPE_CHECKING:
    from tests.journeys.conftest import UserEnvironment

Items = list[dict[str, Any]]

CASES = [
    pytest.param("sirh", "S", "default", id="sirh-S-default"),
    pytest.param("household", "S", "default", id="household-S-default"),
    pytest.param("labo", "S", "default", id="labo-S-default"),
    pytest.param("sirh", "S", "relocations", id="sirh-S-relocations"),
    pytest.param("sirh", "S", "contents", id="sirh-S-contents"),
    pytest.param("sirh", "M", "default", id="sirh-M-default", marks=pytest.mark.slow),
]
UNCHANGED_LIKE = {"new", "moved", "modified"}  # states that read "unchanged" at the next scan


@pytest.fixture
async def client(tct_home: Path, no_platformdirs: list[str]) -> AsyncIterator[InProcessClient]:
    """An engine over ``TCT_HOME``. The ``platformdirs`` trap is set first, so building the engine
    is covered too."""
    async with open_client(tct_home) as instance:
        yield instance


# -- the tree and the oracle ----------------------------------------------------------------------


def _sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _walk_files(base: Path) -> list[Path]:
    """The files the scanner looks at: everything but ``.tct/`` and the root ``.tctignore`` (which
    is read, not scanned)."""
    found = []
    for folder, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d != ".tct"]
        for name in files:
            path = Path(folder) / name
            if path.name == mutate.IGNORE_FILE and path.parent == base:
                continue
            found.append(path)
    return sorted(found)


def _make_nothing_racy(base: Path, serial: Iterator[int]) -> list[str]:
    """Make sure every file is older than the racy window, or an unchanged rescan would rightly
    hash it again (the scanner never trusts a file whose mtime is within 2 s of now, or later).

    The generated corpora are not always old enough: their ``fs_mtime`` can run past the end of the
    corpus period, so a few files of the M corpus are dated in the future (December 2026 at the
    time of writing). Such a file gets an mtime of one day ago, minus a unique number of seconds so
    that no two files, and no two versions of a path, share a stamp (a stamp shared with an older
    version of the same size would hide a modification from the fingerprint cache). Only the
    copy under ``tmp_path`` is touched. Return the paths that were aged."""
    now = time.time_ns()
    aged = []
    for path in _walk_files(base):
        if now - path.stat().st_mtime_ns > 2 * RACY_NS:
            continue
        stamp = now - 86_400 * 1_000_000_000 - next(serial) * 1_000_000_000
        os.utime(path, ns=(stamp, stamp))
        aged.append(path.relative_to(base).as_posix())
    young = [
        (path.relative_to(base).as_posix(), now - path.stat().st_mtime_ns)
        for path in _walk_files(base)
        if now - path.stat().st_mtime_ns <= 2 * RACY_NS
    ]
    assert young == [], f"files still younger than the racy window: {young[:5]}"
    return aged


def _clutter_never_shares_bytes(truth: dict[str, Any], base: Path) -> set[str]:
    """The clutter paths. Clutter files are tracked like any other file, but the oracle ignores
    them: that is only right while they share their bytes with nothing."""
    documents = {d["content_id"] for d in truth["documents"]}
    clutter = {c["path"]: _sha(base / c["path"]) for c in truth["clutter"]}
    assert not documents & set(clutter.values()), "a clutter file duplicates a document"
    assert len(set(clutter.values())) == len(clutter), "two clutter files duplicate each other"
    return set(clutter)


def _assert_the_oracle_hides_no_document(
    expected: dict[str, Any], truth: dict[str, Any], clutter: set[str]
) -> dict[str, dict[str, Any]]:
    """``not_asserted`` may hold ``.tctignore`` and clutter only: no document hides in it. Return
    the expected states by path, which must cover every document of the corpus."""
    hidden = set(expected["not_asserted"])
    assert hidden <= clutter | {mutate.IGNORE_FILE}, hidden - clutter - {mutate.IGNORE_FILE}
    states = {entry["path"]: entry for entry in expected["states"]}
    assert len(states) == len(expected["states"])  # no path twice
    assert not hidden & set(states), "a document path is in not_asserted"
    operations = expected["operations"]
    sources = {op["path"] for op in operations if op["op"] in ("move", "rename")}
    targets = {op["to"] for op in operations if op["op"] in ("move", "rename", "copy")}
    targets |= {op["path"] for op in operations if op["op"] == "add"}
    # every document of the corpus is there once (at its new path if it moved), plus the copies
    # and the added files: the oracle leaves no document out
    assert set(states) == ({d["path"] for d in truth["documents"]} - sources) | targets
    return states


def _compare_with_the_oracle(
    items: Items, states: dict[str, dict[str, Any]], clutter: set[str]
) -> int:
    """Compare every document with the oracle, no path skipped. Return how many were compared."""
    listed = by_path(items)
    assert len(listed) == len(items)  # no path twice
    assert set(listed) == set(states) | clutter  # nothing lost, nothing invented
    wrong = []
    for path, entry in states.items():
        item = listed[path]
        found = {
            "state": item["state"],
            "from": item["from"],
            "content_id": item["content_id"],
            "duplicate": item["duplicate"],
        }
        wanted = {
            "state": entry["state"],
            "from": entry.get("from") if entry["state"] == "moved" else None,
            "content_id": entry["content_id"],
            "duplicate": entry["duplicate"],
        }
        if found != wanted:
            wrong.append((path, found, wanted))
    assert wrong == [], f"{len(wrong)} of {len(states)} documents differ: {wrong[:3]}"
    for path in clutter:
        assert listed[path]["state"] in ("unchanged", "ignored"), path
        assert listed[path]["duplicate"] is False, path
        assert listed[path]["from"] is None, path
    return len(states)


def _assert_counts_are_the_listing(result: dict[str, Any], items: Items) -> None:
    counts = result["counts"]
    for state in ("new", "modified", "moved", "missing", "ignored", "unchanged"):
        assert counts[state] == sum(1 for item in items if item["state"] == state), state
    assert counts["duplicate"] == sum(1 for item in items if item["duplicate"])
    assert sum(
        counts[s] for s in ("new", "modified", "moved", "missing", "ignored", "unchanged")
    ) == len(items)


def _hashed(expected: dict[str, Any]) -> int:
    """Files the second scan must hash: only those at a path it had never seen with these bytes."""
    done = Counter(op["op"] for op in expected["operations"])
    return sum(done[kind] for kind in ("move", "rename", "modify", "copy", "add"))


# -- record files and the journal -------------------------------------------------------------------


def _record_lines(base: Path) -> int:
    root = base / ".tct" / "records"
    return sum(
        len([line for line in path.read_bytes().split(b"\n") if line])
        for path in sorted(root.rglob("*"))
        if path.is_file()
    )


def _journal_lines(base: Path) -> dict[str, list[bytes]]:
    folder = base / ".tct" / "journal"
    return {
        path.name: [line for line in path.read_bytes().split(b"\n") if line]
        for path in sorted(folder.glob("*"))
        if path.is_file()
    }


def _assert_one_new_scan_event(
    before: dict[str, list[bytes]], after: dict[str, list[bytes]]
) -> None:
    """The history only grew, by exactly one line, and that line is a ``scan`` event."""
    added: list[bytes] = []
    for name, lines in after.items():
        old = before.get(name, [])
        assert lines[: len(old)] == old, f"{name} was rewritten"
        added += lines[len(old) :]
    assert set(before) <= set(after)
    assert len(added) == 1, f"{len(added)} history lines were added"
    assert json.loads(added[0])["kind"] == "scan"


async def _quiet_rescan(
    client: InProcessClient, kb: str, base: Path, before: Items, *, label: str
) -> tuple[dict[str, Any], Items]:
    """Rescan a tree that did not change. It must read nothing, write no record line, add exactly
    one ``scan`` event, and leave every document as it was (the changes of the previous scan
    now read ``unchanged``). Return the result and the new listing."""
    records_before = tree_snapshot(base / ".tct" / "records")
    lines_before = _record_lines(base)
    everything_else = {
        rel: state
        for rel, state in tree_snapshot(base / ".tct").items()
        if not rel.startswith(("records/", "journal/"))
    }
    journal_before = _journal_lines(base)
    scans_before = scan_ids(base_of(client, kb))
    result = await scan_result(client, kb, prequalify=True)
    where = f"{label}: {result}"
    assert result["hashed_files"] == 0 and result["hashed_bytes"] == 0, where
    assert result["embedded_reads"] == 0 and result["prequalified"] == 0, where
    assert result["errors"] == [] and result["cloud_downloaded"] == 0, where
    assert (
        result["counts"]["new"] == result["counts"]["modified"] == result["counts"]["moved"] == 0
    ), where
    assert _record_lines(base) == lines_before, f"{label}: the rescan wrote record lines"
    assert tree_snapshot(base / ".tct" / "records") == records_before, f"{label}: records changed"
    assert {
        rel: state
        for rel, state in tree_snapshot(base / ".tct").items()
        if not rel.startswith(("records/", "journal/"))
    } == everything_else, f"{label}: .tct changed outside records and journal"
    _assert_one_new_scan_event(journal_before, _journal_lines(base))
    scans_after = scan_ids(base_of(client, kb))
    assert scans_after == [*scans_before, result["scan_id"]]
    after = await listing(client, kb)
    folded = [
        {
            **item,
            "state": "unchanged" if item["state"] in UNCHANGED_LIKE else item["state"],
            "from": None,
        }
        for item in before
    ]
    assert after == folded, f"{label}: a document changed on an unchanged rescan"
    _assert_counts_are_the_listing(result, after)
    return result, after


# -- the local index ------------------------------------------------------------------------------


async def _set_the_index_aside_and_rebuild(
    client: InProcessClient, kb: str, base: Path, before: Items
) -> None:
    """Close the base, move ``state.db`` (with its ``-wal`` / ``-shm``) out of the way, open the
    base again (the index catches up from the records), then ``kb.rebuild``: the projection and the
    listing must be what they were each time. ``hashed_files`` is not compared: the fingerprints
    go with the file, one full rehash is the accepted cost."""
    handle = base_of(client, kb)
    projection = handle.state.dump_projection()
    assert projection["documents"] and projection["contents"] and projection["fields"]
    local = handle.local_dir
    assert (local / "state.db").is_file()
    await client.close_kb(kb)
    for suffix in ("", "-wal", "-shm"):
        source = local / f"state.db{suffix}"
        if source.exists():
            shutil.move(source, local / f"aside.db{suffix}")
    assert not (local / "state.db").exists()
    await client.open_kb(base)
    reopened = base_of(client, kb)
    assert reopened.state.dump_projection() == projection, "catch-up from the records differs"
    assert await listing(client, kb) == before
    rebuilt = await client.call("kb.rebuild", {"kb": kb})
    assert rebuilt["documents"] == len(projection["documents"])
    assert rebuilt["contents"] == len(projection["contents"])
    assert reopened.state.dump_projection() == projection, "kb.rebuild differs"
    assert await listing(client, kb) == before
    # a scan after the loss classifies every file as before and writes no record line
    records = tree_snapshot(base / ".tct" / "records")
    again = await scan_result(client, kb, prequalify=True)
    assert again["errors"] == []
    assert again["counts"]["new"] == again["counts"]["modified"] == again["counts"]["moved"] == 0
    assert tree_snapshot(base / ".tct" / "records") == records
    assert await listing(client, kb) == before


# -- levels ---------------------------------------------------------------------------------------


async def _assert_every_document_is_l1(client: InProcessClient, kb: str, items: Items) -> None:
    """The product scan stamps every document, and its content, that was live at the scan; a
    document that later went missing or ignored keeps its stamp. So after these journeys no
    document is ``L0``, and the ``level`` filter splits the listing accordingly."""
    levels = Counter(item["level"] for item in items)
    assert levels == Counter({"L1": len(items)}), levels
    assert await listing(client, kb, level="L1") == items
    assert await listing(client, kb, level="L0") == []
    handle = base_of(client, kb)
    stamped = handle.state.query(
        "SELECT COUNT(*) AS n FROM documents WHERE prequal_producer = ?", (PREQUAL_PRODUCER,)
    )
    assert stamped[0]["n"] == len(items)


# -- the journey ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "size", "mutation_set"), CASES)
async def test_phase29_journey(
    client: InProcessClient,
    tmp_path: Path,
    user_environment: UserEnvironment,
    no_platformdirs: list[str],
    name: str,
    size: str,
    mutation_set: str,
) -> None:
    source = ensure_corpus(name, size)
    base = tmp_path / "base"
    truth = copy_corpus(source, base)
    clutter = _clutter_never_shares_bytes(truth, base)
    serial = itertools.count(1)
    _make_nothing_racy(base, serial)
    documents = len(truth["documents"])
    tracked = documents + len(truth["clutter"])
    contents = len({d["content_id"] for d in truth["documents"]}) + len(clutter)

    kb = await start(client, base)

    # 1. first scan: everything is new, pre-qualified and L1
    first = await scan_result(client, kb, prequalify=True)
    assert first["errors"] == [] and first["counts"]["new"] == tracked, first
    assert first["hashed_files"] == tracked
    assert first["prequalified"] == tracked  # every document got its stamp
    assert first["embedded_reads"] == contents  # one read per distinct content
    first_items = await listing(client, kb)
    assert len(first_items) == tracked
    assert {item["state"] for item in first_items} == {"new"}
    _assert_counts_are_the_listing(first, first_items)
    await _assert_every_document_is_l1(client, kb, first_items)

    # 2. unchanged rescan right after the first scan
    await _quiet_rescan(client, kb, base, first_items, label="after scan 1")

    # 3. mutate, rescan, compare every path with the oracle
    expected = mutate.apply_mutations(base, source, 1, mutation_set)
    _make_nothing_racy(base, serial)  # the mutated files carry the corpus's own late dates
    states = _assert_the_oracle_hides_no_document(expected, truth, clutter)
    second = await scan_result(client, kb, prequalify=True)
    second_items = await listing(client, kb)
    compared = _compare_with_the_oracle(second_items, states, clutter)
    assert compared == len(states)
    _assert_counts_are_the_listing(second, second_items)
    done = Counter(op["op"] for op in expected["operations"])
    assert done == Counter({op: n for op, n in mutate.SETS[mutation_set].items() if n})
    assert second["counts"]["moved"] == done["move"] + done["rename"]
    assert second["counts"]["modified"] == done["modify"]
    assert second["counts"]["missing"] == done["delete"]
    assert second["counts"]["new"] == done["copy"] + done["add"]
    hidden_by_the_oracle = sum(1 for entry in states.values() if entry["state"] == "ignored")
    clutter_ignored = sum(
        1 for path in clutter if by_path(second_items)[path]["state"] == "ignored"
    )
    assert second["counts"]["ignored"] == hidden_by_the_oracle + clutter_ignored
    assert (second["counts"]["ignored"] > 0) == bool(done["ignore"] or clutter_ignored)
    assert second["hashed_files"] == _hashed(expected)  # nothing else was read
    assert second["embedded_reads"] == done["modify"] + done["add"]  # one read per new content
    assert second["prequalified"] >= done["copy"] + done["add"]  # every new document was stamped
    assert second["errors"] == []
    await _assert_every_document_is_l1(client, kb, second_items)

    # 4. unchanged rescan after the mutated tree was scanned once
    _result, quiet_items = await _quiet_rescan(client, kb, base, second_items, label="after scan 2")

    # 5. the index is thrown away and comes back identical, from the records
    await _set_the_index_aside_and_rebuild(client, kb, base, quiet_items)

    # 6. nothing leaked: TCT_HOME held everything, platformdirs was never asked, no real dir changed
    assert no_platformdirs == []
    assert user_environment.telcontar_entries() == []
    assert user_environment.real_changes() == {}


# -- levels on a base that was never pre-qualified ---------------------------------------------------


async def test_phase29_the_level_filter_splits_l0_from_l1(
    client: InProcessClient, tmp_path: Path
) -> None:
    """A scan without the pre-qualification leaves every document at L0. The product scan that
    follows stamps them all (the unchanged documents too: they were never stamped) and they read
    L1; the ``level`` filter and the ``prequalified`` count agree."""
    base = tmp_path / "base"
    build_tree(base, 8)
    kb = await start(client, base)
    plain = await scan_result(client, kb)  # the helper's default: no L1 hook
    assert plain["prequalified"] == 0 and plain["embedded_reads"] == 0
    cold = await listing(client, kb)
    assert {item["level"] for item in cold} == {"L0"}
    assert await listing(client, kb, level="L0") == cold
    assert await listing(client, kb, level="L1") == []
    warm = await scan_result(client, kb, prequalify=True)
    assert warm["counts"]["new"] == 0 and warm["hashed_files"] == 0
    assert warm["prequalified"] == 8 and warm["embedded_reads"] == 8
    stamped = await listing(client, kb)
    assert {item["level"] for item in stamped} == {"L1"}
    assert await listing(client, kb, level="L1") == stamped
    assert await listing(client, kb, level="L0") == []
    again = await scan_result(client, kb, prequalify=True)  # nothing left to stamp
    assert again["prequalified"] == 0 and again["embedded_reads"] == 0


# -- isolation ----------------------------------------------------------------------------------------


def test_phase29_tct_home_wins_over_platformdirs(
    tct_home: Path, user_environment: UserEnvironment, no_platformdirs: list[str]
) -> None:
    """With ``TCT_HOME`` set, ``TctHome.from_env`` never asks ``platformdirs``; without it, it
    does (so the trap works), and it then lands in the fake home, not in the real one."""
    home = TctHome.from_env()
    assert home.root == tct_home.resolve()
    assert home.kbs_dir == tct_home.resolve() / "kbs"
    assert no_platformdirs == []
    with pytest.raises(AssertionError, match="platformdirs"):
        TctHome.from_env({})
    with pytest.raises(AssertionError, match="platformdirs"):
        TctHome.from_env({"TCT_HOME": "  "})  # empty counts as unset
    assert no_platformdirs  # the trap was reached by the two calls above, and by them only


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="XDG rules are Linux's")
def test_phase29_without_tct_home_the_data_dir_is_in_the_fake_home(
    monkeypatch: pytest.MonkeyPatch, user_environment: UserEnvironment
) -> None:
    """Proof that the journeys' redirect works: if ``TCT_HOME`` were forgotten, state would go to
    the fake home (and the check after the journey would see it), never to the real one."""
    monkeypatch.delenv("TCT_HOME")
    root = TctHome.from_env().root
    assert root.is_relative_to(user_environment.home)
    assert not any(root.is_relative_to(real) for real in user_environment.real_paths)
    assert Path(os.path.expanduser("~")) == user_environment.home
    assert Path.home() == user_environment.home
