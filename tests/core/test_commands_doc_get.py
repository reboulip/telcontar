"""``doc.get``: one document with its state, records and provenance."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.scan import build_tree, listing, mutate_tree, open_client, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    build_tree(base, 8)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    mutate_tree(base)
    await scan_result(client, kb_id)
    return kb_id


async def test_get_by_path_and_by_id_give_the_same_document(
    client: InProcessClient, kb: str
) -> None:
    by_path = await client.call("doc.get", {"kb": kb, "doc": "docs/brand-new.txt"})
    assert by_path["state"] == "new" and by_path["path"] == "docs/brand-new.txt"
    by_id = await client.call("doc.get", {"kb": kb, "doc": by_path["doc_id"].lower()})
    assert by_id == by_path


async def test_a_moved_document_shows_where_it_came_from_and_its_locations(
    client: InProcessClient, kb: str
) -> None:
    moved = await client.call("doc.get", {"kb": kb, "doc": "notes/file-0.txt"})
    assert moved["state"] == "moved" and moved["from"] == "docs/file-0.txt"
    assert [place["path"] for place in moved["locations"]][-2:] == [
        "docs/file-0.txt",
        "notes/file-0.txt",
    ]


async def test_a_modified_document_keeps_its_earlier_content(
    client: InProcessClient, kb: str
) -> None:
    modified = await client.call("doc.get", {"kb": kb, "doc": "docs/file-4.txt"})
    assert modified["state"] == "modified"
    assert len(modified["versions"]) == 1
    assert modified["versions"][0]["content_id"] != modified["content_id"]


async def test_a_copy_lists_the_other_paths_with_the_same_content(
    client: InProcessClient, kb: str
) -> None:
    copy = await client.call("doc.get", {"kb": kb, "doc": "docs/copy-of-1.txt"})
    assert copy["duplicate"] is True and copy["same_content"] == ["notes/file-1.txt"]
    assert copy["size"] > 0 and copy["markers"] == {
        "excluded": False,
        "quarantined": False,
        "trashed": False,
        "failed": None,
    }


async def test_a_missing_document_is_found_by_its_path(client: InProcessClient, kb: str) -> None:
    gone = await client.call("doc.get", {"kb": kb, "doc": "docs/file-6.txt"})
    assert gone["state"] == "missing" and gone["missing"] is not None


async def test_every_listed_document_can_be_fetched(client: InProcessClient, kb: str) -> None:
    for item in await listing(client, kb):
        assert (await client.call("doc.get", {"kb": kb, "doc": item["doc_id"]}))["path"] == item[
            "path"
        ]


async def test_an_unknown_document_is_an_invalid_argument(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("doc.get", {"kb": kb, "doc": "nope.txt"})
    assert caught.value.code == ErrorCode.invalid_argument
