"""The oracle half of the acceptance journeys: a tree, the states the mutation set must give, and
the comparison with what ``doc.list`` returns. Shared by the Phase 29 and Phase 30 journeys."""

from __future__ import annotations

import hashlib
import os
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from benchmarks.corpusgen import mutate
from telcontar.core.state.scan import RACY_NS
from tests.support.scan import by_path

Items = list[dict[str, Any]]


def sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def walk_files(base: Path) -> list[Path]:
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


def make_nothing_racy(base: Path, serial: Iterator[int]) -> list[str]:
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
    for path in walk_files(base):
        if now - path.stat().st_mtime_ns > 2 * RACY_NS:
            continue
        stamp = now - 86_400 * 1_000_000_000 - next(serial) * 1_000_000_000
        os.utime(path, ns=(stamp, stamp))
        aged.append(path.relative_to(base).as_posix())
    young = [
        (path.relative_to(base).as_posix(), now - path.stat().st_mtime_ns)
        for path in walk_files(base)
        if now - path.stat().st_mtime_ns <= 2 * RACY_NS
    ]
    assert young == [], f"files still younger than the racy window: {young[:5]}"
    return aged


def clutter_never_shares_bytes(truth: dict[str, Any], base: Path) -> set[str]:
    """The clutter paths. Clutter files are tracked like any other file, but the oracle ignores
    them: that is only right while they share their bytes with nothing."""
    documents = {d["content_id"] for d in truth["documents"]}
    clutter = {c["path"]: sha(base / c["path"]) for c in truth["clutter"]}
    assert not documents & set(clutter.values()), "a clutter file duplicates a document"
    assert len(set(clutter.values())) == len(clutter), "two clutter files duplicate each other"
    return set(clutter)


def assert_the_oracle_hides_no_document(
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


def compare_with_the_oracle(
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


def assert_counts_are_the_listing(result: dict[str, Any], items: Items) -> None:
    counts = result["counts"]
    for state in ("new", "modified", "moved", "missing", "ignored", "unchanged"):
        assert counts[state] == sum(1 for item in items if item["state"] == state), state
    assert counts["duplicate"] == sum(1 for item in items if item["duplicate"])
    assert sum(
        counts[s] for s in ("new", "modified", "moved", "missing", "ignored", "unchanged")
    ) == len(items)


def hashed(expected: dict[str, Any]) -> int:
    """Files the second scan must hash: only those at a path it had never seen with these bytes."""
    done = Counter(op["op"] for op in expected["operations"])
    return sum(done[kind] for kind in ("move", "rename", "modify", "copy", "add"))
