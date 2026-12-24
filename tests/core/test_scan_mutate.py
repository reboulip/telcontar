"""The scanner against ``benchmarks/corpusgen``: scan a corpus, apply seeded mutations, scan again,
and compare every document with the states the mutation tool says it must get."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from benchmarks.corpusgen import mutate
from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.client import InProcessClient
from tests.support.corpora import copy_corpus
from tests.support.scan import (
    base_of,
    by_path,
    listing,
    open_client,
    scan_result,
    start,
    state_counts,
)


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


def _sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


async def _scan_mutate_scan(
    client: InProcessClient, tmp_path: Path, name: str, mutation_set: str
) -> tuple[str, dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Scan a copy of corpus ``name``, mutate it, scan again. Return the base id, both scan
    results, the final listing and the mutation oracle."""
    source = ensure_corpus(name, "S")
    base = tmp_path / "base"
    truth = copy_corpus(source, base)
    documents = {d["content_id"] for d in truth["documents"]}
    clutter = {c["path"]: _sha(base / c["path"]) for c in truth["clutter"]}
    # The oracle's ``duplicate`` ignores clutter: that is only right while no clutter file
    # shares its bytes with a document or with another clutter file.
    assert not documents & set(clutter.values())
    assert len(set(clutter.values())) == len(clutter)

    kb = await start(client, base)
    first = await scan_result(client, kb)
    assert first["counts"]["new"] == len(truth["documents"]) + len(truth["clutter"])
    expected = mutate.apply_mutations(base, source, 1, mutation_set)
    second = await scan_result(client, kb)
    return kb, first, second, await listing(client, kb), expected


def _check(
    items: list[dict[str, Any]],
    second: dict[str, Any],
    expected: dict[str, Any],
    clutter: set[str],
) -> None:
    listed = by_path(items)
    states = {entry["path"]: entry for entry in expected["states"]}
    skipped = set(expected["not_asserted"])
    assert len(listed) == len(items)  # no path twice
    assert set(listed) == set(states) | clutter  # nothing lost, nothing invented
    for path, entry in states.items():
        if path in skipped:
            continue
        item = listed[path]
        assert item["state"] == entry["state"], path
        assert item["content_id"] == entry["content_id"], path
        assert item["duplicate"] == entry["duplicate"], path
        assert item["from"] == (entry.get("from") if entry["state"] == "moved" else None), path
    for path in clutter:
        assert listed[path]["state"] in ("unchanged", "ignored"), path
    assert state_counts(items) == Counter(item["state"] for item in listed.values())
    counts = second["counts"]
    for state in ("new", "modified", "moved", "missing", "ignored", "unchanged"):
        assert counts[state] == sum(1 for item in items if item["state"] == state), state
    assert counts["duplicate"] == sum(1 for item in items if item["duplicate"])


def _hashed(expected: dict[str, Any]) -> int:
    """Files the second scan must hash: only those at a path it had never seen with these bytes."""
    done = Counter(op["op"] for op in expected["operations"])
    return sum(done[kind] for kind in ("move", "rename", "modify", "copy", "add"))


@pytest.mark.parametrize("name", ["sirh", "household", "labo"])
async def test_the_default_mutations_are_classified_as_the_oracle_says(
    client: InProcessClient, tmp_path: Path, name: str
) -> None:
    kb, first, second, items, expected = await _scan_mutate_scan(client, tmp_path, name, "default")
    clutter = {p for p in expected["not_asserted"] if p != ".tctignore"}
    _check(items, second, expected, clutter)
    done = Counter(op["op"] for op in expected["operations"])
    assert done == Counter({op: n for op, n in mutate.SETS["default"].items() if n})
    assert second["counts"]["moved"] == done["move"] + done["rename"]
    assert second["counts"]["modified"] == done["modify"]
    assert second["counts"]["missing"] == done["delete"]
    assert second["counts"]["new"] == done["copy"] + done["add"]
    assert second["counts"]["ignored"] > 0  # the folder .tctignore hides
    assert second["hashed_files"] == _hashed(expected)  # nothing else was read
    assert second["errors"] == [] and first["errors"] == []


@pytest.mark.parametrize("mutation_set", ["relocations", "contents"])
async def test_the_other_mutation_sets_on_sirh(
    client: InProcessClient, tmp_path: Path, mutation_set: str
) -> None:
    kb, _first, second, items, expected = await _scan_mutate_scan(
        client, tmp_path, "sirh", mutation_set
    )
    clutter = set(expected["not_asserted"])
    _check(items, second, expected, clutter)
    done = Counter(op["op"] for op in expected["operations"])
    assert done == Counter({op: n for op, n in mutate.SETS[mutation_set].items() if n})
    assert second["hashed_files"] == _hashed(expected)
    assert second["counts"]["ignored"] == 0


async def test_a_mutated_base_rescans_to_a_stable_state_and_rebuilds_identically(
    client: InProcessClient, tmp_path: Path
) -> None:
    kb, _first, _second, items, expected = await _scan_mutate_scan(
        client, tmp_path, "household", "default"
    )
    handle = base_of(client, kb)
    before = handle.state.dump_projection()
    third = await scan_result(client, kb)
    assert third["hashed_files"] == 0  # the unchanged rescan reads nothing
    assert third["counts"]["new"] == third["counts"]["moved"] == third["counts"]["modified"] == 0
    assert third["counts"]["missing"] == expected_missing(expected)
    # the scan wrote no record, so the projection is what it was
    assert handle.state.dump_projection() == before
    await client.call("kb.rebuild", {"kb": kb})
    assert handle.state.dump_projection() == before
    # states after the third scan: whatever changed before is plain "unchanged" now
    after = by_path(await listing(client, kb))
    for path, entry in ((e["path"], e) for e in expected["states"]):
        if path in set(expected["not_asserted"]):
            continue
        if entry["state"] in ("missing", "ignored"):
            assert after[path]["state"] == entry["state"]
        else:
            assert after[path]["state"] == "unchanged"


def expected_missing(expected: dict[str, Any]) -> int:
    return sum(1 for entry in expected["states"] if entry["state"] == "missing")
