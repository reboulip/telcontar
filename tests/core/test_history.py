"""Base history: the writer, the paged reader, ``since``/``until``, conflict copies, tolerance."""

from __future__ import annotations

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.repository import history as history_module
from telcontar.core.repository.base import KnowledgeBase, init_base, open_base
from telcontar.core.repository.kbtoml import update_kb_toml
from telcontar.core.repository.layout import Layout
from telcontar.core.repository.history import (
    DEFAULT_LIMIT,
    KIND_RE,
    KNOWN_KINDS,
    MAX_LIMIT,
    History,
    decode_cursor,
    encode_cursor,
    month_file_name,
)
from tests.support.clock import FakeClock
from tests.support.history import (
    BY,
    event_line,
    ids,
    make_history,
    month_path,
    ulid,
    write_month,
)
from tests.support.repository import (
    counter_ids,
    line,
    lock_is_free,
    read_text_lines,
    tree_snapshot,
    write_lines,
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "base"


def _fill(history: History, clock: FakeClock, count: int, kind: str = "scan") -> list[str]:
    """Append ``count`` events one second apart; return their ids oldest first."""
    found = []
    for number in range(count):
        found.append(history.append(kind, actor="cli", summary=f"event {number}").id)
        clock.advance(seconds=1)
    return found


def _code(caught: pytest.ExceptionInfo[TctError]) -> str:
    return str(caught.value.code)


# -- the writer -----------------------------------------------------------------------------------


def test_an_event_is_one_line_with_a_fixed_key_order_in_the_month_file(root: Path) -> None:
    history, layout, _ = make_history(root)
    event = history.append("scan", actor="cli", summary="Scan done", data={"counts": {"new": 3}})
    path = layout.journal / "history-2026-12.jsonl"
    [text] = read_text_lines(path)
    assert text == (
        '{"v":1,"id":"%s","at":"2026-12-05T09:00:00.000Z","by":"tct/test","actor":"cli",'
        '"kind":"scan","data":{"counts":{"new":3}},"summary":"Scan done"}' % event.id
    )
    assert event.at == "2026-12-05T09:00:00.000Z" and event.by == BY and event.v == 1
    assert event.data == {"counts": {"new": 3}} and event.summary == "Scan done"
    assert list(json.loads(text)) == ["v", "id", "at", "by", "actor", "kind", "data", "summary"]


def test_text_is_stored_as_utf8_not_escaped(root: Path) -> None:
    history, layout, _ = make_history(root)
    history.append("scan", actor="cli", summary="Résumé 日本語", data={"name": "Zoë"})
    raw = (layout.journal / "history-2026-12.jsonl").read_bytes()
    assert "Résumé 日本語".encode() in raw and b"\\u" not in raw
    assert history.last() is not None and history.last().summary == "Résumé 日本語"  # type: ignore[union-attr]


def test_the_known_kinds_are_the_five_of_the_spec() -> None:
    assert KNOWN_KINDS == ("init", "scan", "records", "migration", "repair")
    assert all(KIND_RE.fullmatch(kind) for kind in KNOWN_KINDS)


@pytest.mark.parametrize("kind", ["init", "scan", "archived_1x", "x.y_z", "a1"])
def test_free_kinds_are_accepted(root: Path, kind: str) -> None:
    history, _, _ = make_history(root)
    assert history.append(kind, actor="system", summary="").kind == kind


@pytest.mark.parametrize("kind", ["Scan", "1abc", "a/b", "", "scan\n", "a-b", "a b", "_x"])
def test_bad_kinds_are_refused_and_nothing_is_written(root: Path, kind: str) -> None:
    history, layout, _ = make_history(root)
    with pytest.raises(TctError) as caught:
        history.append(kind, actor="system", summary="")
    assert _code(caught) == ErrorCode.invalid_argument
    assert not layout.journal.exists()


def test_data_that_json_cannot_carry_is_refused_and_nothing_is_written(root: Path) -> None:
    history, layout, _ = make_history(root)
    for bad in ({"x": object()}, {"x": float("nan")}, {"x": "\ud800"}, {1, 2}):  # type: ignore[dict-item]
        with pytest.raises(TctError) as caught:
            history.append("scan", actor="cli", summary="", data=bad)  # type: ignore[arg-type]
        assert _code(caught) == ErrorCode.invalid_argument
    assert not layout.journal.exists()


def test_an_event_needs_an_actor_and_a_text_summary(root: Path) -> None:
    history, layout, _ = make_history(root)
    with pytest.raises(TctError):
        history.append("scan", actor="", summary="")
    with pytest.raises(TctError):
        history.append("scan", actor="cli", summary=None)  # type: ignore[arg-type]
    assert not layout.journal.exists()


def test_each_append_does_one_fsync(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    history, _, _ = make_history(root)
    calls: list[int] = []
    real = os.fsync

    def counting(descriptor: int) -> None:
        calls.append(descriptor)
        real(descriptor)

    monkeypatch.setattr(history_module.os, "fsync", counting)
    history.append("scan", actor="cli", summary="one")
    assert len(calls) == 1
    history.append("scan", actor="cli", summary="two")
    history.append("scan", actor="cli", summary="three")
    assert len(calls) == 3


def test_the_month_comes_from_the_utc_time_of_the_event(root: Path) -> None:
    history, layout, clock = make_history(
        root, clock=FakeClock(datetime(2026, 12, 31, 23, 59, 59, 999000, tzinfo=UTC))
    )
    first = history.append("scan", actor="cli", summary="last ms of December")
    clock.advance(milliseconds=2)
    second = history.append("scan", actor="cli", summary="first ms of January")
    assert (layout.journal / "history-2026-12.jsonl").is_file()
    assert (layout.journal / "history-2027-01.jsonl").is_file()
    assert [e.id for e in history.query(order="asc").events] == [first.id, second.id]
    assert history.last() == second
    assert month_file_name("2027-01-01T00:00:00.001Z") == "history-2027-01.jsonl"


def test_a_torn_last_line_stays_and_the_next_event_starts_a_new_line(root: Path) -> None:
    history, layout, _ = make_history(root)
    good = event_line(1, "2026-12-05T08:00:00.000Z")
    write_month(layout, "2026-12", [good, '{"v":1,"id":"01JD'], trailing_newline=False)
    event = history.append("scan", actor="cli", summary="after the crash")
    lines = read_text_lines(layout.journal / "history-2026-12.jsonl")
    assert lines[0] == good and lines[1] == '{"v":1,"id":"01JD'
    assert json.loads(lines[2])["id"] == event.id and len(lines) == 3
    assert ids(history, order="asc") == [ulid(1), event.id]


def test_a_file_that_ends_with_a_newline_gets_no_blank_line(root: Path) -> None:
    history, layout, clock = make_history(root)
    _fill(history, clock, 2)
    text = (layout.journal / "history-2026-12.jsonl").read_text(encoding="utf-8")
    assert text.endswith("\n") and "\n\n" not in text


def test_a_read_only_history_reads_but_never_writes(root: Path) -> None:
    writer, layout, clock = make_history(root)
    made = _fill(writer, clock, 2)
    reader, _, _ = make_history(root, read_only=True)
    assert reader.read_only
    before = tree_snapshot(root)
    with pytest.raises(TctError) as caught:
        reader.append("scan", actor="cli", summary="no")
    assert _code(caught) == ErrorCode.kb_read_only
    with pytest.raises(TctError) as merge_caught:
        reader.merge_conflict_copies()
    assert _code(merge_caught) == ErrorCode.kb_read_only
    assert set(ids(reader)) == set(made) and reader.last() is not None
    assert tree_snapshot(root) == before


def test_concurrent_appends_all_land_as_complete_lines(root: Path) -> None:
    history, layout, _ = make_history(root)
    barrier = threading.Barrier(8)

    def work(number: int) -> None:
        barrier.wait()
        for step in range(10):
            history.append("scan", actor="cli", summary=f"{number}-{step}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        for future in [pool.submit(work, n) for n in range(8)]:
            future.result()
    lines = read_text_lines(layout.journal / "history-2026-12.jsonl")
    assert len(lines) == 80 and len({json.loads(text)["id"] for text in lines}) == 80
    assert len(ids(history)) == 80


# -- paging ---------------------------------------------------------------------------------------


def test_paging_newest_first_walks_every_event_once(root: Path) -> None:
    history, _, clock = make_history(root)
    made = _fill(history, clock, 5)
    first = history.query(limit=2)
    assert [e.id for e in first.events] == [made[4], made[3]] and first.next_cursor is not None
    second = history.query(limit=2, cursor=first.next_cursor)
    assert [e.id for e in second.events] == [made[2], made[1]] and second.next_cursor is not None
    last = history.query(limit=2, cursor=second.next_cursor)
    assert [e.id for e in last.events] == [made[0]] and last.next_cursor is None


def test_paging_oldest_first(root: Path) -> None:
    history, _, clock = make_history(root)
    made = _fill(history, clock, 5)
    pages = []
    cursor = None
    while True:
        page = history.query(limit=2, order="asc", cursor=cursor)
        pages.append([e.id for e in page.events])
        cursor = page.next_cursor
        if cursor is None:
            break
    assert pages == [made[0:2], made[2:4], made[4:5]]


def test_an_exact_multiple_gives_no_empty_extra_page(root: Path) -> None:
    history, _, clock = make_history(root)
    _fill(history, clock, 4)
    page = history.query(limit=2)
    second = history.query(limit=2, cursor=page.next_cursor)
    assert len(second.events) == 2 and second.next_cursor is None
    assert history.query(limit=4).next_cursor is None
    assert history.query(limit=100).next_cursor is None


def test_paging_crosses_month_files(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-10", [event_line(1, "2026-10-05T09:00:00.000Z")])
    write_month(layout, "2026-11", [event_line(2, "2026-11-05T09:00:00.000Z")])
    write_month(
        layout,
        "2026-12",
        [event_line(3, "2026-12-05T09:00:00.000Z"), event_line(4, "2026-12-06T09:00:00.000Z")],
    )
    walked = []
    cursor = None
    while True:
        page = history.query(limit=1, cursor=cursor)
        walked += [e.id for e in page.events]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert walked == [ulid(4), ulid(3), ulid(2), ulid(1)]


def test_the_limit_is_clamped_to_1_and_500(root: Path) -> None:
    history, layout, clock = make_history(root)
    _fill(history, clock, 3)
    assert DEFAULT_LIMIT == 50 and MAX_LIMIT == 500
    assert len(history.query(limit=0).events) == 1
    assert len(history.query(limit=-5).events) == 1
    assert len(history.query(limit=9999).events) == 3
    write_month(
        layout,
        "2026-11",
        [event_line(n, f"2026-11-05T09:{n // 60:02d}:{n % 60:02d}.000Z") for n in range(1, 502)],
    )
    page = history.query(limit=9999)
    assert len(page.events) == 500 and page.next_cursor is not None


def test_a_default_page_has_fifty_events(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(
        layout,
        "2026-11",
        [event_line(n, f"2026-11-05T09:{n // 60:02d}:{n % 60:02d}.000Z") for n in range(1, 61)],
    )
    page = history.query()
    assert len(page.events) == 50 and page.next_cursor is not None


def test_a_cursor_round_trips_and_a_bad_one_is_refused() -> None:
    at, event_id = "2026-12-05T09:00:00.000Z", ulid(7)
    cursor = encode_cursor(at, event_id)
    assert "=" not in cursor and decode_cursor(cursor) == (at, event_id)
    for bad in (
        "",
        "not base64 !!",
        "%%%%",
        encode_cursor("yesterday", event_id),
        encode_cursor(at, ""),
        "bm8tcGlwZQ",  # base64 of "no-pipe"
        "éééé",
    ):
        with pytest.raises(TctError) as caught:
            decode_cursor(bad)
        assert _code(caught) == ErrorCode.invalid_argument, bad


def test_a_bad_cursor_is_refused_by_query(root: Path) -> None:
    history, _, clock = make_history(root)
    _fill(history, clock, 2)
    with pytest.raises(TctError) as caught:
        history.query(cursor="garbage!")
    assert _code(caught) == ErrorCode.invalid_argument


def test_an_unknown_order_is_refused(root: Path) -> None:
    history, _, _ = make_history(root)
    with pytest.raises(TctError) as caught:
        history.query(order="sideways")  # type: ignore[arg-type]
    assert _code(caught) == ErrorCode.invalid_argument


def test_an_empty_history_gives_an_empty_page(root: Path) -> None:
    history, layout, _ = make_history(root)
    page = history.query()
    assert page.events == () and page.next_cursor is None
    assert history.last() is None and history.last("scan") is None
    assert not layout.journal.exists()  # reading never creates anything


# -- since and until ------------------------------------------------------------------------------


@pytest.fixture
def dated(root: Path) -> tuple[History, dict[str, str]]:
    history, layout, _ = make_history(root)
    stamps = {
        "before": "2026-12-04T23:59:59.999Z",
        "midnight": "2026-12-05T00:00:00.000Z",
        "noon": "2026-12-05T12:00:00.000Z",
        "evening": "2026-12-05T23:59:59.999Z",
        "next": "2026-12-06T00:00:00.000Z",
    }
    write_month(layout, "2026-12", [event_line(n, at) for n, at in enumerate(stamps.values(), 1)])
    return history, {name: ulid(n) for n, name in enumerate(stamps, 1)}


def test_a_date_only_since_includes_midnight_utc(dated: tuple[History, dict[str, str]]) -> None:
    history, eid = dated
    found = ids(history, since="2026-12-05", order="asc")
    assert found == [eid["midnight"], eid["noon"], eid["evening"], eid["next"]]


def test_a_datetime_since_is_inclusive_and_understands_offsets(
    dated: tuple[History, dict[str, str]],
) -> None:
    history, eid = dated
    assert eid["midnight"] in ids(history, since="2026-12-05T00:00:00.000Z")
    assert eid["midnight"] in ids(history, since="2026-12-05T01:00:00+01:00")  # = 00:00Z
    assert eid["midnight"] not in ids(history, since="2026-12-05T00:00:00.001Z")
    assert eid["before"] in ids(history, since="2026-12-04T23:59:59Z")  # second precision


def test_an_event_id_since_excludes_that_event(dated: tuple[History, dict[str, str]]) -> None:
    history, eid = dated
    assert ids(history, since=eid["noon"], order="asc") == [eid["evening"], eid["next"]]
    assert ids(history, since=eid["noon"].lower(), order="asc") == [eid["evening"], eid["next"]]
    assert ids(history, since=eid["next"]) == []


def test_an_unknown_event_id_a_naive_time_or_nonsense_since_is_refused(
    dated: tuple[History, dict[str, str]],
) -> None:
    history, _ = dated
    for bad in (
        ulid(999),  # looks like an id, but no such event
        "2026-12-05T09:00:00",  # no time zone
        "yesterday",
        "2026-13-45",
        "",
        "2026-12",
    ):
        with pytest.raises(TctError) as caught:
            history.query(since=bad)
        assert _code(caught) == ErrorCode.invalid_argument, bad


def test_a_date_only_until_includes_the_whole_day(dated: tuple[History, dict[str, str]]) -> None:
    history, eid = dated
    found = ids(history, until="2026-12-05", order="asc")
    assert found == [eid["before"], eid["midnight"], eid["noon"], eid["evening"]]


def test_a_datetime_until_is_inclusive(dated: tuple[History, dict[str, str]]) -> None:
    history, eid = dated
    assert ids(history, until="2026-12-05T12:00:00.000Z", order="asc")[-1] == eid["noon"]
    assert ids(history, until="2026-12-05T11:59:59.999Z", order="asc")[-1] == eid["midnight"]
    assert ids(history, until="2026-12-05T13:00:00+01:00", order="asc")[-1] == eid["noon"]


def test_since_and_until_together_and_an_empty_window(
    dated: tuple[History, dict[str, str]],
) -> None:
    history, eid = dated
    assert ids(history, since="2026-12-05", until="2026-12-05", order="asc") == [
        eid["midnight"],
        eid["noon"],
        eid["evening"],
    ]
    assert ids(history, since="2026-12-06", until="2026-12-05") == []


def test_until_does_not_take_an_event_id_or_a_naive_time(
    dated: tuple[History, dict[str, str]],
) -> None:
    history, eid = dated
    for bad in (eid["noon"], "2026-12-05T09:00:00", "tomorrow"):
        with pytest.raises(TctError) as caught:
            history.query(until=bad)
        assert _code(caught) == ErrorCode.invalid_argument, bad


def test_filters_and_cursor_work_together_across_months(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-10", [event_line(1, "2026-10-31T23:00:00.000Z")])
    write_month(
        layout,
        "2026-11",
        [event_line(2, "2026-11-01T00:00:00.000Z"), event_line(3, "2026-11-30T23:59:59.999Z")],
    )
    write_month(layout, "2026-12", [event_line(4, "2026-12-01T00:00:00.000Z")])
    first = history.query(since="2026-11-01", until="2026-11-30", limit=1, order="asc")
    assert [e.id for e in first.events] == [ulid(2)]
    second = history.query(
        since="2026-11-01", until="2026-11-30", limit=1, order="asc", cursor=first.next_cursor
    )
    assert [e.id for e in second.events] == [ulid(3)] and second.next_cursor is None


# -- kinds ----------------------------------------------------------------------------------------


def test_kinds_filter_and_unknown_kinds_survive_a_round_trip(root: Path) -> None:
    history, layout, clock = make_history(root)
    a = history.append("archived_1x", actor="cli", summary="").id
    clock.advance(seconds=1)
    b = history.append("x.y_z", actor="cli", summary="").id
    clock.advance(seconds=1)
    c = history.append("scan", actor="cli", summary="").id
    write_month(  # a newer writer's kind that this version would refuse to write
        layout,
        "2026-11",
        [event_line(1, "2026-11-05T09:00:00.000Z", kind="Future-Kind")],
    )
    assert ids(history, kinds=["archived_1x"]) == [a]
    assert ids(history, kinds=["x.y_z", "scan"], order="asc") == [b, c]
    assert ids(history, kinds=[]) == ids(history) and len(ids(history)) == 4
    assert ids(history, kinds=["init"]) == []
    assert history.last() is not None and history.last().kind == "scan"  # type: ignore[union-attr]
    found = {e.kind for e in history.query(limit=10).events}
    assert found == {"archived_1x", "x.y_z", "scan", "Future-Kind"}


def test_a_bad_kind_in_a_filter_is_refused(root: Path) -> None:
    history, _, _ = make_history(root)
    for bad in (["Scan"], ["scan", "1x"], [""]):
        with pytest.raises(TctError) as caught:
            history.query(kinds=bad)
        assert _code(caught) == ErrorCode.invalid_argument
    with pytest.raises(TctError):
        history.last("Scan")


def test_last_returns_the_newest_match_across_months(root: Path) -> None:
    history, layout, _ = make_history(root)
    assert history.last("scan") is None
    write_month(layout, "2026-09", [event_line(1, "2026-09-05T09:00:00.000Z", kind="scan")])
    write_month(
        layout,
        "2026-10",
        [
            event_line(2, "2026-10-05T09:00:00.000Z", kind="scan"),
            event_line(3, "2026-10-06T09:00:00.000Z", kind="repair"),
        ],
    )
    write_month(layout, "2026-11", [event_line(4, "2026-11-05T09:00:00.000Z", kind="repair")])
    scan = history.last("scan")
    assert scan is not None and scan.id == ulid(2)
    anything = history.last()
    assert anything is not None and anything.id == ulid(4)
    assert history.last("migration") is None


# -- ordering -------------------------------------------------------------------------------------


def test_events_with_the_same_time_are_ordered_by_id(root: Path) -> None:
    history, layout, _ = make_history(root)
    same = "2026-12-05T09:00:00.000Z"
    write_month(layout, "2026-12", [event_line(3, same), event_line(1, same), event_line(2, same)])
    assert ids(history, order="asc") == [ulid(1), ulid(2), ulid(3)]
    assert ids(history) == [ulid(3), ulid(2), ulid(1)]
    page = history.query(limit=1, order="asc", cursor=encode_cursor(same, ulid(1)))
    assert [e.id for e in page.events] == [ulid(2)]


def test_times_are_compared_as_times_not_as_text(root: Path) -> None:
    history, layout, _ = make_history(root)
    # As text, "09:00:00Z" sorts after "09:00:00.500Z" ("Z" is above "."): as time it is before.
    write_month(
        layout,
        "2026-12",
        [
            event_line(1, "2026-12-05T09:00:00.500Z"),
            event_line(2, "2026-12-05T09:00:00Z"),
            event_line(3, "2026-12-05T09:00:01Z"),
        ],
    )
    assert ids(history, order="asc") == [ulid(2), ulid(1), ulid(3)]


# -- damaged files --------------------------------------------------------------------------------


def test_lines_that_cannot_be_read_are_skipped(root: Path) -> None:
    history, layout, _ = make_history(root)
    path = layout.journal / "history-2026-12.jsonl"
    layout.journal.mkdir(parents=True)
    good = [event_line(n, f"2026-12-05T09:00:0{n}.000Z") for n in (1, 2, 3)]
    pieces = [
        good[0].encode(),
        b"this is not json",
        b'{"v":1,"id":"01JD',  # a torn line in the middle
        event_line(8, v=2).encode(),  # a newer format
        event_line(9, v=True).encode(),  # a boolean is not a version
        event_line(10, v="1").encode(),
        b"[1,2,3]",
        b"\xff\xfe\xfd",  # not UTF-8
        b'{"v":1,"at":"2026-12-05T09:00:00.000Z","kind":"scan"}',  # no id
        b'{"v":1,"id":"X1","kind":"scan"}',  # no time
        b'{"v":1,"id":"X2","at":"not a time","kind":"scan"}',
        b'{"v":1,"id":"X3","at":"2026-12-05T09:00:00.000Z"}',  # no kind
        b'{"v":1,"id":"X4","at":"2026-12-05T09:00:00","kind":"scan"}',  # no time zone
        b"",
        b"   ",
        good[1].encode(),
        good[2].encode()[:-9],  # torn last line, no newline
    ]
    path.write_bytes(b"\n".join(pieces))
    before = path.read_bytes()
    assert ids(history, order="asc") == [ulid(1), ulid(2)]
    assert history.last() is not None and history.last().id == ulid(2)  # type: ignore[union-attr]
    assert path.read_bytes() == before  # reading repairs nothing


def test_a_complete_last_line_without_a_newline_is_still_read(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(1), event_line(2)], trailing_newline=False)
    assert ids(history, order="asc") == [ulid(1), ulid(2)]


def test_missing_optional_fields_get_defaults_and_unknown_fields_are_ignored(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(
        layout,
        "2026-12",
        ['{"v":1,"id":"A1","at":"2026-12-05T09:00:00.000Z","kind":"scan","future":[1],"data":7}'],
    )
    [event] = history.query().events
    assert (event.by, event.actor, event.summary, event.data) == ("", "", "", {})
    assert event.to_dict()["kind"] == "scan" and "future" not in event.to_dict()


def test_other_files_in_the_journal_folder_are_not_history(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(1)])
    for name in ("notes.jsonl", "history-2026-1.jsonl", "history-2026-120.jsonl", "journal.jsonl"):
        (layout.journal / name).write_text(event_line(2) + "\n", encoding="utf-8")
    (layout.journal / "history-2026-12.jsonl.tmp").write_text(event_line(3) + "\n")
    assert ids(history) == [ulid(1)]


# -- sync-conflict copies -------------------------------------------------------------------------


A, B, C = 1, 2, 3
T_A, T_B, T_C = "2026-12-05T09:00:00.000Z", "2026-12-05T10:00:00.000Z", "2026-12-05T11:00:00.000Z"


def _conflict(layout: object, suffix: str = " (conflicted copy)") -> None:
    write_month(layout, "2026-12", [event_line(A, T_A), event_line(C, T_C)])  # type: ignore[arg-type]
    write_month(
        layout,  # type: ignore[arg-type]
        "2026-12",
        [event_line(B, T_B), event_line(C, T_C)],
        suffix=suffix,
    )


@pytest.mark.parametrize("suffix", [" (conflicted copy)", "-PC", ".sync-conflict-1", "_2", " (1)"])
def test_a_copy_is_read_as_a_union_by_event_id(root: Path, suffix: str) -> None:
    history, layout, _ = make_history(root)
    _conflict(layout, suffix)
    assert ids(history, order="asc") == [ulid(A), ulid(B), ulid(C)]
    assert ids(history) == [ulid(C), ulid(B), ulid(A)]
    assert history.last() is not None and history.last().id == ulid(C)  # type: ignore[union-attr]


def test_a_copy_without_its_canonical_file_is_still_read(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(B, T_B)], suffix=" (conflicted copy)")
    assert ids(history) == [ulid(B)]


def test_files_whose_names_only_look_like_copies_are_not_read(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(A, T_A)])
    for name in ("history-2026-120.jsonl", "history-2026-1.jsonl", "notes.jsonl"):
        (layout.journal / name).write_text(event_line(B, T_B) + "\n", encoding="utf-8")
    assert ids(history) == [ulid(A)]


def test_a_read_only_query_unions_copies_without_touching_anything(root: Path) -> None:
    _, layout, _ = make_history(root)
    _conflict(layout)
    reader, _, _ = make_history(root, read_only=True)
    before = tree_snapshot(root)
    assert ids(reader, order="asc") == [ulid(A), ulid(B), ulid(C)]
    assert tree_snapshot(root) == before


def _bin_files(root: Path) -> list[Path]:
    folder = root / ".tct" / "bin"
    return sorted(p for p in folder.rglob("*") if p.is_file()) if folder.exists() else []


def test_a_writable_merge_appends_unseen_events_and_moves_the_copy_to_the_bin(
    root: Path,
) -> None:
    history, layout, _ = make_history(root)
    _conflict(layout)
    copy = month_path(layout, "2026-12", " (conflicted copy)")
    original = copy.read_bytes()
    result = history.merge_conflict_copies()
    assert result.merged == ("journal/history-2026-12 (conflicted copy).jsonl",)
    assert result.unmerged == () and not result.is_empty()
    assert not copy.exists()
    canonical = month_path(layout, "2026-12")
    assert [json.loads(t)["id"] for t in read_text_lines(canonical)] == [
        ulid(A),
        ulid(C),
        ulid(B),
    ]
    assert ids(history, order="asc") == [ulid(A), ulid(B), ulid(C)]
    stored = [p for p in _bin_files(root) if p.name != "manifest.json"]
    assert [p.read_bytes() for p in stored] == [original]
    [manifest_path] = [p for p in _bin_files(root) if p.name == "manifest.json"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["reason"] == "sync-conflict" and manifest["plan_id"] is None
    assert (
        manifest["entries"][0]["original"] == ".tct/journal/history-2026-12 (conflicted copy).jsonl"
    )
    assert history.merge_conflict_copies().is_empty()  # idempotent


def test_a_merge_keeps_the_original_text_of_events_including_unknown_fields(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(A, T_A)])
    foreign = event_line(B, T_B, data={"k": "é"}, shiny_new_field=[1, 2])
    write_month(layout, "2026-12", [foreign], suffix="-PC")
    history.merge_conflict_copies()
    assert read_text_lines(month_path(layout, "2026-12"))[-1] == foreign


def test_a_merge_without_a_canonical_file_creates_it(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(B, T_B)], suffix=" (conflicted copy)")
    assert len(history.merge_conflict_copies().merged) == 1
    assert [json.loads(t)["id"] for t in read_text_lines(month_path(layout, "2026-12"))] == [
        ulid(B)
    ]


def test_a_copy_with_only_known_events_is_still_moved(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(A, T_A)])
    write_month(layout, "2026-12", [event_line(A, T_A)], suffix=" (1)")
    canonical_before = month_path(layout, "2026-12").read_bytes()
    assert len(history.merge_conflict_copies().merged) == 1
    assert month_path(layout, "2026-12").read_bytes() == canonical_before


def test_several_copies_and_months_merge_in_one_batch(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-11", [event_line(1, "2026-11-05T09:00:00.000Z")])
    write_month(layout, "2026-11", [event_line(2, "2026-11-06T09:00:00.000Z")], suffix="-PC")
    write_month(layout, "2026-12", [event_line(3, T_A)])
    write_month(layout, "2026-12", [event_line(4, T_B)], suffix=" (conflicted copy)")
    write_month(layout, "2026-12", [event_line(5, T_C)], suffix=" (1)")
    result = history.merge_conflict_copies()
    assert len(result.merged) == 3
    assert ids(history, order="asc") == [ulid(n) for n in (1, 2, 3, 4, 5)]
    assert len({p.parent.parent for p in _bin_files(root) if p.name == "manifest.json"}) == 1
    assert sorted(p.name for p in layout.journal.iterdir()) == [
        "history-2026-11.jsonl",
        "history-2026-12.jsonl",
    ]


def test_a_copy_with_a_torn_tail_is_merged_and_kept_whole_in_the_bin(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(A, T_A)])
    copy = write_month(
        layout,
        "2026-12",
        [event_line(B, T_B), '{"v":1,"id":"01JD'],
        suffix="-PC",
        trailing_newline=False,
    )
    original = copy.read_bytes()
    history.merge_conflict_copies()
    assert ids(history, order="asc") == [ulid(A), ulid(B)]
    assert [p.read_bytes() for p in _bin_files(root) if p.name != "manifest.json"] == [original]


def test_a_copy_with_lines_of_a_newer_format_is_left_alone(root: Path) -> None:
    history, layout, _ = make_history(root)
    write_month(layout, "2026-12", [event_line(A, T_A)])
    copy = write_month(
        layout,
        "2026-12",
        [event_line(B, T_B), event_line(9, T_C, v=2)],
        suffix=" (conflicted copy)",
    )
    before = tree_snapshot(root)
    result = history.merge_conflict_copies()
    assert result.merged == () and result.unmerged == (
        "journal/history-2026-12 (conflicted copy).jsonl",
    )
    assert copy.is_file() and tree_snapshot(root) == before
    assert ids(history, order="asc") == [ulid(A), ulid(B)]  # still read as a union in memory


def test_a_failing_move_leaves_the_copy_and_the_next_merge_finishes_the_job(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history, layout, _ = make_history(root)
    _conflict(layout)

    def broken(*args: object, **kwargs: object) -> Path:
        raise PermissionError("held by a sync client")

    monkeypatch.setattr(history_module.trash, "set_aside", broken)
    result = history.merge_conflict_copies()
    assert result.merged == () and len(result.unmerged) == 1
    assert month_path(layout, "2026-12", " (conflicted copy)").is_file()
    assert ids(history, order="asc") == [ulid(A), ulid(B), ulid(C)]
    monkeypatch.undo()
    assert len(history.merge_conflict_copies().merged) == 1
    assert [json.loads(t)["id"] for t in read_text_lines(month_path(layout, "2026-12"))].count(
        ulid(B)
    ) == 1


# -- wiring: init_base and open_base --------------------------------------------------------------

AT = "2026-12-05T09:00:00.000Z"
VERSION = "2.0.0-test"
_IDS = counter_ids()  # one factory for the whole module: ids stay unique inside every base


@pytest.fixture
def home(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    folder = tmp_path / "base"
    folder.mkdir()
    write_lines(folder / "a.txt", ["hello"])
    return folder


def _init(home: TctHome, base: Path, **extra: object) -> str:
    result = init_base(
        home,
        base,
        clock=FakeClock(),
        new_id=_IDS.new,
        version=VERSION,
        **extra,  # type: ignore[arg-type]
    )
    return result.kb_id


def _open(home: TctHome, base: Path, *, actor: str = "cli") -> KnowledgeBase:
    return open_base(home, base, clock=FakeClock(), new_id=_IDS.new, version=VERSION, actor=actor)


def _events(kb: KnowledgeBase, **query: object) -> list[history_module.HistoryEvent]:
    return list(kb.history.query(limit=500, order="asc", **query).events)  # type: ignore[arg-type]


def _torn_shard(kb: KnowledgeBase) -> Path:
    path = kb.layout.file_for_id("doc", "01JD")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(line("doc", "01JD", AT, {"a": 1}).encode() + b"\n{torn")
    return path


def test_init_records_an_init_event_with_the_actor_and_the_version(
    home: TctHome, base: Path
) -> None:
    kb_id = _init(home, base, name="Demo", actor="cli")
    [text] = read_text_lines(base / ".tct" / "journal" / "history-2026-12.jsonl")
    event = json.loads(text)
    assert (event["kind"], event["actor"], event["by"]) == ("init", "cli", f"tct/{VERSION}")
    assert event["at"] == AT and event["summary"] == "Base created: Demo"
    assert event["data"] == {"kb_id": kb_id, "name": "Demo", "profile": "generic", "schema": 1}


def test_init_without_an_actor_says_system(home: TctHome, base: Path) -> None:
    _init(home, base)
    kb = _open(home, base)
    try:
        assert [e.actor for e in _events(kb)] == ["system"]
    finally:
        kb.close()


def test_a_second_init_adds_no_second_init_event(home: TctHome, base: Path) -> None:
    _init(home, base, actor="cli")
    journal = base / ".tct" / "journal" / "history-2026-12.jsonl"
    before = journal.read_bytes()
    assert (
        init_base(
            home, base, clock=FakeClock(), new_id=_IDS.new, version="9.9", actor="mcp:x"
        ).created
        is False
    )
    assert journal.read_bytes() == before
    kb = _open(home, base)
    try:
        assert [e.kind for e in _events(kb)] == ["init"]
    finally:
        kb.close()


def test_a_refused_init_writes_no_history(home: TctHome, tmp_path: Path) -> None:
    with pytest.raises(TctError):
        _init(home, tmp_path / "missing")
    assert not (tmp_path / "missing").exists()


def test_a_clean_writable_open_adds_no_event_and_changes_nothing(home: TctHome, base: Path) -> None:
    _init(home, base)
    before = tree_snapshot(base)
    kb = _open(home, base)
    try:
        assert not kb.history.read_only and [e.kind for e in _events(kb)] == ["init"]
    finally:
        kb.close()
    assert tree_snapshot(base) == before


def test_a_writable_open_that_repairs_a_file_records_one_repair_event(
    home: TctHome, base: Path
) -> None:
    _init(home, base)
    probe = _open(home, base)
    path = _torn_shard(probe)
    probe.close()
    kb = _open(home, base, actor="mcp:claude")
    try:
        events = _events(kb)
        assert [e.kind for e in events] == ["init", "repair"]
        repair = events[1]
        assert repair.actor == "mcp:claude" and repair.by == f"tct/{VERSION}"
        assert repair.data["truncated"] == [f"docs/{path.name}"]
        assert repair.data["corrupt"] == [] and repair.data["history_merged"] == []
        assert "1 damaged record file(s) repaired" in repair.summary
    finally:
        kb.close()
    again = _open(home, base)  # the file is repaired now: nothing more to report
    try:
        assert [e.kind for e in _events(again)] == ["init", "repair"]
    finally:
        again.close()


def test_a_read_only_open_records_no_repair_event_and_cannot_append(
    home: TctHome, base: Path
) -> None:
    _init(home, base)
    holder = _open(home, base)
    _torn_shard(holder)
    before = tree_snapshot(base)
    reader = _open(home, base)
    try:
        assert reader.read_only and reader.history.read_only
        assert reader.repair_report.truncated  # found, not repaired
        assert [e.kind for e in _events(reader)] == ["init"]
        with pytest.raises(TctError) as caught:
            reader.history.append("scan", actor="cli", summary="no")
        assert _code(caught) == ErrorCode.kb_read_only
    finally:
        reader.close()
        holder.close()
    assert tree_snapshot(base) == before


def test_a_base_with_a_newer_format_opens_read_only_with_no_repair_event(
    home: TctHome, base: Path
) -> None:
    _init(home, base)
    update_kb_toml(base / ".tct" / "kb.toml", {"schema": 2})
    before = tree_snapshot(base)
    kb = _open(home, base)
    try:
        assert kb.read_only and kb.history.read_only
        assert [e.kind for e in _events(kb)] == ["init"]
    finally:
        kb.close()
    assert tree_snapshot(base) == before


def test_a_writable_open_merges_history_copies_and_says_so_in_a_repair_event(
    home: TctHome, base: Path
) -> None:
    _init(home, base)
    layout = Layout(base)
    write_month(
        layout, "2026-12", [event_line(B, "2026-12-05T08:30:00.000Z")], suffix=" (conflicted copy)"
    )
    kb = _open(home, base)
    try:
        events = _events(kb)
        assert [e.kind for e in events] == ["scan", "init", "repair"]
        repair = events[2]
        assert repair.data["history_merged"] == ["journal/history-2026-12 (conflicted copy).jsonl"]
        assert (
            repair.data["truncated"] == [] and "1 sync-conflict copy(ies) merged" in repair.summary
        )
        assert not month_path(layout, "2026-12", " (conflicted copy)").exists()
        assert any(p.name == "manifest.json" for p in (base / ".tct" / "bin").rglob("*"))
    finally:
        kb.close()


def test_a_read_only_open_reads_history_copies_in_memory_and_moves_nothing(
    home: TctHome, base: Path
) -> None:
    _init(home, base)
    layout = Layout(base)
    write_month(layout, "2026-12", [event_line(B, "2026-12-05T08:30:00.000Z")], suffix="-PC")
    holder = _open(home, base)  # merges the copy: put it back for the reader
    holder_events = [e.kind for e in _events(holder)]
    write_month(layout, "2026-12", [event_line(C, "2026-12-05T09:40:00.000Z")], suffix="-PC")
    before = tree_snapshot(base)
    reader = _open(home, base)
    try:
        assert reader.read_only
        assert [e.id for e in _events(reader)][-1] == ulid(C)
        assert holder_events == ["scan", "init", "repair"]
    finally:
        reader.close()
        holder.close()
    assert tree_snapshot(base) == before


def test_a_failure_while_recording_the_repair_releases_the_writer_lock(
    home: TctHome, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb_id = _init(home, base)
    probe = _open(home, base)
    _torn_shard(probe)
    probe.close()

    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(History, "append", broken)
    with pytest.raises(OSError):
        _open(home, base)
    assert lock_is_free(home.kb_dir(kb_id) / "writer.lock")
