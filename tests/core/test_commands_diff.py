"""``kb.diff`` and ``History.find``: what changed since a point in time."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.clock import FakeClock
from tests.support.scan import (
    base_of,
    build_tree,
    mutate_tree,
    open_client,
    scan_result,
    start,
)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def client(tct_home: Path, clock: FakeClock) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home, clock) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, clock: FakeClock, tmp_path: Path) -> str:
    base = tmp_path / "base"
    build_tree(base, 8)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)  # 2026-12-05
    clock.advance(days=1)
    mutate_tree(base)
    await scan_result(client, kb_id)  # 2026-12-06
    return kb_id


async def test_since_before_everything_lists_all_as_new(client: InProcessClient, kb: str) -> None:
    result = await client.call("kb.diff", {"kb": kb, "since": "2026-01-01"})
    assert len(result["new"]) == 9 and result["missing"] == ["docs/file-6.txt"]
    assert result["modified"] == [] and result["truncated"] is False
    assert result["since"] == "2026-01-01T00:00:00.000Z"


async def test_since_the_second_day_lists_only_that_scans_changes(
    client: InProcessClient, kb: str
) -> None:
    result = await client.call("kb.diff", {"kb": kb, "since": "2026-12-06"})
    assert result["new"] == ["docs/brand-new.txt", "docs/copy-of-1.txt"]
    assert result["modified"] == ["docs/file-4.txt"]
    assert result["missing"] == ["docs/file-6.txt"]
    assert result["moved"] == [  # a rename is a move
        {"from": "docs/file-2.txt", "to": "docs/renamed-2.txt"},
        {"from": "docs/file-0.txt", "to": "notes/file-0.txt"},
    ]


async def test_since_a_scan_id_or_an_event_id_is_the_moment_of_that_event(
    client: InProcessClient, kb: str
) -> None:
    scans = base_of(client, kb).history.query(kinds=["scan"], order="asc").events
    first = scans[0]
    by_event = await client.call("kb.diff", {"kb": kb, "since": first.id})
    by_scan = await client.call("kb.diff", {"kb": kb, "since": str(first.data["scan_id"])})
    assert by_event == by_scan
    assert by_event["new"] == ["docs/brand-new.txt", "docs/copy-of-1.txt"]


async def test_the_limit_truncates_each_list(client: InProcessClient, kb: str) -> None:
    result = await client.call("kb.diff", {"kb": kb, "since": "2026-01-01", "limit": 3})
    assert len(result["new"]) == 3 and result["truncated"] is True


async def test_a_bad_point_is_an_invalid_argument(client: InProcessClient, kb: str) -> None:
    for since in ("yesterday", "01ARZ3NDEKTSV4RRFFQ69G5FAV"):
        with pytest.raises(TctError) as caught:
            await client.call("kb.diff", {"kb": kb, "since": since})
        assert caught.value.code == ErrorCode.invalid_argument


async def test_history_find_returns_the_event_or_none(client: InProcessClient, kb: str) -> None:
    history = base_of(client, kb).history
    event = history.last("scan")
    assert event is not None
    assert history.find(event.id) == event and history.find(event.id.lower()) == event
    assert history.find("01ARZ3NDEKTSV4RRFFQ69G5FAV") is None
