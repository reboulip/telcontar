"""The index follows what changed: the same rows as a full rebuild, for the cost of the change."""

from __future__ import annotations

import statistics
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.extraction import fragments
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.db import StateDB
from tests.support.prequal import ooxml_bytes, write
from tests.support.scan import base_of, open_client, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


def index_of(base: KnowledgeBase) -> dict[str, Any]:
    """The projection and the full-text rows, without the row numbers."""
    rows = base.state.query("SELECT rowid, kind, ref, locator, text FROM search_fts")
    numbered = {tuple(r) for r in base.state.query("SELECT row, kind, ref FROM search_row")}
    assert numbered == {(r["rowid"], r["kind"], r["ref"]) for r in rows}
    return {**base.state.dump_projection(), "fts": sorted(tuple(r)[1:] for r in rows)}


async def test_an_index_kept_up_equals_a_rebuilt_one(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "base"
    write(root / "a.txt", b"the first text")
    write(root / "copy/a.txt", b"the first text")
    write(root / "b.docx", ooxml_bytes("docx", title="A title", author="Ada"))
    write(root / "broken.docx", ooxml_bytes("docx")[:60])
    kb = await start(client, root)
    await scan_result(client, kb, prequalify=True)
    base = base_of(client, kb)
    for doc in ("a.txt", "b.docx", "broken.docx"):
        try:
            await client.call("doc.text", {"kb": kb, "doc": doc})
        except Exception:
            assert doc == "broken.docx"
    failed = base.state.query("SELECT failed_reason FROM contents WHERE failed_reason IS NOT NULL")
    assert [r["failed_reason"] for r in failed] == ["corrupt"]  # known without another scan
    await client.call(
        "doc.set_metadata",
        {"kb": kb, "doc": "a.txt", "fields": {"title": {"value": "New", "source": "human"}}},
    )
    write(root / "a.txt", b"the second text, after an edit")
    await scan_result(client, kb, prequalify=True)
    await client.call("doc.text", {"kb": kb, "doc": "a.txt"})
    note = {"kb": kb, "kind": "memory", "text": "a standing instruction"}
    await client.call("note.save", note)
    await client.call("kb.search", {"kb": kb, "query": "instruction"})  # indexes the notes
    kept_up = index_of(base)
    assert "note" in {row[0] for row in kept_up["fts"]}
    assert len(kept_up["fts"]) >= 5
    await client.call("kb.rebuild", {"kb": kb})
    assert index_of(base) == kept_up


async def test_reading_a_document_replays_the_one_file_it_wrote(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "base"
    for number in range(20):
        write(root / f"{number}.txt", f"text number {number}".encode())
    kb = await start(client, root)
    await scan_result(client, kb, prequalify=True)
    replayed: list[str] = []
    real = StateDB._replay_shard

    def spy(self: StateDB, conn: Any, rel: str) -> None:
        replayed.append(rel)
        real(self, conn, rel)

    monkeypatch.setattr(StateDB, "_replay_shard", spy)
    monkeypatch.setattr(StateDB, "_refresh_ignored", lambda *_: pytest.fail("every document read"))
    monkeypatch.setattr(fragments, "FRAGMENTER", "newer")  # the scan wrote them: write them again
    await client.call("doc.text", {"kb": kb, "doc": "3.txt"})
    assert len(replayed) == 1 and replayed[0].startswith("fragments/")


@pytest.mark.slow
async def test_ten_thousand_documents_stay_inside_the_time_budget(
    client: InProcessClient, tmp_path: Path
) -> None:
    # Measured on 2 cores: scan 79 s with the texts indexed, rebuild 9 s (it was far more when each step read the whole
    # base). The budgets leave room for a slower machine, not for a cost that grows with the base.
    root = tmp_path / "base"

    def fill(numbers: range) -> None:
        for number in numbers:
            write(root / f"{number % 100}/note {number}.txt", f"text number {number}".encode())

    async def reads() -> dict[str, float]:
        """Milliseconds of one reading and of one page of the list (the median of 15)."""
        calls = {
            "doc.text": lambda n: {"kb": kb, "doc": f"{n}/note {n}.txt"},
            "doc.get": lambda n: {"kb": kb, "doc": f"{n}/note {n}.txt"},
            "doc.list": lambda _: {"kb": kb, "limit": 50},
        }
        found = {}
        for method, params in calls.items():
            times = []
            for number in range(16):  # the first one warms the caches
                began = time.perf_counter()
                await client.call(method, params(number))
                times.append(time.perf_counter() - began)
            found[method] = 1000 * statistics.median(times[1:])
        return found

    fill(range(2_000))
    kb = await start(client, root)
    await scan_result(client, kb, prequalify=True)
    small = await reads()
    fill(range(2_000, 10_000))
    spent = []
    for step in (
        lambda: scan_result(client, kb, 240, prequalify=True),
        lambda: client.call("kb.rebuild", {"kb": kb}),
    ):
        started = time.perf_counter()
        await step()
        spent.append(time.perf_counter() - started)
    assert spent[0] < 120 and spent[1] < 30, spent
    large = await reads()
    print(small, large, spent)
    # one document or one page costs the same in a base five times larger
    assert all(large[method] < 2 * small[method] + 5 for method in small), (small, large)
