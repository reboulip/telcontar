"""Time handling: UTC, millisecond precision, ``Z`` suffix."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from telcontar.core.clock import now_iso, parse_iso, to_iso, utc_now
from telcontar.core.errors import ErrorCode, TctError
from tests.support.clock import FakeClock


def test_to_iso_uses_milliseconds_and_z() -> None:
    moment = datetime(2026, 12, 5, 9, 0, 0, 123_456, tzinfo=UTC)
    assert to_iso(moment) == "2026-12-05T09:00:00.123Z"


def test_to_iso_keeps_zero_milliseconds() -> None:
    assert to_iso(datetime(2026, 12, 5, 9, 0, 0, tzinfo=UTC)) == "2026-12-05T09:00:00.000Z"


def test_to_iso_converts_an_offset_to_utc() -> None:
    plus_one = timezone(timedelta(hours=1))
    assert to_iso(datetime(2026, 12, 5, 10, 0, 0, tzinfo=plus_one)) == "2026-12-05T09:00:00.000Z"


def test_to_iso_refuses_a_naive_datetime() -> None:
    with pytest.raises(TctError) as caught:
        to_iso(datetime(2026, 12, 5, 9, 0, 0))
    assert caught.value.code == ErrorCode.invalid_argument


@pytest.mark.parametrize(
    "text",
    [
        "2026-12-05T09:00:00Z",
        "2026-12-05T09:00:00.000Z",
        "2026-12-05T09:00:00+00:00",
        "2026-12-05T10:00:00+01:00",
    ],
)
def test_parse_iso_accepts_second_precision_and_offsets(text: str) -> None:
    assert parse_iso(text) == datetime(2026, 12, 5, 9, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize("text", ["2026-12-05T09:00:00", "yesterday", ""])
def test_parse_iso_refuses_naive_or_garbage(text: str) -> None:
    with pytest.raises(TctError) as caught:
        parse_iso(text)
    assert caught.value.code == ErrorCode.invalid_argument


def test_round_trip_at_millisecond_level() -> None:
    moment = datetime(2026, 12, 5, 9, 0, 0, 987_000, tzinfo=UTC)
    assert parse_iso(to_iso(moment)) == moment


def test_now_iso_uses_the_injected_clock() -> None:
    clock = FakeClock()
    assert now_iso(clock) == "2026-12-05T09:00:00.000Z"
    clock.advance(seconds=1.5)
    assert now_iso(clock) == "2026-12-05T09:00:01.500Z"


def test_default_clock_is_aware_utc() -> None:
    assert utc_now().utcoffset() == timedelta(0)
