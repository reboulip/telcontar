"""The file axis: ``file_state`` truth table, ``annotate_states``, and ``documents_with_state``."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.state.db import StateDB
from telcontar.core.state.status import FILE_STATES, annotate_states, file_state
from tests.support.documents import SCAN_1, SCAN_2, SCAN_3, make_repos
from tests.support.state import open_state, populate

LATEST = "01JSCAN000000000000000009Z"


def oracle(
    ignored: bool, missing: bool, kind: str | None, scan: str | None, latest: str | None
) -> str:
    """The rules written the long way round."""
    if ignored:
        return "ignored"
    if missing:
        return "missing"
    if latest is not None and scan == latest and kind in ("new", "modified", "moved"):
        return str(kind)
    return "unchanged"


def test_the_six_states_are_the_ones_of_the_spec() -> None:
    assert set(FILE_STATES) == {"new", "unchanged", "modified", "moved", "missing", "ignored"}


@pytest.mark.parametrize(
    ("ignored", "missing", "kind", "scan_is_latest", "latest_is_known"),
    list(
        itertools.product(
            (False, True),
            (False, True),
            ("new", "modified", "moved", None),
            (False, True),
            (False, True),
        )
    ),
)
def test_file_state_truth_table(
    ignored: bool, missing: bool, kind: str | None, scan_is_latest: bool, latest_is_known: bool
) -> None:
    latest = LATEST if latest_is_known else None
    scan = LATEST if scan_is_latest else SCAN_1
    got = file_state(
        ignored=ignored,
        missing=missing,
        last_change_kind=kind,
        last_change_scan=scan,
        latest_scan=latest,
    )
    assert got == oracle(ignored, missing, kind, scan, latest)
    assert got in FILE_STATES


def test_ignored_beats_missing_and_missing_beats_a_change() -> None:
    both = {"last_change_kind": "moved", "last_change_scan": LATEST, "latest_scan": LATEST}
    assert file_state(ignored=True, missing=True, **both) == "ignored"
    assert file_state(ignored=False, missing=True, **both) == "missing"
    assert file_state(ignored=False, missing=False, **both) == "moved"


def test_a_change_of_an_earlier_scan_is_unchanged_now() -> None:
    state = file_state(
        ignored=False,
        missing=False,
        last_change_kind="modified",
        last_change_scan=SCAN_1,
        latest_scan=SCAN_2,
    )
    assert state == "unchanged"


def test_no_completed_scan_means_unchanged() -> None:
    state = file_state(
        ignored=False,
        missing=False,
        last_change_kind="new",
        last_change_scan=SCAN_1,
        latest_scan=None,
    )
    assert state == "unchanged"


def row(doc_id: str, content: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "doc_id": doc_id,
        "path": f"{doc_id}.txt",
        "content_id": content,
        "missing_since": None,
        "ignored": 0,
        "last_change_kind": "new",
        "last_change_scan": SCAN_1,
        "last_change_from": None,
    }
    return {**base, **over}


def by_id(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["doc_id"]: r for r in rows}


def test_duplicates_are_two_or_more_live_documents_with_one_content() -> None:
    rows = annotate_states(
        [row("a", "c1"), row("b", "c1"), row("c", "c2"), row("d", "c3"), row("e", "c3")], SCAN_1
    )
    flags = {doc_id: r["duplicate"] for doc_id, r in by_id(rows).items()}
    assert flags == {"a": True, "b": True, "c": False, "d": True, "e": True}


def test_a_missing_or_ignored_twin_does_not_make_a_duplicate() -> None:
    rows = by_id(
        annotate_states(
            [
                row("a", "c1"),
                row("b", "c1", missing_since="2026-12-05T10:00:00.000Z"),
                row("c", "c2"),
                row("d", "c2", ignored=1),
            ],
            SCAN_1,
        )
    )
    assert [rows[k]["duplicate"] for k in "abcd"] == [False, False, False, False]
    assert rows["b"]["state"] == "missing" and rows["d"]["state"] == "ignored"


def test_the_gone_twin_leaves_the_other_two_still_duplicates() -> None:
    rows = by_id(
        annotate_states([row("a", "c1"), row("b", "c1"), row("c", "c1", missing_since="x")], SCAN_1)
    )
    assert [rows[k]["duplicate"] for k in "abc"] == [True, True, False]


def test_from_is_set_only_for_a_moved_document() -> None:
    moved = row("m", "c1", last_change_kind="moved", last_change_from="old/place.txt")
    other = row("n", "c2", last_change_kind="moved", last_change_from="old/other.txt")
    plain = row("p", "c3")
    now = by_id(annotate_states([moved, other, plain], SCAN_1))
    assert now["m"]["state"] == "moved" and now["m"]["from"] == "old/place.txt"
    assert now["p"]["state"] == "new" and now["p"]["from"] is None
    # both moves were made by SCAN_1: once SCAN_2 is the latest scan neither is "moved" any more
    later = by_id(annotate_states([moved, other], SCAN_2))
    assert [later[k]["state"] for k in "mn"] == ["unchanged", "unchanged"]
    assert [later[k]["from"] for k in "mn"] == [None, None]


def test_annotate_keeps_every_column_and_does_not_touch_its_input() -> None:
    original = row("a", "c1")
    snapshot = dict(original)
    [out] = annotate_states([original], SCAN_1)
    assert original == snapshot
    assert snapshot.items() <= out.items()
    assert {"state", "duplicate", "from"} <= set(out)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[StateDB]:
    repos = make_repos(tmp_path / "base")
    repos.layout.root.mkdir(exist_ok=True)
    populate(repos)
    state = open_state(repos, tmp_path / "local" / "state.db")
    yield state
    state.close()


def test_documents_with_state_after_the_second_scan(db: StateDB) -> None:
    rows = {r["path"]: r for r in db.documents_with_state(SCAN_2)}
    assert rows["contracts/alpha.pdf"]["state"] == "unchanged"  # created by scan 1
    assert rows["reports/beta.docx"]["duplicate"] and rows["reports/copy of beta.docx"]["duplicate"]
    assert rows["archive/gamma.txt"]["state"] == "moved"
    assert rows["archive/gamma.txt"]["from"] == "inbox/gamma.txt"
    assert rows["notes/delta.md"]["state"] == "modified"
    assert rows["old/epsilon.txt"]["state"] == "missing"
    assert (
        "inbox/gamma.txt" not in rows
    )  # the old path is not a row, only the `from` of the new one
    assert all(r["state"] in FILE_STATES for r in rows.values())


def test_documents_with_state_when_the_first_scan_is_the_latest(db: StateDB) -> None:
    rows = db.documents_with_state(SCAN_1)
    # scan 1 created every document; the scan-2 operations (not finished here) changed three of them
    states = {r["path"]: r["state"] for r in rows}
    assert states["contracts/alpha.pdf"] == "new"
    assert states["reports/beta.docx"] == "new"
    assert states["archive/gamma.txt"] == "unchanged"  # moved by scan 2, which has not finished


def test_documents_with_state_before_any_scan(db: StateDB) -> None:
    states = {r["state"] for r in db.documents_with_state(None)}
    assert states == {"unchanged", "missing"}


def test_ignored_wins_in_the_rows_from_the_database(tmp_path: Path) -> None:
    repos = make_repos(tmp_path / "base")
    repos.layout.root.mkdir(exist_ok=True)
    populate(repos)
    (tmp_path / "base" / ".tctignore").write_text("old/\nreports/\n", encoding="utf-8")
    state = open_state(repos, tmp_path / "local" / "state.db")
    try:
        rows = {r["path"]: r for r in state.documents_with_state(SCAN_2)}
        assert rows["old/epsilon.txt"]["state"] == "ignored"  # ignored beats missing
        assert rows["reports/beta.docx"]["state"] == "ignored"
        assert not rows["reports/beta.docx"]["duplicate"]  # ignored twins are not live
        assert rows["notes/delta.md"]["state"] == "modified"
    finally:
        state.close()


def test_a_later_scan_turns_the_old_changes_into_unchanged(db: StateDB) -> None:
    states = {r["state"] for r in db.documents_with_state(SCAN_3)}
    assert states == {"unchanged", "missing"}
