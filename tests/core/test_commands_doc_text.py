"""``doc.text``: the text of a document, and the egress log of what an MCP runtime received."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import shutil
import pytest

from telcontar.core import commands
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    put(base, "notes/plan.txt", "the first plan")
    put(base, "notes/other.txt", "another text")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


def egress_rows(client: InProcessClient, kb: str) -> list[dict[str, object]]:
    rows = base_of(client, kb).state.query("SELECT * FROM egress ORDER BY id")
    return [dict(row) for row in rows]


def test_doc_text_is_a_read_command() -> None:
    commands.discover()
    command = commands.get("doc.text")
    assert command is not None and command.read_only and command.summary


async def test_the_text_comes_by_path_or_by_id_and_a_local_read_logs_nothing(
    client: InProcessClient, kb: str
) -> None:
    by_path = await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    (fragment,) = by_path["fragments"]
    assert fragment["text"] == "the first plan" and by_path["chars"] == len("the first plan")
    assert fragment["fragment_id"] == f"{by_path['content_id']}#block=1"
    assert by_path["fragment_count"] == 1 and by_path["next_cursor"] is None
    by_id = await client.call("doc.text", {"kb": kb, "doc": by_path["doc_id"].lower()})
    assert by_id == by_path
    assert egress_rows(client, kb) == []  # the in-process actor reads on this machine


async def test_a_call_from_an_mcp_runtime_is_logged_in_the_egress_table(
    client: InProcessClient, kb: str
) -> None:
    result = await client.engine.call(
        "doc.text", {"kb": kb, "doc": "notes/other.txt"}, actor="mcp:claude-code"
    )
    (row,) = egress_rows(client, kb)
    assert row["actor"] == "mcp:claude-code" and row["destination"] == "runtime_llm"
    assert row["doc_id"] == result["doc_id"] and row["content_id"] == result["content_id"]
    assert row["chars"] == len("another text") and row["decision"] == "allowed"
    assert str(row["at"]).endswith("Z") or "+" in str(row["at"])


async def test_an_unknown_document_is_an_invalid_argument(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("doc.text", {"kb": kb, "doc": "nope.txt"})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_a_file_that_changed_since_the_scan_gives_no_text_and_no_log(
    client: InProcessClient, kb: str
) -> None:
    root = base_of(client, kb).root
    shutil.rmtree(base_of(client, kb).local_dir / "cache")  # the scan read the text
    (root / "notes/plan.txt").write_text("edited after the scan", encoding="utf-8")
    with pytest.raises(TctError) as caught:
        await client.engine.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"}, actor="mcp:test")
    assert caught.value.code == ErrorCode.invalid_argument
    assert egress_rows(client, kb) == []


@pytest.mark.parametrize(
    ("actor", "logged"),
    [("cli", False), ("app", False), ("mcp:claude", True), ("some-script", True)],
)
async def test_only_known_local_actors_escape_the_egress_log(
    client: InProcessClient, kb: str, actor: str, logged: bool
) -> None:
    await client.engine.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"}, actor=actor)
    assert bool(egress_rows(client, kb)) is logged


# -- fragments: selection, pages and the egress count ---------------------------------------------


def long_note(paragraphs: int) -> str:
    """Paragraphs of 400 words each: the generic splitter cuts a block every three of them."""
    return "\n\n".join(" ".join(f"p{p}w{w}" for w in range(400)) for p in range(paragraphs))


@pytest.fixture
async def long_kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "long"
    put(base, "notes/long.txt", long_note(8))  # 3,200 words: three blocks
    put(
        base,
        "notes/deck.md",
        "# One\n\n" + "word " * 40 + "\n\n## Two\n\ntiny\n\n## Three\n\n" + "w " * 40,
    )
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def test_a_long_text_is_served_as_whole_fragments_a_page_at_a_time(
    client: InProcessClient, long_kb: str
) -> None:
    first = await client.call(
        "doc.text", {"kb": long_kb, "doc": "notes/long.txt", "max_chars": 20_000}
    )
    assert first["fragment_count"] == 3 and first["next_cursor"] is not None
    assert [f["locator"] for f in first["fragments"]] == ["block=1", "block=2"][
        : len(first["fragments"])
    ]
    seen = list(first["fragments"])
    cursor = first["next_cursor"]
    while cursor:
        page = await client.call(
            "doc.text",
            {"kb": long_kb, "doc": "notes/long.txt", "max_chars": 20_000, "cursor": cursor},
        )
        seen += page["fragments"]
        cursor = page["next_cursor"]
    assert [f["index"] for f in seen] == [0, 1, 2]  # every fragment once, in order, never cut
    assert all(f["chars"] == len(f["text"]) for f in seen)
    assert sum(len(f["text"].split()) for f in seen) == 3_200


async def test_fragments_are_chosen_by_locator_id_or_native_locator(
    client: InProcessClient, long_kb: str
) -> None:
    whole = await client.call("doc.text", {"kb": long_kb, "doc": "notes/deck.md"})
    # "## Two" has one word of body: it is poor and merges into "## Three".
    assert [f["locator"] for f in whole["fragments"]] == ["section=1", "section=1.2"]
    by_native = await client.call(
        "doc.text", {"kb": long_kb, "doc": "notes/deck.md", "fragments": ["section=1.1"]}
    )
    (merged,) = by_native["fragments"]
    assert merged["locator"] == "section=1.2" and "tiny" in merged["text"]
    by_id = await client.call(
        "doc.text",
        {"kb": long_kb, "doc": "notes/deck.md", "fragments": [merged["fragment_id"]]},
    )
    assert by_id["fragments"] == by_native["fragments"]
    with pytest.raises(TctError) as caught:
        await client.call(
            "doc.text", {"kb": long_kb, "doc": "notes/deck.md", "fragments": ["page=9"]}
        )
    assert caught.value.code == ErrorCode.invalid_argument and "page=9" in caught.value.message


async def test_a_cursor_of_another_document_is_refused(
    client: InProcessClient, long_kb: str
) -> None:
    first = await client.call(
        "doc.text", {"kb": long_kb, "doc": "notes/long.txt", "max_chars": 20_000}
    )
    with pytest.raises(TctError) as caught:
        await client.call(
            "doc.text",
            {"kb": long_kb, "doc": "notes/deck.md", "cursor": first["next_cursor"]},
        )
    assert caught.value.code == ErrorCode.invalid_argument


async def test_the_egress_row_counts_the_characters_served_not_the_whole_text(
    client: InProcessClient, long_kb: str
) -> None:
    page = await client.engine.call(
        "doc.text",
        {"kb": long_kb, "doc": "notes/long.txt", "max_chars": 20_000},
        actor="mcp:test",
    )
    log = egress_rows(client, long_kb)  # one row per fragment served
    assert [r["fragment_id"] for r in log] == [f["fragment_id"] for f in page["fragments"]]
    assert sum(r["chars"] for r in log) == sum(f["chars"] for f in page["fragments"])
    assert sum(r["chars"] for r in log) < page["chars"]


async def test_the_fragment_records_and_the_sidecar_are_written_once(
    client: InProcessClient, long_kb: str
) -> None:
    result = await client.call("doc.text", {"kb": long_kb, "doc": "notes/long.txt"})
    kb = base_of(client, long_kb)
    rows = kb.state.query(
        "SELECT locator, tokens FROM fragments WHERE content_id = ? ORDER BY seq",
        (result["content_id"],),
    )
    assert [r["locator"] for r in rows] == ["block=1", "block=2", "block=3"]
    assert all(r["tokens"] > 0 for r in rows)
    record = kb.records.get("fragment", result["fragments"][0]["fragment_id"])
    assert record is not None and record["fragmenter"] == "tct-fragment@1"
    stamp = kb.records.shard_stamps()
    await client.call("doc.text", {"kb": long_kb, "doc": "notes/long.txt"})
    assert kb.records.shard_stamps() == stamp  # a second read rewrites nothing
