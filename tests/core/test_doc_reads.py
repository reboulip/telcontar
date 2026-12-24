"""``doc.list`` and ``doc.get`` read only the rows they need, and say what reading them all says."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import TctError
from telcontar.core.profiles import load_profile
from telcontar.core.state.db import StateDB
from telcontar.core.state.knowledge import doc_level, merged_field_rows
from telcontar.core.state.status import level
from tests.support.scan import base_of, build_tree, mutate_tree, open_client, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    """A base with a moved, a renamed, a modified, a missing, a copied and a new document, a type on
    a content and a title on a document."""
    root = tmp_path / "base"
    build_tree(root, 8)
    kb_id = await start(client, root)
    await scan_result(client, kb_id, prequalify=True)
    mutate_tree(root)
    await scan_result(client, kb_id, prequalify=True)
    for name, value in (("title", "A title"), ("type", "report"), ("summary", "S")):
        given = {name: {"value": value, "source": "human"}}
        wire = {"kb": kb_id, "doc": "notes/file-1.txt", "fields": given}
        await client.call("doc.set_metadata", wire)
    return kb_id


def every_document(client: InProcessClient, kb: str) -> list[dict[str, Any]]:
    """The listing, computed from the whole tables."""
    base = base_of(client, kb)
    last = base.history.last("scan")
    assert last is not None
    stamps = {r["content_id"]: r for r in base.state.query("SELECT * FROM contents")}
    stored = base.state.field_rows()
    required = load_profile("generic").required_fields()
    listed = []
    for row in base.state.documents_with_state(last.data["scan_id"]):
        content = row["content_id"]
        floor = level(
            doc_producer=row["prequal_producer"],
            content_producer=stamps[content]["prequal_producer"],
        )
        merged = merged_field_rows(
            stored.get(("doc", row["doc_id"]), {}), stored.get(("content", content), {})
        )
        keys = ("doc_id", "path", "state", "content_id", "from")
        shown = {key: row[key] for key in keys}
        found = doc_level(floor, required, merged)
        listed.append({**shown, "duplicate": bool(row["duplicate"]), "level": found})
    return listed


async def paged(client: InProcessClient, kb: str, **filters: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor = None
    while True:
        page = await client.call("doc.list", {"kb": kb, "limit": 2, "cursor": cursor, **filters})
        items += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return items
        assert len(page["items"]) == 2


async def test_pages_hold_what_the_whole_tables_say(client: InProcessClient, kb: str) -> None:
    whole = every_document(client, kb)
    assert {d["state"] for d in whole} >= {"new", "moved", "modified", "missing", "unchanged"}
    assert any(d["duplicate"] for d in whole) and len({d["level"] for d in whole}) == 2
    assert await paged(client, kb) == whole
    for state in ("missing", "moved", "ignored"):
        wanted = [d for d in whole if d["state"] == state]
        assert await paged(client, kb, state=[state]) == wanted
    for name in {d["level"] for d in whole}:
        assert await paged(client, kb, level=name) == [d for d in whole if d["level"] == name]
    docs = [d for d in whole if d["path"].startswith("docs/")]
    assert await paged(client, kb, path_prefix="docs/") == docs
    assert await paged(client, kb, path_prefix="DOCS/") == []
    assert await paged(client, kb, path_prefix="\ud800") == []


async def test_one_document_is_the_same_by_id_by_path_and_in_the_whole(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = every_document(client, kb)
    monkeypatch.setattr(
        StateDB, "documents_with_state", lambda *_: pytest.fail("every document read")
    )
    for doc in whole:
        by_id = await client.call("doc.get", {"kb": kb, "doc": doc["doc_id"].lower()})
        assert {key: by_id[key] for key in doc} == doc
        others = [
            d["path"]
            for d in whole
            if d["content_id"] == doc["content_id"]
            and d["doc_id"] != doc["doc_id"]
            and d["state"] != "missing"
        ]
        assert by_id["same_content"] == sorted(others)
        assert await client.call("doc.get", {"kb": kb, "doc": doc["path"]}) == by_id
    for unknown in ("nope.txt", "\ud800"):
        with pytest.raises(TctError, match="no document"):
            await client.call("doc.get", {"kb": kb, "doc": unknown})
