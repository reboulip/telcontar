"""``kb.stats``: a deterministic inventory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from tests.support.scan import build_tree, mutate_tree, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def test_an_empty_base_has_zero_everywhere(client: InProcessClient, tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    kb = await start(client, base)
    await scan_result(client, kb)
    result = await client.call("kb.stats", {"kb": kb})
    assert result["documents"] == 0 and result["contents"] == 0 and result["size_bytes"] == 0
    assert result["folders"] == [] and result["formats"] == {} and result["years"] == {}
    assert set(result["by_state"]) == {
        "new",
        "unchanged",
        "modified",
        "moved",
        "missing",
        "ignored",
    }


async def test_counts_follow_the_tree_and_two_calls_agree(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 8)
    kb = await start(client, base)
    await scan_result(client, kb)
    mutate_tree(base)
    put(base, "top.md", "at the root")
    await scan_result(client, kb)
    result = await client.call("kb.stats", {"kb": kb})
    assert result["documents"] == 10  # 8 - 1 missing + copy + new + top.md
    assert result["by_state"]["missing"] == 1
    assert result["duplicates"] == 2 and result["contents"] == 9
    assert result["formats"] == {".md": 1, ".txt": 9}
    assert {f["path"]: f["documents"] for f in result["folders"]} == {".": 1, "docs": 4, "notes": 5}
    assert result["size_bytes"] > 0
    assert result == await client.call("kb.stats", {"kb": kb})


async def test_depth_groups_by_more_segments(client: InProcessClient, tmp_path: Path) -> None:
    base = tmp_path / "base"
    put(base, "a/b/one.txt", "one")
    put(base, "a/c/two.txt", "two")
    kb = await start(client, base)
    await scan_result(client, kb)
    shallow = await client.call("kb.stats", {"kb": kb})
    deep = await client.call("kb.stats", {"kb": kb, "depth": 2})
    assert [(f["path"], f["documents"]) for f in shallow["folders"]] == [("a", 2)]
    assert [(f["path"], f["documents"]) for f in deep["folders"]] == [("a/b", 1), ("a/c", 1)]
