"""``doc.text``: the text of a document, and the egress log of what an MCP runtime received."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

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
    assert by_path["text"] == "the first plan" and by_path["chars"] == len("the first plan")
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
