"""Token budget (MEC-12): an estimate before bulk work, a per-run cap, and a ledger for reports.

Pure and light: pydantic and the standard library only, so the MCP server imports it without cost.

* ``estimate`` turns fragment token counts into an ``Estimate``. Input tokens are the sum of the
  fragments times ``passes``; output tokens are ``OUTPUT_TOKENS_PER_ITEM`` for each item (a document
  or a batch entry). The price comes from ``PRICES`` by longest model-name prefix. A model with no
  entry has no price: the estimate then says so (``price_usd`` is ``None``, never 0).
* ``check_cap`` compares **one run's estimate** with ``cap_tokens`` of the base's ``kb.toml``
  (``0`` means no cap). It never reads the ledger: the cap limits what one call may start.
* ``record`` and ``spent`` keep and sum the ``ledger`` table. It is a report, not a limit.

``PRICES`` is empty on purpose: a price is a fact somebody must verify at its date (``AS_OF``), and
none is bundled that has not been. Add ``"model-prefix": Price(input_per_m=..., output_per_m=...)``
(US dollars per million tokens) once checked, and update ``AS_OF``.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractContextManager
from typing import Any

from pydantic import BaseModel

from telcontar.core.clock import now_iso
from telcontar.core.errors import ErrorCode, TctError

OUTPUT_TOKENS_PER_ITEM = 400
AS_OF = "2026-12-09"


class Price(BaseModel):
    input_per_m: float
    output_per_m: float


PRICES: dict[str, Price] = {}


def cost(price: Price, input_tokens: int, output_tokens: int) -> float:
    """What these tokens cost at ``price``, in USD, unrounded (each caller rounds to show it)."""
    return (input_tokens * price.input_per_m + output_tokens * price.output_per_m) / 1_000_000


def price_for(model: str | None) -> Price | None:
    """The price of ``model``: the entry with the longest key that is a prefix of its name."""
    if not model:
        return None
    name = model.lower()
    keys = [key for key in PRICES if name.startswith(key.lower())]
    return PRICES[max(keys, key=len)] if keys else None


class Estimate(BaseModel):
    items: int
    passes: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    model: str | None
    price_usd: float | None
    """``None`` when no price is known for ``model`` (tokens only)."""
    as_of: str


def estimate(
    fragment_tokens: Iterable[int], items: int, model: str | None = None, passes: int = 1
) -> Estimate:
    """The cost of reading these fragments ``passes`` times and answering for ``items`` items."""
    input_tokens = sum(fragment_tokens) * passes
    output_tokens = items * OUTPUT_TOKENS_PER_ITEM
    price = price_for(model)
    usd = None if price is None else round(cost(price, input_tokens, output_tokens), 6)
    return Estimate(
        items=items,
        passes=passes,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        model=model,
        price_usd=usd,
        as_of=AS_OF,
    )


RUNTIME_OVERHEAD_TOKENS = 3500
"""What each request of the embedded runtime sends besides the document and the reference: its skill,
the server's instructions and the tool schemas (about 3 450 tokens at L2, 2026-12-24)."""
REFERENCE_TOKENS = 500
"""The profile (or the categories) each request sends too, when its real length is not known yet (260 to 550
with the shipped profiles, 2026-12-24)."""
RUNTIME_REQUESTS = {"L2": 3, "L3": 8, "P2": 3, "P3": 3}
"""Requests per document: read it, write, answer. At L3 it also queries and records the graph."""


def runtime_tokens(estimate: Estimate, depth: str, reference_tokens: int = REFERENCE_TOKENS) -> int:
    """What the embedded runtime spends on a worklist, one run per document: every request after
    the read sends the document again, and every request sends the overhead and the
    reference (``driver.reference``).

    shortcut: a fixed overhead and request count per depth, measured on the shipped skills; count
    the real requests of past runs if the shown figure drifts from what runs spend."""
    requests = RUNTIME_REQUESTS.get(depth, RUNTIME_REQUESTS["L3"])
    return (
        (requests - 1) * estimate.input_tokens
        + requests * estimate.items * (RUNTIME_OVERHEAD_TOKENS + reference_tokens)
        + estimate.output_tokens
    )


def check_cap(kb: Any, estimate: Estimate) -> bool:
    """Refuse a run that would pass the cap of the base; say whether it is near it.

    Raise ``budget_exceeded`` when ``estimate.total_tokens`` is above ``cap_tokens`` (``0`` means
    no cap). Return ``True`` when the run reaches ``warn_ratio`` of the cap, so a caller can warn.
    """
    cap = kb.settings.cap_tokens
    if cap <= 0:
        return False
    if estimate.total_tokens > cap:
        raise TctError(
            ErrorCode.budget_exceeded,
            f"this run would use about {estimate.total_tokens} tokens; the cap is {cap}",
            "Analyse fewer documents, or raise [budget] cap_tokens in .tct/kb.toml.",
            {"estimate": estimate.model_dump(), "cap_tokens": cap},
        )
    return estimate.total_tokens >= kb.settings.warn_ratio * cap


class LedgerEntry(BaseModel):
    operation: str
    producer: str
    tokens: int
    doc_id: str | None = None
    content_id: str | None = None
    model: str | None = None
    price_usd: float | None = None


def record(kb: Any, lock: AbstractContextManager[Any], entries: list[LedgerEntry]) -> None:
    """Append entries to the ledger (nothing on a read-only base)."""
    if kb.read_only or not entries:
        return
    at = now_iso(kb.clock)
    with lock, kb.state.transaction() as conn:
        conn.executemany(
            "INSERT INTO ledger(at, operation, doc_id, content_id, producer, model, tokens, "
            "price_usd) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    at,
                    e.operation,
                    e.doc_id,
                    e.content_id,
                    e.producer,
                    e.model,
                    e.tokens,
                    e.price_usd,
                )
                for e in entries
            ],
        )


class Spent(BaseModel):
    tokens: int
    price_usd: float | None
    """Sum of the priced entries; ``None`` when none had a price."""
    entries: int


def spent(kb: Any, since: str | None = None) -> Spent:
    """What the ledger holds, optionally from an ISO time on. For reports only."""
    row = kb.state.query(
        "SELECT COALESCE(SUM(tokens), 0) AS tokens, SUM(price_usd) AS price, COUNT(*) AS n "
        "FROM ledger WHERE (? IS NULL OR at >= ?)",
        (since, since),
    )[0]
    return Spent(tokens=row["tokens"], price_usd=row["price"], entries=row["n"])
