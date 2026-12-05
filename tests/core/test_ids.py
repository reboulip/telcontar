"""ULIDs: format, monotonic order, thread safety."""

from __future__ import annotations

import threading

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import (
    UlidFactory,
    is_ulid,
    new_ulid,
    normalize_ulid,
    ulid_timestamp_ms,
)


def _factory(ms: int = 1_700_000_000_123, entropy: bytes = b"\x01" * 10) -> UlidFactory:
    return UlidFactory(now_ms=lambda: ms, entropy=lambda size: entropy[:size])


def test_new_ulid_has_the_canonical_form() -> None:
    value = new_ulid()
    assert len(value) == 26
    assert is_ulid(value)
    assert "/" not in value and "\\" not in value


def test_timestamp_round_trips() -> None:
    assert ulid_timestamp_ms(_factory(1_700_000_000_123).new()) == 1_700_000_000_123


def test_ids_in_the_same_millisecond_increase() -> None:
    factory = _factory()
    ids = [factory.new() for _ in range(50)]
    assert ids == sorted(ids)
    assert len(set(ids)) == 50


def test_a_clock_that_steps_back_keeps_the_order() -> None:
    times = iter([2_000, 1_000, 1_500])
    factory = UlidFactory(now_ms=lambda: next(times), entropy=lambda size: b"\x00" * size)
    first, second, third = factory.new(), factory.new(), factory.new()
    assert first < second < third


def test_random_part_overflow_carries_into_the_timestamp() -> None:
    factory = _factory(entropy=b"\xff" * 10)
    first, second = factory.new(), factory.new()
    assert first < second
    assert ulid_timestamp_ms(second) == ulid_timestamp_ms(first) + 1


def test_ids_are_unique_and_ordered_across_threads() -> None:
    factory = UlidFactory()
    results: list[list[str]] = [[] for _ in range(8)]

    def work(slot: int) -> None:
        results[slot] = [factory.new() for _ in range(500)]

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    everything = [value for chunk in results for value in chunk]
    assert len(set(everything)) == len(everything)
    assert all(chunk == sorted(chunk) for chunk in results)


@settings(max_examples=50, deadline=None)
@given(st.lists(st.integers(min_value=0, max_value=2**47), min_size=2, max_size=40))
def test_text_order_follows_time_order(times: list[int]) -> None:
    ordered = iter(sorted(times))
    factory = UlidFactory(now_ms=lambda: next(ordered), entropy=lambda size: b"\x07" * size)
    ids = [factory.new() for _ in times]
    assert ids == sorted(ids)


@pytest.mark.parametrize(
    "value",
    [
        "01ARZ3NDEKTSV4RRFFQ69G5FAV".lower(),  # lower case is not canonical
        "01ARZ3NDEKTSV4RRFFQ69G5FAU",  # U is not in the alphabet
        "01ARZ3NDEKTSV4RRFFQ69G5FA",  # too short
        "01ARZ3NDEKTSV4RRFFQ69G5FAVV",  # too long
        "81ARZ3NDEKTSV4RRFFQ69G5FAV",  # overflows 128 bits
        "../../etc/passwd",
        "",
        None,
        123,
    ],
)
def test_is_ulid_rejects(value: object) -> None:
    assert not is_ulid(value)


def test_normalize_accepts_lower_case_and_padding() -> None:
    canonical = new_ulid()
    assert normalize_ulid(f"  {canonical.lower()} ") == canonical


def test_normalize_rejects_garbage_with_invalid_argument() -> None:
    with pytest.raises(TctError) as caught:
        normalize_ulid("not-an-id")
    assert caught.value.code == ErrorCode.invalid_argument
