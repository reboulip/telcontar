"""The documents to read by hand, and opening one in its own application (BL46)."""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from telcontar.core.client import InProcessClient
from telcontar.core.commands import by_hand
from telcontar.core.errors import TctError
from tests.support.scan import listing, open_client, put, scan_result, start

HUMAN = {"title": "Lease", "type": "contract", "summary": "The lease of the house."}


def fields(source: str, **values: Any) -> dict[str, Any]:
    return {
        k: {"value": v, "source": source, "confidence": 0.9, "producer": "m"}
        for k, v in values.items()
    }


@pytest.fixture
async def base(tct_home: Path, tmp_path: Path) -> AsyncIterator[tuple[InProcessClient, str, Path]]:
    root = tmp_path / "base"
    put(root, "a/read.txt", "a text that a model read")
    put(root, "a/excerpt.txt", "a text of which only the start was read")
    put(root, "a/setup.exe", "MZ")
    put(root, "b/broken.pdf", "this is not a PDF")
    Image.new("RGB", (300, 400), "white").save(root / "b/page.png")
    (root / "b/copy of page.png").write_bytes((root / "b/page.png").read_bytes())
    async with open_client(tct_home) as client:
        kb = await start(client, root, "generic")
        await scan_result(client, kb, prequalify=True)
        for doc in await listing(client, kb):  # extraction is tried here, as an analysis does
            with suppress(TctError):
                await client.call("doc.text", {"kb": kb, "doc": doc["doc_id"]})
        for path, source in (("a/read.txt", "fulltext"), ("a/excerpt.txt", "excerpt")):
            wire = {"kb": kb, "doc": path, "fields": fields(source, **HUMAN)}
            await client.engine.call("doc.set_metadata", wire, actor="mcp:model")
        yield client, kb, root


async def by_hand_of(client: InProcessClient, kb: str) -> dict[str, tuple[str, str]]:
    found = await client.call("doc.by_hand", {"kb": kb})
    assert found["total"] == len(found["items"])
    assert found["unread"] == sum(item["reason"] != "weak" for item in found["items"])
    return {item["path"]: (item["reason"], item["level"]) for item in found["items"]}


async def test_what_was_not_read_comes_first_with_the_reason(
    base: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, _ = base
    found = await by_hand_of(client, kb)
    assert "a/read.txt" not in found  # L3: read in full
    assert found["a/excerpt.txt"] == ("weak", "L2")
    assert found["b/broken.pdf"][0] == "corrupt"
    images = [path for path in found if path.endswith(".png")]
    assert len(images) == 1 and found[images[0]][0] == "no_text"  # copies share what is typed
    reasons = [reason for reason, _ in found.values()]
    assert reasons == sorted(reasons, key=lambda reason: reason == "weak")


async def test_a_document_read_twice_without_result_says_so(
    base: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, root = base
    put(root, "a/stubborn.txt", "a model reads it and answers nothing")
    await scan_result(client, kb)
    selected = {"docs": ["a/stubborn.txt"]}
    job = await client.call("kb.analyze", {"kb": kb, "depth": "L2", "selection": selected})
    worklist = (await client.job_wait(job["job_id"], 60))["result"]["worklist_id"]
    for _ in range(2):
        wire = {"kb": kb, "worklist_id": worklist}
        batch = await client.engine.call("worklist.next", wire, actor="mcp:model")
        for item in batch["items"]:
            wanted = [f["fragment_id"] for f in item["fragments"]]
            wire = {"kb": kb, "doc": item["doc_id"], "fragments": wanted}
            await client.engine.call("doc.text", wire, actor="mcp:model")
    assert (await by_hand_of(client, kb))["a/stubborn.txt"][0] == "no_result"


async def test_what_the_user_types_takes_it_off_the_list_for_good(
    base: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, _ = base
    page = next(path for path in await by_hand_of(client, kb) if path.endswith(".png"))
    await client.call(
        "doc.set_metadata", {"kb": kb, "doc": page, "fields": fields("human", **HUMAN)}
    )
    assert page not in await by_hand_of(client, kb)
    assert not [path for path in await by_hand_of(client, kb) if path.endswith(".png")]
    wire = {"kb": kb, "doc": page, "fields": fields("fulltext", title="Something else")}
    await client.engine.call("doc.set_metadata", wire, actor="mcp:model")
    seen = await client.call("doc.get", {"kb": kb, "doc": page})
    assert (seen["fields"]["title"]["value"], seen["level"]) == ("Lease", "L4")


async def test_the_form_has_the_fields_and_the_labels_of_the_profile(
    base: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, _ = base
    found = await client.call("doc.by_hand", {"kb": kb, "lang": "fr"})
    required = {field["id"] for field in found["fields"] if field["required"]}
    assert required == {"title", "type", "summary"}
    assert {"id": "invoice", "label": "Facture"} in found["types"]


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    seen: list[Path] = []
    monkeypatch.setattr(by_hand, "launch", lambda path: seen.append(path) or True)
    return seen


async def test_a_file_opens_in_its_own_application(
    base: tuple[InProcessClient, str, Path], opened: list[Path]
) -> None:
    client, kb, root = base
    await client.call("doc.open", {"kb": kb, "doc": "b/broken.pdf"})
    assert opened == [root / "b/broken.pdf"]


async def test_what_never_opens(
    base: tuple[InProcessClient, str, Path], opened: list[Path], tmp_path: Path
) -> None:
    client, kb, root = base

    async def refused(doc: str, code: str, **actor: str) -> None:
        with pytest.raises(TctError) as caught:
            await client.engine.call("doc.open", {"kb": kb, "doc": doc}, **actor)
        assert caught.value.code == code

    await refused("a/read.txt", "approval_required", actor="mcp:model")
    with pytest.raises(TctError) as caught:
        await client.engine.call("doc.by_hand", {"kb": kb}, actor="mcp:model")
    assert caught.value.code == "approval_required"
    await refused("a/setup.exe", "not_supported")
    (root / "a/read.txt").unlink()  # since the scan
    await refused("a/read.txt", "invalid_argument")
    if sys.platform != "win32":  # links need a right there
        outside = put(tmp_path, "outside.pdf", "secret")
        (root / "b/broken.pdf").unlink()
        os.symlink(outside, root / "b/broken.pdf")
        await refused("b/broken.pdf", "path_outside_base")
        (root / "a/excerpt.txt").unlink()
        os.symlink(root / "a/setup.exe", root / "a/excerpt.txt")
        await refused("a/excerpt.txt", "not_supported")
    assert opened == []


@pytest.mark.parametrize(
    "name", ["a.EXE", "a.pdf.lnk", "a.bat.", "a.ps1 ", "a.py", ".bat", "a.PYC"]
)
def test_a_program_is_known_by_its_last_suffix(name: str, tmp_path: Path) -> None:
    assert by_hand._is_program(tmp_path / name)
    assert not by_hand._is_program(tmp_path / "plan.vsdx")


@pytest.mark.skipif(sys.platform != "linux", reason="the opener of a Linux desktop")
def test_a_computer_without_a_screen_opens_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert by_hand.launch(Path("/nowhere.pdf")) is False
