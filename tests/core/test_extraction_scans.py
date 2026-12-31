"""Scanned pages (ADR-45): the page images, the text they give, and what it changes for a document."""

from __future__ import annotations

import io
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import numpy as np
import pypdfium2
import pytest
import reportlab
from PIL import Image, ImageDraw, ImageFont

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction import formats, process, scans
from telcontar.core.extraction.formats import ExtractionFailed
from telcontar.core.extraction.text import _cache_path
from telcontar.core.home import TctHome
from telcontar.core.inference import ocr
from telcontar.core.safety import pii
from telcontar.core.userconfig import UserConfig
from tests.support.scan import base_of, open_client, scan_result, start


def picture(text: str = "", size: tuple[int, int] = (900, 300), **options: Any) -> Image.Image:
    image = Image.new("RGB", size, "white")
    font = ImageFont.truetype(str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"), 34)
    ImageDraw.Draw(image).multiline_text((40, 40), text, fill="black", font=font, **options)
    return image


def saved(images: list[Image.Image], kind: str) -> bytes:
    out = io.BytesIO()
    more = {"save_all": True, "append_images": images[1:]} if len(images) > 1 else {}
    images[0].save(out, kind, **more)
    return out.getvalue()


# -- the image of a page ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "suffix", "pages"),
    [("PDF", ".pdf", 2), ("TIFF", ".tif", 2), ("PNG", ".png", 1), ("JPEG", ".jpg", 1)],
)
def test_a_page_becomes_an_image_of_a_bounded_size(kind: str, suffix: str, pages: int) -> None:
    wide = Image.new("RGB", (4000, 1000), "red")
    data = saved([Image.new("RGB", (4000, 1000), "white"), wide][2 - pages :], kind)
    image, count = formats.page_image(io.BytesIO(data), suffix, pages, 800)
    assert (count, image.mode, image.width) == (pages, "RGB", 800)
    red, green, _ = image.getpixel((400, 100))
    assert red > 200 and green < 60


def test_a_photo_is_turned_and_a_transparent_page_is_white() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # turned by the camera
    out = io.BytesIO()
    Image.new("RGB", (200, 100)).save(out, "JPEG", exif=exif)
    assert formats.page_image(out, ".jpg", 1, 800)[0].size == (100, 200)
    out = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(out, "PNG")
    assert formats.page_image(out, ".png", 1, 800)[0].getpixel((5, 5)) == (255, 255, 255)


@pytest.mark.parametrize("mode", ["1", "I;16"])
def test_a_black_and_white_or_16_bit_scan_keeps_its_greys(mode: str) -> None:
    levels = np.tile(np.array([[0, 255]], dtype=np.uint8), (200, 100))  # a fine pattern: mid grey
    if mode == "1":
        scan = Image.fromarray(levels).convert("1")
    else:
        scan = Image.fromarray(levels.astype(np.uint16) * 257)
    image, _ = formats.page_image(io.BytesIO(saved([scan], "TIFF")), ".tif", 1, 100)
    assert 110 < np.asarray(image).mean() < 145
    assert np.asarray(image).std() < 60  # smoothed, not one pixel out of two


# -- the lines of a page ---------------------------------------------------------------------------


def test_the_regions_of_a_map_are_found_whatever_their_shape() -> None:
    mask = np.zeros((20, 40), dtype=bool)
    mask[2:5, 3:30] = True
    mask[10, 0:5] = mask[10:14, 5] = mask[13, 0:5] = True  # one region: its rows join at the end
    mask[17:19, 38:40] = True
    found = sorted(ocr.blobs(mask), key=lambda b: b.y0)
    assert [b[:4] for b in found] == [(3, 2, 30, 5), (0, 10, 6, 14), (38, 17, 40, 19)]
    assert abs(found[0].slope) < 1e-9
    leaning = np.zeros((40, 200), dtype=bool)
    for x in range(200):
        leaning[5 + x // 10 : 10 + x // 10, x] = True
    (line,) = ocr.blobs(leaning)
    assert line.slope == pytest.approx(0.1, abs=0.01)
    assert ocr.blobs(np.zeros((3, 3), dtype=bool)) == []


def test_the_pieces_of_one_line_are_joined_from_left_to_right() -> None:
    pieces = [(300.0, 12.0, 40.0, "right"), (10.0, 10.0, 38.0, "left"), (10.0, 50.0, 78.0, "below")]
    assert ocr.in_lines(pieces) == "left right\nbelow"
    assert ocr.in_lines([]) == ""


# -- in a base -------------------------------------------------------------------------------------


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
def read(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """A fake recognition: page ``n`` says "Marie Dupont, page n". The list holds the pages read."""
    pages: list[int] = []

    def fake(
        stream: Any, suffix: str, page: int, model: list[str], timeout: float
    ) -> tuple[str, int]:
        pages.append(page)
        stream.seek(0)
        count = formats.page_image(io.BytesIO(stream.read()), suffix, page, 100)[1]
        return (f"Marie Dupont, page {page}" if page != 3 else ""), count

    monkeypatch.setattr(process, "read_scan", fake)
    monkeypatch.setattr(scans, "model_files", lambda home, config: ["model"])
    return pages


async def base_with(client: InProcessClient, root: Path, files: dict[str, bytes]) -> str:
    root.mkdir()
    for name, data in files.items():
        (root / name).write_bytes(data)
    kb = await start(client, root)
    await scan_result(client, kb)
    return kb


async def text_of(client: InProcessClient, kb: str, doc: str, **params: Any) -> dict[str, Any]:
    found: dict[str, Any] = await client.call("doc.text", {"kb": kb, "doc": doc, **params})
    return found


async def test_a_scan_has_its_text_once_opened_and_search_finds_it(
    client: InProcessClient, tmp_path: Path, read: list[int]
) -> None:
    blank = Image.new("RGB", (60, 80), "white")
    files = {"scan.pdf": saved([blank] * 4, "PDF"), "fax.tif": saved([blank] * 2, "TIFF")}
    kb = await base_with(client, tmp_path / "base", files)
    found = await text_of(client, kb, "scan.pdf")
    assert read == [1, 2, 3, 4] and found["scanned_pages"] == [1, 2, 4]
    text = "".join(f["text"] for f in found["fragments"])
    assert "page 2" in text and "page 4" in text
    assert (await text_of(client, kb, "scan.pdf")) == found
    assert read == [1, 2, 3, 4]  # a page is read once, the empty one too
    assert (await text_of(client, kb, "fax.tif"))["scanned_pages"] == [1, 2]
    hits = await client.call("kb.search", {"kb": kb, "query": "Dupont"})
    assert {h["path"] for h in hits["hits"]} == {"scan.pdf", "fax.tif"}


async def test_an_analysis_reads_every_page_of_a_scan_first(
    client: InProcessClient, tmp_path: Path, read: list[int]
) -> None:
    pages = [Image.new("RGB", (60, 80), "white")] * 4
    kb = await base_with(client, tmp_path / "base", {"scan.pdf": saved(pages, "PDF")})
    started = await client.engine.call("kb.analyze", {"kb": kb}, actor="mcp:claude")
    done = await client.job_wait(started["job_id"], 60)
    assert done["state"] == "succeeded" and read == [1, 2, 3, 4]
    call = {"kb": kb, "worklist_id": done["result"]["worklist_id"]}
    batch = await client.engine.call("worklist.next", call, actor="mcp:claude")
    assert len(batch["items"]) == 1  # before, a document with no text was skipped


async def test_only_the_pages_with_no_text_are_read(
    client: InProcessClient, tmp_path: Path, read: list[int]
) -> None:
    from benchmarks.corpusgen.cache import FIXTURES_DIR

    typed = next(
        path
        for path in sorted((FIXTURES_DIR / "sirh-S").rglob("*.pdf"))
        if formats.read(io.BytesIO(path.read_bytes()), ".pdf").strip()
    )
    both = pypdfium2.PdfDocument.new()
    scan = pypdfium2.PdfDocument(saved([Image.new("RGB", (60, 80), "white")], "PDF"))
    both.import_pages(pypdfium2.PdfDocument(typed), [0])
    both.import_pages(scan)
    out = io.BytesIO()
    both.save(out)
    kb = await base_with(client, tmp_path / "base", {"both.pdf": out.getvalue()})
    found = await text_of(client, kb, "both.pdf")
    assert read == [2] and found["scanned_pages"] == [2]


async def test_a_long_scan_is_read_in_several_calls(
    client: InProcessClient, tmp_path: Path, read: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = [Image.new("RGB", (60, 80), "white")] * 4
    kb = await base_with(client, tmp_path / "base", {"scan.pdf": saved(pages, "PDF")})
    clock = iter(range(0, 1000, 15))
    monkeypatch.setattr(scans.time, "monotonic", lambda: next(clock))
    with pytest.raises(TctError) as caught:
        await text_of(client, kb, "scan.pdf")
    assert caught.value.code == ErrorCode.job_running
    assert caught.value.data == {"scanned_pages_left": 3}
    while len(read) < 3:
        with pytest.raises(TctError):
            await text_of(client, kb, "scan.pdf")
    assert (await text_of(client, kb, "scan.pdf"))["scanned_pages"] == [1, 2, 4]
    assert read == [1, 2, 3, 4]


async def test_a_page_that_cannot_be_read_is_not_tried_for_ever(
    client: InProcessClient, tmp_path: Path, read: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    tried: list[int] = []

    def broken(stream: Any, suffix: str, page: int, *_: Any) -> tuple[str, int]:
        tried.append(page)
        raise ExtractionFailed("corrupt")

    monkeypatch.setattr(process, "read_scan", broken)
    kb = await base_with(client, tmp_path / "base", {"bad.png": b"not an image"})
    for _ in range(2):
        assert (await text_of(client, kb, "bad.png"))["fragments"] == []
    assert tried == [1]

    asked = {"kb": kb, "selection": {"retry_failed": True}}  # the user's way to try again
    started = await client.engine.call("kb.analyze", asked, actor="mcp:claude")
    done = await client.job_wait(started["job_id"], 60)
    assert done["state"] == "succeeded" and tried == [1, 1]


async def test_without_the_model_a_scan_has_no_text_as_before(
    client: InProcessClient, tmp_path: Path
) -> None:
    page = Image.new("RGB", (60, 80), "white")
    kb = await base_with(client, tmp_path / "base", {"scan.pdf": saved([page], "PDF")})
    found = await text_of(client, kb, "scan.pdf")
    assert found["fragments"] == [] and found["scanned_pages"] == []


async def test_a_name_in_a_scan_never_leaves_with_the_old_list_of_names(
    client: InProcessClient, tmp_path: Path, read: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An analysis made before the model was installed found no name in an empty text."""
    page = Image.new("RGB", (60, 80), "white")
    kb = await base_with(client, tmp_path / "base", {"scan.pdf": saved([page], "PDF")})
    base = base_of(client, kb)
    content_id = base.state.query("SELECT content_id FROM documents")[0]["content_id"]
    names = _cache_path(base, content_id).with_suffix(".pii.json")
    names.parent.mkdir(parents=True, exist_ok=True)
    pii.write_person_spans(names, [], "old")
    rules = {"sensitivity": {"enabled": True, "pii": {"person": "mask"}}}
    monkeypatch.setattr(client.engine, "config", UserConfig.model_validate(rules))
    with pytest.raises(TctError) as caught:
        await client.engine.call("doc.text", {"kb": kb, "doc": "scan.pdf"}, actor="mcp:claude")
    assert caught.value.data == {"reason": "pii_unchecked"}


async def test_a_tiff_that_an_older_version_refused_is_read_now(
    client: InProcessClient, tmp_path: Path, read: list[int]
) -> None:
    from telcontar.core.documents import ContentRepository

    data = saved([Image.new("RGB", (60, 80), "white")], "TIFF")
    kb = await base_with(client, tmp_path / "base", {"fax.tiff": data})
    base = base_of(client, kb)
    content_id = base.state.query("SELECT content_id FROM documents")[0]["content_id"]
    contents = ContentRepository(base.records, clock=base.clock)
    contents.set_failed(content_id, "unsupported")
    _cache_path(base, content_id).unlink()  # the older version had no text to keep
    base.records.sync()
    assert (await text_of(client, kb, "fax.tiff"))["scanned_pages"] == [1]
    assert contents.get(content_id).markers.failed is None  # type: ignore[union-attr]


def test_an_iban_misread_in_a_scan_is_still_an_iban() -> None:
    misread = "IBAN FR76 3000 6000 0112 3456 7890 188"
    assert "iban" not in [s.cls for s in pii.find(misread)]
    assert [s.cls for s in pii.find(misread, scanned=True)] == ["iban"]


# -- with the real model ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not os.environ.get("TCT_TEST_MODELS"),
    reason="set TCT_TEST_MODELS to a TCT_HOME with the weights",
)
@pytest.mark.parametrize("angle", [0, 1.5])
def test_the_real_model_reads_three_languages(angle: float) -> None:
    said = "Procès-verbal signé à Orléans, 1 250 €\nGrößere Änderung für Müller\nThe minutes of 12/03/2026"
    page = picture(said, (1100, 260), spacing=24)
    page = page.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor="white")
    model = scans.model_files(TctHome(Path(os.environ["TCT_TEST_MODELS"])), UserConfig())
    assert model is not None
    text, pages = process.read_scan(io.BytesIO(saved([page], "PNG")), ".png", 1, model, 120)
    assert (json.dumps(text), pages) == (json.dumps(said), 1)
