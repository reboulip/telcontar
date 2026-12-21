"""A copy named like an operating system names copies loses to a copy with the original name."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.duplicates import looks_like_a_copy
from tests.support.scan import LONG_AGO, build_tree, open_client, put, scan_result, start


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("docs/Copie de facture.docx", True),
        ("docs/Copy of facture.docx", True),
        ("docs/Kopie von facture.docx", True),
        ("docs/facture - Copie.docx", True),
        ("docs/facture - Copie (2).docx", True),
        ("docs/facture (2).docx", True),
        ("docs/facture.docx", False),
        ("docs/Copies et plans.docx", False),  # "Copies" is a word of the title, not a prefix
        ("docs/facture 2026.docx", False),
    ],
)
def test_names_that_look_like_copies(path: str, expected: bool) -> None:
    assert looks_like_a_copy(path) is expected


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def test_the_original_name_beats_the_oldest_and_the_shortest(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    put(base, "a/Copie de x.txt", "twin", mtime=LONG_AGO)  # older and shorter folder name
    put(base, "b/x.txt", "twin", mtime=LONG_AGO + 500)
    kb = await start(client, base)
    await scan_result(client, kb)
    found = (await client.call("kb.duplicates", {"kb": kb}))["groups"]
    assert found[0]["canonical"]["path"] == "b/x.txt"
