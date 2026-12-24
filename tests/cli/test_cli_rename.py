"""``tct rename``: a convention is approved at a terminal, then the documents are renamed."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from telcontar.cli.app import make_client
from telcontar.cli.commands import plan as plan_cli
from tests.cli.test_cli_plan import as_json, base, tct

__all__ = ["base"]


def test_a_person_approves_the_convention_then_the_names_change(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def title() -> str:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            doc = (await client.call("doc.list", {"kb": kb}))["items"][0]
            field = {"value": "One name", "source": "human", "confidence": 1.0}
            wire = {"kb": kb, "doc": doc["doc_id"], "fields": {"title": field}}
            await client.call("doc.set_metadata", wire)
            return str(doc["path"])

    path = asyncio.run(title())
    new = (base / path).with_name("One name" + Path(path).suffix)
    where = ("--kb", str(base))
    assert as_json("rename", *where, code=2)["error"]["data"]["reason"] == "no_naming_convention"
    refused = as_json("rename", "--pattern", "{title}", *where, code=3)
    assert refused["error"]["data"]["reason"] == "person_needed"
    monkeypatch.setattr(plan_cli, "interactive", lambda: True)
    tct("rename", "--pattern", "{title}", *where, input="n\n", code=3)
    assert (base / path).is_file()
    said = tct("rename", "--pattern", "{title}", *where, input="y\n").output
    assert new.is_file() and "Undo with" in said
    assert (
        "nothing to rename" in tct("rename", "--pattern", "{title}", *where).output
    )  # no question
    tct("undo", *where)
    assert (base / path).is_file()
