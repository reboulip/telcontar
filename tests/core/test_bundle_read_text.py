# ruff: noqa: F811  (the imported fixtures are used by name)
"""A person validates the text they were shown, not the one the base holds when they click."""

from __future__ import annotations

from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.core.test_decided import client, kb  # noqa: F401


async def members(client: InProcessClient, kb: str, read: dict[str, str | None]) -> list[Any]:
    return [
        {"doc": "work/charter.txt", "role": "canonical", "content_id": read.get("charter")},
        {"doc": "work/copy note.txt", "role": "duplicate", "content_id": read.get("copy")},
    ]


async def test_the_view_shows_the_text_it_will_vouch_for(client: InProcessClient, kb: str) -> None:
    wire = {"kb": kb, "subject": "The charter", "status": "proposed"}
    made = await client.call("bundle.upsert", {**wire, "members": await members(client, kb, {})})
    shown = await client.call("bundle.get", {"kb": kb, "bundle_id": made["bundle_id"]})
    ids = {m["path"]: m["content_id"] for m in shown["members"]}
    assert all(ids.values())
    sure = await members(
        client, kb, {"charter": ids["work/charter.txt"], "copy": ids["work/copy note.txt"]}
    )
    await client.call("bundle.upsert", {**wire, "members": sure, "status": "validated"})


async def test_a_validation_of_a_text_that_changed_since_it_was_read_is_refused(
    client: InProcessClient, kb: str
) -> None:
    stale = await members(client, kb, {"charter": "0" * 64})
    wire = {"kb": kb, "subject": "The charter", "members": stale, "status": "validated"}
    with pytest.raises(TctError) as caught:
        await client.call("bundle.upsert", wire)
    assert caught.value.code == ErrorCode.invalid_argument
    assert "changed since you read it" in str(caught.value.data)
