"""``doc.image``: a page as an image, and the check before it leaves the machine."""

from __future__ import annotations

import base64
import io
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image

from telcontar.core.analysis import stages
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction import formats, process, scans
from telcontar.core.extraction.formats import ExtractionFailed
from telcontar.core.inference.routing import Route
from telcontar.core.userconfig import UserConfig
from tests.support.scan import base_of, open_client, scan_result, start

MODEL = "mcp:claude-code"


@pytest.fixture
async def base(tct_home: Path, tmp_path: Path) -> AsyncIterator[tuple[InProcessClient, str]]:
    root = tmp_path / "base"
    root.mkdir()
    page = Image.new("RGB", (600, 800), "white")
    page.save(root / "scan.pdf", save_all=True, append_images=[Image.new("RGB", (800, 600), "red")])
    (root / "notes.txt").write_text("text", encoding="utf-8")
    async with open_client(tct_home) as client:
        kb = await start(client, root)
        await scan_result(client, kb)
        yield client, kb


async def ask(client: InProcessClient, kb: str, doc: str = "scan.pdf", **params: Any) -> Any:
    return await client.engine.call("doc.image", {"kb": kb, "doc": doc, **params}, actor=MODEL)


def rows(client: InProcessClient, kb: str) -> list[tuple[Any, ...]]:
    found = base_of(client, kb).state.query("SELECT * FROM egress ORDER BY id")
    return [(r["fragment_id"].partition("#")[2], r["decision"], r["reason"]) for r in found]


async def test_a_model_gets_the_page_and_the_log_says_so(base: tuple[InProcessClient, str]) -> None:
    client, kb = base
    found = await ask(client, kb, page=2)
    image = Image.open(io.BytesIO(base64.b64decode(found["data"])))
    assert image.format == "JPEG" and image.size == (found["width"], found["height"])
    assert found["pages"] == 2 and max(image.size) == formats.SHOWN_SIDE
    assert rows(client, kb) == [("image=2", "allowed", None)]
    await client.call("doc.image", {"kb": kb, "doc": "scan.pdf"})
    assert len(rows(client, kb)) == 1  # the user's own programs read on this machine


def test_a_heavy_page_is_compressed_more() -> None:
    noise = np.random.default_rng(1).integers(0, 255, (1500, 1500, 3), dtype=np.uint8)
    out = io.BytesIO()
    Image.fromarray(noise).save(out, "PNG")
    light = formats.page_jpeg(out, ".png", 1)[0]
    plain = io.BytesIO()
    Image.fromarray(noise).save(plain, "JPEG", quality=85)
    assert len(light) < len(plain.getvalue()) / 2


@pytest.mark.parametrize(
    ("doc", "page", "words"),
    [("scan.pdf", 3, "has no page 3"), ("notes.txt", 1, "has no page image")],
)
async def test_what_cannot_be_shown_is_said(
    base: tuple[InProcessClient, str], doc: str, page: int, words: str
) -> None:
    client, kb = base
    with pytest.raises(TctError, match=words) as caught:
        await ask(client, kb, doc, page=page)
    assert caught.value.code == ErrorCode.invalid_argument


def protect(
    client: InProcessClient,
    monkeypatch: pytest.MonkeyPatch,
    seen: str | None,
    people: list[Any] | None,
    **rules: str,
) -> None:
    """Sensitivity rules, the text the recognition sees (``None``: no model), and the names found."""
    config = UserConfig.model_validate({"sensitivity": {"enabled": True, "pii": rules}})
    monkeypatch.setattr(client.engine, "config", config)
    monkeypatch.setattr(scans, "model_files", lambda *_: None if seen is None else ["model"])
    monkeypatch.setattr(process, "read_scan", lambda *_: (seen, 2))
    if people is not None:
        found = [SimpleNamespace(start=0, end=1, score=1.0, kind="person") for _ in people]
        extractor = SimpleNamespace(extract=lambda text, max_windows: found)
        monkeypatch.setattr(stages, "ENTITIES_FACTORY", lambda home, key: extractor)
        monkeypatch.setattr(
            stages, "route", lambda task, *_: Route(task=task, where="local", model="m")
        )


@pytest.mark.parametrize(
    ("seen", "people", "rules", "reason"),
    [
        ("write to jean@example.org", None, {"email": "mask"}, "pii:email"),  # no way to mask
        ("write to jean@example.org", None, {"phone": "block"}, None),
        ("FR76 3000 6000 0112 3456 7890 188", None, {"iban": "block"}, "pii:iban"),  # misread
        ("no data", None, {"email": "block"}, None),
        (None, None, {"email": "block"}, "pii_unchecked"),  # no recognition model
        ("signed: Marie", None, {"person": "mask"}, "pii_unchecked"),  # no model for the names
        ("signed: Marie", ["Marie"], {"person": "mask"}, "pii:person"),
        ("signed: nobody", [], {"person": "mask"}, None),
        ("", None, {"person": "block"}, None),
    ],
)
async def test_an_image_with_protected_data_stays_here(
    base: tuple[InProcessClient, str],
    monkeypatch: pytest.MonkeyPatch,
    seen: str | None,
    people: list[Any] | None,
    rules: dict[str, str],
    reason: str | None,
) -> None:
    client, kb = base
    protect(client, monkeypatch, seen, people, **rules)
    if reason is None:
        assert (await ask(client, kb))["data"]
    else:
        with pytest.raises(TctError) as caught:
            await ask(client, kb)
        assert caught.value.code == ErrorCode.egress_blocked
        assert caught.value.data == {"reason": reason}
    assert rows(client, kb) == [("image=1", "allowed" if reason is None else "blocked", reason)]


async def test_a_check_that_fails_refuses(
    base: tuple[InProcessClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, kb = base
    protect(client, monkeypatch, "", None, email="block")

    def late(*_: Any) -> Any:
        raise ExtractionFailed("timeout")

    monkeypatch.setattr(process, "read_scan", late)
    with pytest.raises(TctError) as caught:
        await ask(client, kb)
    assert caught.value.data == {"reason": "pii_unchecked"}


async def test_local_only_keeps_the_images_too(
    base: tuple[InProcessClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, kb = base
    config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    monkeypatch.setattr(client.engine, "config", config)
    with pytest.raises(TctError) as caught:
        await ask(client, kb)
    assert caught.value.data == {"reason": "local_only"}
