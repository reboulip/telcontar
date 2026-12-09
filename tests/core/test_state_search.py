"""``search``: the full-text index over field values, fragments and notes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.state import search as index
from tests.support.plans import doc_id
from tests.support.scan import base_of, open_client, put, scan_result, start

SUMMARY = {
    "value": "Quarterly reconciliation of the supplier ledger",
    "source": "fulltext",
    "confidence": 0.9,
    "producer": "m / s@1",
}


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    put(base, "notes/plan.txt", "The zebra migration plan covers the autumn schedule. " * 4)
    put(base, "notes/other.txt", "Nothing about animals here, only invoices and accounting. " * 4)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def find(client: InProcessClient, kb: str, query: str, actor: str = "mcp:test") -> Any:
    return await client.engine.call("kb.search", {"kb": kb, "query": query}, actor=actor)


async def test_a_text_is_found_after_it_was_read_and_the_hit_has_no_text(
    client: InProcessClient, kb: str
) -> None:
    assert (await find(client, kb, "zebra"))["hits"] == []  # never fragmented: not indexed yet
    read = await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    (hit,) = (await find(client, kb, "zebra"))["hits"]
    assert hit["kind"] == "fragment" and hit["path"] == "notes/plan.txt"
    assert hit["fragment_id"] == read["fragments"][0]["fragment_id"] and hit["locator"] == "block=1"
    assert hit["snippet"] is None and hit["doc_id"] == read["doc_id"]


async def test_a_field_value_is_found_with_a_snippet_and_follows_its_changes(
    client: InProcessClient, kb: str
) -> None:
    d = await doc_id(client, kb, "notes/other.txt")
    write = {"kb": kb, "doc": d, "fields": {"summary": SUMMARY}}
    await client.engine.call("doc.set_metadata", write, actor="mcp:test")
    (hit,) = (await find(client, kb, "reconciliation ledger"))["hits"]
    assert (
        hit["kind"] == "content"
        and hit["locator"] == "summary"
        and hit["path"] == "notes/other.txt"
    )
    assert "reconciliation" in hit["snippet"]
    new = {**SUMMARY, "value": "Annual audit of travel costs"}
    await client.engine.call(
        "doc.set_metadata", {**write, "fields": {"summary": new}}, actor="mcp:test"
    )
    assert (await find(client, kb, "reconciliation"))["hits"] == []
    assert len((await find(client, kb, "audit"))["hits"]) == 1


async def test_every_word_must_match_and_accents_and_case_are_ignored(
    client: InProcessClient, kb: str
) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    assert len((await find(client, kb, "ZEBRA autumn"))["hits"]) == 1
    assert (await find(client, kb, "zebra winter"))["hits"] == []
    assert (
        len((await find(client, kb, 'zébra "autumn" AND OR NEAR'))["hits"]) == 0
    )  # operators are words
    assert len((await find(client, kb, 'zebra" autumn'))["hits"]) == 1  # a stray quote is dropped


async def test_a_query_without_a_word_is_refused(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await find(client, kb, "*** ---")
    assert caught.value.code == ErrorCode.invalid_argument


async def test_notes_and_the_memory_are_found_and_follow_their_files(
    client: InProcessClient, kb: str
) -> None:
    root = base_of(client, kb).root
    await client.call(
        "note.save", {"kb": kb, "kind": "note", "text": "Call the narwhal supplier", "name": "n1"}
    )
    await client.call(
        "note.save", {"kb": kb, "kind": "memory", "text": "Always keep the walrus files"}
    )
    (note,) = (await find(client, kb, "narwhal"))["hits"]
    assert note["kind"] == "note" and note["path"] == ".tct/notes/n1.md" and note["doc_id"] is None
    assert "narwhal" in note["snippet"]
    assert [h["path"] for h in (await find(client, kb, "walrus"))["hits"]] == [".tct/memory.md"]
    state, tct = base_of(client, kb).state, base_of(client, kb).layout.tct
    assert not index.notes_changed(state, tct)  # a search with no change needs no write lock
    (root / ".tct/notes/n1.md").write_text("Call the dolphin supplier", encoding="utf-8")
    assert index.notes_changed(state, tct)
    assert (await find(client, kb, "narwhal"))["hits"] == []
    assert len((await find(client, kb, "dolphin"))["hits"]) == 1
    (root / ".tct/notes/n1.md").unlink()
    assert (await find(client, kb, "dolphin"))["hits"] == []


async def test_a_note_that_is_a_symlink_or_too_big_is_not_indexed(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    root = base_of(client, kb).root
    notes = root / ".tct/notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "big.md").write_text("pelican " + "x" * index.MAX_NOTE_BYTES, encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("pelican outside", encoding="utf-8")
    try:
        (notes / "link.md").symlink_to(outside)
    except OSError:
        pytest.skip("no symlinks on this system")
    assert (await find(client, kb, "pelican"))["hits"] == []


async def test_a_missing_document_has_no_hits(client: InProcessClient, kb: str) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    (base_of(client, kb).root / "notes/plan.txt").unlink()
    await scan_result(client, kb)
    assert (await find(client, kb, "zebra"))["hits"] == []


async def test_a_rebuild_refills_the_index(client: InProcessClient, kb: str) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    d = await doc_id(client, kb, "notes/other.txt")
    await client.engine.call(
        "doc.set_metadata", {"kb": kb, "doc": d, "fields": {"summary": SUMMARY}}, actor="mcp:test"
    )
    await client.call(
        "note.save", {"kb": kb, "kind": "note", "text": "a narwhal note", "name": "n"}
    )
    before = await find(client, kb, "zebra")
    await client.call("kb.rebuild", {"kb": kb})
    assert (await find(client, kb, "zebra"))["hits"] == before["hits"]
    assert len((await find(client, kb, "reconciliation"))["hits"]) == 1
    assert len((await find(client, kb, "narwhal"))["hits"]) == 1


async def test_local_only_mode_leaves_the_snippets_out_for_a_runtime(
    client: InProcessClient, kb: str
) -> None:
    from telcontar.core.userconfig import UserConfig

    d = await doc_id(client, kb, "notes/other.txt")
    await client.engine.call(
        "doc.set_metadata", {"kb": kb, "doc": d, "fields": {"summary": SUMMARY}}, actor="mcp:test"
    )
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    (hit,) = (await find(client, kb, "reconciliation"))["hits"]
    assert hit["snippet"] is None
    (local,) = (await find(client, kb, "reconciliation", actor="cli"))["hits"]
    assert "reconciliation" in local["snippet"]


async def test_a_second_read_of_an_unchanged_text_does_not_touch_the_index(
    client: InProcessClient, kb: str
) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    state = base_of(client, kb).state
    rows = [tuple(r) for r in state.query("SELECT rowid, kind, ref FROM search_fts")]
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    assert [tuple(r) for r in state.query("SELECT rowid, kind, ref FROM search_fts")] == rows
