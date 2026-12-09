"""``kb.profile``: the profile as the schema of an analysis."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from tests.support.scan import open_client, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def test_the_profile_lists_types_fields_and_guidance(
    client: InProcessClient, tmp_path: Path
) -> None:
    (tmp_path / "base").mkdir()
    kb = await start(client, tmp_path / "base")
    view = await client.call("kb.profile", {"kb": kb})
    assert view["id"] == "generic" and view["label"]
    assert [f["name"] for f in view["fields"] if f["required"]] == ["title", "type", "summary"]
    assert {"report", "minutes"} <= {t["id"] for t in view["document_types"]}
    assert all(t["label"] for t in view["document_types"]) and isinstance(view["body"], str)
    assert all(
        isinstance(f["evidence_required"], bool) and f["version"] >= 1 for f in view["fields"]
    )
