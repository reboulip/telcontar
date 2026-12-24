"""``doc.list``: the documents with their file-axis state, filtered and paginated."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import commands
from telcontar.core.client import InProcessClient
from telcontar.core.commands.doc import PREQUAL_PRODUCER
from telcontar.core.documents import ContentRepository, DocumentRepository, Prequal
from telcontar.core.errors import ErrorCode, TctError
from tests.support.documents import field
from tests.support.scan import (
    base_of,
    build_tree,
    by_path,
    listing,
    mutate_tree,
    open_client,
    scan_result,
    start,
    state_counts,
)

ITEM_KEYS = {"doc_id", "path", "state", "duplicate", "content_id", "from", "level"}


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    """A base with ten documents in every state but ignored, after two scans."""
    base = tmp_path / "base"
    build_tree(base, 8)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    mutate_tree(base)
    await scan_result(client, kb_id)
    return kb_id


async def page(client: InProcessClient, kb: str, **params: Any) -> dict[str, Any]:
    return await client.call("doc.list", {"kb": kb, **params})


def test_doc_list_is_a_read_command_with_a_paged_result() -> None:
    commands.discover()
    command = commands.get("doc.list")
    assert command is not None and command.read_only and not command.task_capable
    assert command.summary
    assert {"cursor", "limit", "state", "level", "path_prefix"} == set(command.params.model_fields)


async def test_an_item_has_exactly_the_documented_keys(client: InProcessClient, kb: str) -> None:
    result = await page(client, kb)
    assert set(result) == {"items", "next_cursor"} and result["next_cursor"] is None
    assert len(result["items"]) == 10
    for item in result["items"]:
        assert set(item) == ITEM_KEYS
        assert item["content_id"].startswith("sha256:") and len(item["doc_id"]) == 26
    items = by_path(result["items"])
    assert items["notes/file-0.txt"]["from"] == "docs/file-0.txt"
    assert all(i["from"] is None for p, i in items.items() if i["state"] != "moved")
    assert items["docs/copy-of-1.txt"]["duplicate"] is True


async def test_the_listing_is_in_doc_id_order(client: InProcessClient, kb: str) -> None:
    ids = [item["doc_id"] for item in (await page(client, kb))["items"]]
    assert ids == sorted(ids)


async def test_a_base_that_was_never_scanned_lists_nothing(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "empty"
    build_tree(base, 2)
    other = await start(client, base)
    assert await page(client, other) == {"items": [], "next_cursor": None}


async def test_the_state_filter_takes_one_or_several_states(
    client: InProcessClient, kb: str
) -> None:
    moved = await page(client, kb, state=["moved"])
    assert {i["path"] for i in moved["items"]} == {"notes/file-0.txt", "docs/renamed-2.txt"}
    both = await page(client, kb, state=["new", "missing"])
    assert state_counts(both["items"]) == {"new": 2, "missing": 1}
    assert len((await page(client, kb, state=[]))["items"]) == 10  # no state named: all of them
    assert (await page(client, kb, state=["ignored"]))["items"] == []


async def test_an_unknown_state_is_an_invalid_argument(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await page(client, kb, state=["lost"])
    assert caught.value.code == ErrorCode.invalid_argument


async def test_path_prefix_is_a_plain_prefix_of_the_stored_path(
    client: InProcessClient, kb: str
) -> None:
    got = await page(client, kb, path_prefix="notes/")
    assert {i["path"] for i in got["items"]} == {
        "notes/file-0.txt",
        "notes/file-1.txt",
        "notes/file-3.txt",
        "notes/file-5.txt",
        "notes/file-7.txt",
    }
    assert (await page(client, kb, path_prefix="Notes/"))["items"] == []  # case counts
    assert len((await page(client, kb, path_prefix=""))["items"]) == 10
    both = await page(client, kb, path_prefix="docs/", state=["missing", "modified"])
    assert {i["path"] for i in both["items"]} == {"docs/file-4.txt", "docs/file-6.txt"}


async def test_pages_follow_the_cursor_until_the_end(client: InProcessClient, kb: str) -> None:
    everything = (await page(client, kb))["items"]
    seen: list[dict[str, Any]] = []
    cursor = None
    pages = 0
    while True:
        result = await page(client, kb, limit=3, cursor=cursor)
        pages += 1
        assert len(result["items"]) <= 3
        seen += result["items"]
        cursor = result["next_cursor"]
        if cursor is None:
            break
        assert cursor == result["items"][-1]["doc_id"]
    assert seen == everything and pages == 4  # 3 + 3 + 3 + 1


async def test_a_page_that_ends_exactly_at_the_last_item_has_no_next_cursor(
    client: InProcessClient, kb: str
) -> None:
    result = await page(client, kb, limit=10)
    assert len(result["items"]) == 10 and result["next_cursor"] is None
    result = await page(client, kb, limit=9)
    assert len(result["items"]) == 9 and result["next_cursor"] == result["items"][-1]["doc_id"]
    last = await page(client, kb, limit=9, cursor=result["next_cursor"])
    assert len(last["items"]) == 1 and last["next_cursor"] is None
    assert (await page(client, kb, cursor="9" * 26))["items"] == []  # past the end


async def test_filters_apply_before_paging(client: InProcessClient, kb: str) -> None:
    first = await page(client, kb, state=["unchanged"], limit=3)
    assert len(first["items"]) == 3 and first["next_cursor"] == first["items"][-1]["doc_id"]
    second = await page(client, kb, state=["unchanged"], limit=3, cursor=first["next_cursor"])
    assert len(second["items"]) == 1 and second["next_cursor"] is None  # 4 unchanged documents
    got = [*first["items"], *second["items"]]
    assert {i["state"] for i in got} == {"unchanged"}


@pytest.mark.parametrize("limit", [0, 501, -1])
async def test_the_limit_is_bounded(client: InProcessClient, kb: str, limit: int) -> None:
    with pytest.raises(TctError) as caught:
        await page(client, kb, limit=limit)
    assert caught.value.code == ErrorCode.invalid_argument
    assert len((await page(client, kb, limit=500))["items"]) == 10
    assert len((await page(client, kb, limit=1))["items"]) == 1


async def test_unknown_parameters_are_refused(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await page(client, kb, sort="path")
    assert caught.value.code == ErrorCode.invalid_argument


async def test_states_follow_the_latest_completed_scan(client: InProcessClient, kb: str) -> None:
    before = state_counts((await page(client, kb))["items"])
    assert before["moved"] == 2 and before["new"] == 2
    await scan_result(client, kb)  # nothing changed since: the changes of the last scan are history
    after = state_counts((await page(client, kb))["items"])
    assert after == {"unchanged": 9, "missing": 1}


async def test_the_counts_of_a_scan_are_the_counts_of_the_listing(
    client: InProcessClient, kb: str
) -> None:
    result = await scan_result(client, kb)
    items = await listing(client, kb)
    assert result["counts"]["duplicate"] == sum(1 for i in items if i["duplicate"])
    counts = state_counts(items)
    assert all(result["counts"][state] == counts[state] for state in counts)


# -- level ----------------------------------------------------------------------------------------


async def stamp(
    client: InProcessClient, kb: str, path: str, *, document: bool, content: bool
) -> None:
    handle = base_of(client, kb)
    row = handle.state.query("SELECT doc_id, content_id FROM documents WHERE path = ?", (path,))[0]
    mark = Prequal(producer=PREQUAL_PRODUCER, at="2026-12-05T09:00:00.000Z")
    with handle.records.batch():
        if document:
            DocumentRepository(handle.records, clock=handle.clock).set_prequal(row["doc_id"], mark)
        if content:
            ContentRepository(handle.records, clock=handle.clock).set_prequal(
                row["content_id"], mark
            )
    handle.state.catch_up()


async def test_every_document_is_level_zero_until_it_is_prequalified(
    client: InProcessClient, kb: str
) -> None:
    assert {i["level"] for i in (await page(client, kb))["items"]} == {"L0"}
    assert len((await page(client, kb, level="L0"))["items"]) == 10
    assert (await page(client, kb, level="L1"))["items"] == []


async def test_a_document_is_level_one_when_both_its_records_carry_the_stamp(
    client: InProcessClient, kb: str
) -> None:
    await stamp(client, kb, "docs/file-4.txt", document=True, content=True)
    await stamp(client, kb, "notes/file-3.txt", document=True, content=False)
    await stamp(client, kb, "notes/file-5.txt", document=False, content=True)
    levels = {i["path"]: i["level"] for i in (await page(client, kb))["items"]}
    assert levels["docs/file-4.txt"] == "L1"
    assert levels["notes/file-3.txt"] == "L0" and levels["notes/file-5.txt"] == "L0"
    assert [i["path"] for i in (await page(client, kb, level="L1"))["items"]] == ["docs/file-4.txt"]
    assert len((await page(client, kb, level="L0"))["items"]) == 9
    both = await page(client, kb, level="L1", state=["modified"])
    assert [i["path"] for i in both["items"]] == ["docs/file-4.txt"]
    assert (await page(client, kb, level="L1", state=["new"]))["items"] == []


async def test_any_other_level_is_an_invalid_argument(client: InProcessClient, kb: str) -> None:
    for level in ("L5", "l0", "", "all"):
        with pytest.raises(TctError) as caught:
            await page(client, kb, level=level)
        assert caught.value.code == ErrorCode.invalid_argument


# -- read-only ------------------------------------------------------------------------------------


async def test_a_read_only_base_can_be_listed(
    client: InProcessClient, kb: str, tct_home: Path, tmp_path: Path
) -> None:
    async with open_client(tct_home) as reader:
        opened = await reader.open_kb(tmp_path / "base")
        assert opened["read_only"] is True  # the first client holds the writer lock
        listed = await page(reader, kb)
        assert listed == await page(client, kb)


async def put_fields(client: InProcessClient, kb: str, path: str, source: str) -> None:
    """Give the document at ``path`` every required field of the ``generic`` profile."""
    handle = base_of(client, kb)
    row = handle.state.query("SELECT content_id FROM documents WHERE path = ?", (path,))[0]
    contents = ContentRepository(handle.records, clock=handle.clock)
    with handle.records.batch():
        for name in ("title", "type", "summary"):
            contents.set_field(
                row["content_id"],
                name,
                field("x", source, content=row["content_id"], profile_version=1),
            )
    handle.state.catch_up()


async def test_the_level_rises_with_the_sources_of_the_required_fields(
    client: InProcessClient, kb: str
) -> None:
    await stamp(client, kb, "docs/file-4.txt", document=True, content=True)
    await put_fields(client, kb, "docs/file-4.txt", "excerpt")
    await put_fields(client, kb, "notes/file-3.txt", "human")  # no stamp: the floor is L0
    levels = {i["path"]: i["level"] for i in (await page(client, kb))["items"]}
    assert levels["docs/file-4.txt"] == "L2" and levels["notes/file-3.txt"] == "L4"
    assert [i["path"] for i in (await page(client, kb, level="L4"))["items"]] == [
        "notes/file-3.txt"
    ]
    shown = await client.call("doc.get", {"kb": kb, "doc": "docs/file-4.txt"})
    assert shown["level"] == "L2"
