"""``kb.check_new``: what the health check of the app found since the last one (BL11)."""

from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path):
    async with open_client(tct_home) as instance:
        yield instance


async def new(client: InProcessClient, kb: str) -> dict[str, int]:
    return (await client.call("kb.check_new", {"kb": kb}))["new"]


async def test_only_what_is_new_is_said_once(client: InProcessClient, tmp_path: Path) -> None:
    root = tmp_path / "base"
    put(root, "a.txt", "same")
    kb = await start(client, root)
    assert await new(client, kb) == {}  # before a scan
    await scan_result(client, kb)
    assert await new(client, kb) == {}
    put(root, "b.txt", "same")
    await scan_result(client, kb)
    assert await new(client, kb) == {"duplicates": 1}
    assert await new(client, kb) == {}
    put(root, "c.txt", "same")
    await scan_result(client, kb)
    assert await new(client, kb) == {"duplicates": 1}  # the new one, not both

    seen = base_of(client, kb).local_dir / "check.json"
    assert not seen.is_relative_to(root)  # it never travels with the folder
    for broken in ("{", "[]", '{"duplicates": 3}'):
        seen.write_text(broken)
        assert await new(client, kb) == {"duplicates": 2}


async def test_more_findings_than_a_page_are_all_known(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "base"
    for number in range(520):  # above the limit of kb.check
        put(root, f"copy {number}.txt", "same")
    kb = await start(client, root)
    await scan_result(client, kb)
    assert await new(client, kb) == {"duplicates": 519}
    assert await new(client, kb) == {}


async def test_the_model_cannot_consume_the_news(client: InProcessClient, tmp_path: Path) -> None:
    put(tmp_path / "base", "a.txt", "x")
    kb = await start(client, tmp_path / "base")
    with pytest.raises(TctError) as caught:
        await client.engine.call("kb.check_new", {"kb": kb}, actor="mcp:model")
    assert caught.value.code == ErrorCode.approval_required
