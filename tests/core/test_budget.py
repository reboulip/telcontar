"""Budget: estimates, the per-run cap and the ledger (MEC-12)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from telcontar.core import budget
from telcontar.core.budget import LedgerEntry, Price, check_cap, estimate, price_for, record, spent
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
def prices(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        budget,
        "PRICES",
        {
            "gpt-5": Price(input_per_m=1.0, output_per_m=10.0),
            "gpt-5-mini": Price(input_per_m=0.1, output_per_m=1.0),
        },
    )


def test_the_estimate_adds_input_and_output_tokens_and_prices_them(prices: None) -> None:
    result = estimate([1000, 500], items=2, model="gpt-5", passes=2)
    assert (result.input_tokens, result.output_tokens) == (3000, 800)
    assert result.total_tokens == 3800 and result.items == 2 and result.passes == 2
    assert result.price_usd == pytest.approx((3000 * 1.0 + 800 * 10.0) / 1_000_000)


def test_the_longest_prefix_wins_and_an_unknown_model_has_no_price(prices: None) -> None:
    assert price_for("GPT-5-mini-2026") == Price(input_per_m=0.1, output_per_m=1.0)
    assert price_for("gpt-5.1") == Price(input_per_m=1.0, output_per_m=10.0)
    assert price_for("other") is None and price_for(None) is None
    unknown = estimate([100], items=1, model="other")
    assert unknown.price_usd is None and unknown.total_tokens == 500  # tokens only, never 0 dollars


def test_no_price_is_bundled_until_one_is_verified() -> None:
    assert budget.PRICES == {} and budget.AS_OF


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    put(base, "a.txt", "text")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def test_a_cap_of_zero_is_no_cap(client: InProcessClient, kb: str) -> None:
    handle = base_of(client, kb)
    assert handle.settings.cap_tokens == 0
    assert check_cap(handle, estimate([10**9], items=1)) is False


async def test_the_cap_is_checked_against_this_run_only(client: InProcessClient, kb: str) -> None:
    handle = base_of(client, kb)
    handle.settings = replace(handle.settings, cap_tokens=1000, warn_ratio=0.8)
    record(
        handle,
        handle_lock(client, kb),
        [LedgerEntry(operation="analyze", producer="p", tokens=10**6)],
    )
    assert check_cap(handle, estimate([100], items=1)) is False  # 500 tokens: under the warning
    assert check_cap(handle, estimate([450], items=1)) is True  # 850: near the cap
    with pytest.raises(TctError) as caught:
        check_cap(handle, estimate([700], items=1))  # 1,100 tokens
    assert caught.value.code == ErrorCode.budget_exceeded
    assert (
        caught.value.data["cap_tokens"] == 1000
        and caught.value.data["estimate"]["total_tokens"] == 1100
    )


def handle_lock(client: InProcessClient, kb: str) -> object:
    return client.engine.kb_lock(base_of(client, kb).kb_id)


async def test_the_ledger_sums_what_was_recorded(client: InProcessClient, kb: str) -> None:
    handle = base_of(client, kb)
    assert spent(handle).entries == 0 and spent(handle).price_usd is None
    lock = handle_lock(client, kb)
    record(
        handle,
        lock,
        [
            LedgerEntry(
                operation="analyze", producer="m / s@1", tokens=300, model="gpt-5", price_usd=0.5
            ),
            LedgerEntry(operation="analyze", producer="m / s@1", tokens=200),
        ],
    )
    total = spent(handle)
    assert (total.tokens, total.entries, total.price_usd) == (500, 2, 0.5)
    assert spent(handle, since="9999-01-01").entries == 0
    read_only = SimpleNamespace(read_only=True, clock=handle.clock, state=handle.state)
    record(read_only, lock, [LedgerEntry(operation="analyze", producer="p", tokens=1)])
    assert spent(handle).entries == 2  # a read-only base writes nothing


def test_cost_is_the_unrounded_price_of_the_tokens() -> None:
    price = Price(input_per_m=1.0, output_per_m=10.0)
    assert budget.cost(price, 3000, 800) == pytest.approx(0.011) and budget.cost(price, 0, 0) == 0
