"""``kb.duplicates``: groups of identical files and the copy to keep in each."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from tests.support.scan import LONG_AGO, build_tree, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def groups_of(client: InProcessClient, base: Path) -> list[dict]:
    kb = await start(client, base)
    await scan_result(client, kb)
    return (await client.call("kb.duplicates", {"kb": kb}))["groups"]


async def test_no_duplicates_gives_no_group(client: InProcessClient, tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    assert await groups_of(client, base) == []


async def test_the_canonical_copy_is_in_the_most_populated_folder(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)  # docs/ has 2 files, notes/ has 2
    put(base, "docs/extra-a.txt", "a")
    put(base, "docs/extra-b.txt", "b")  # docs/ now holds 4
    put(base, "docs/same.txt", "twin")  # docs/ holds 5
    put(base, "notes/same.txt", "twin")  # notes/ holds 3
    found = await groups_of(client, base)
    assert len(found) == 1
    assert found[0]["canonical"]["path"] == "docs/same.txt"
    assert [c["path"] for c in found[0]["copies"]] == ["notes/same.txt"]
    assert found[0]["paths"] == ["docs/same.txt", "notes/same.txt"]


async def test_ties_go_to_the_oldest_then_the_shortest_path(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    put(base, "a/new.txt", "twin", mtime=LONG_AGO + 500)
    put(base, "b/old.txt", "twin", mtime=LONG_AGO)
    put(base, "c/older-but-long-name.txt", "other", mtime=LONG_AGO)
    put(base, "d/x.txt", "other", mtime=LONG_AGO)
    found = {g["paths"][0]: g for g in await groups_of(client, base)}
    assert found["a/new.txt"]["canonical"]["path"] == "b/old.txt"  # oldest
    assert found["c/older-but-long-name.txt"]["canonical"]["path"] == "d/x.txt"  # shorter path


async def test_a_trashed_copy_is_no_longer_a_duplicate(
    client: InProcessClient, tmp_path: Path
) -> None:
    from tests.support.plans import approved_and_applied

    base = tmp_path / "base"
    build_tree(base, 2)
    put(base, "docs/copy.txt", "content of file 1")
    kb = await start(client, base)
    await scan_result(client, kb)
    group = (await client.call("kb.duplicates", {"kb": kb}))["groups"][0]
    await approved_and_applied(
        client, kb, [{"op": "trash", "doc": group["copies"][0]["doc_id"], "reason": "dup"}]
    )
    assert (await client.call("kb.duplicates", {"kb": kb}))["groups"] == []


async def test_a_copy_the_user_set_aside_is_never_the_one_to_keep(
    client: InProcessClient, tmp_path: Path
) -> None:
    from tests.support.plans import doc_id

    base = tmp_path / "base"
    build_tree(base, 4)
    put(base, "docs/same.txt", "twin")  # docs/ is the fuller folder: it would win otherwise
    put(base, "notes/same.txt", "twin")
    kb = await start(client, base)
    await scan_result(client, kb)
    await client.call(
        "doc.set_state",
        {
            "kb": kb,
            "doc": await doc_id(client, kb, "docs/same.txt"),
            "state": "exclude",
            "reason": "x",
        },
    )
    group = (await client.call("kb.duplicates", {"kb": kb}))["groups"][0]
    assert group["canonical"]["path"] == "notes/same.txt"
