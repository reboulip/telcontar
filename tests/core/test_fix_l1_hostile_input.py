"""L1 pre-qualification must stay fast on hostile input: file names and PDFs an attacker built."""

from __future__ import annotations

import io
import time
import tracemalloc
import zlib

import pytest

from telcontar.core.extraction import embedded
from telcontar.core.extraction.embedded import read_embedded
from telcontar.core.state.prequal import is_generic_title, title_from_name

FAST = 1.0  # seconds: the hostile input took minutes to hours before the fix


def test_a_name_made_to_defeat_the_generic_name_rule_is_judged_at_once() -> None:
    hostile = "doc" + "1" * 60 + "x"
    started = time.perf_counter()
    assert title_from_name(hostile) is not None  # "doc111...x" is not a generic name
    assert is_generic_title(hostile) is False
    assert time.perf_counter() - started < FAST


def test_a_generic_name_with_many_numbers_is_still_generic() -> None:
    assert is_generic_title("doc " + " ".join(["12"] * 40))
    assert title_from_name("IMG_" + "0" * 200) is None


# -- PDF: a small file must not cost gigabytes or minutes inside pdfminer --------------------------

MIB = 1024 * 1024


def xref_stream_pdf(flate: bytes, *, info: bytes = b"") -> tuple[bytes, list[int]]:
    """A PDF 1.5 whose cross-reference table is one Flate stream (object 5): ``flate`` is that
    stream's raw bytes, so a test can make it a bomb or cut it short. Also return the offsets of
    objects 1 to 4."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
        info or b"<< >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.5\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    start = out.tell()
    head = (
        b"<< /Type /XRef /Size 6 /W [1 4 1] /Root 1 0 R /Info 4 0 R /Filter /FlateDecode "
        + f"/Length {len(flate)} >>".encode()
    )
    out.write(b"5 0 obj\n" + head + b"\nstream\n" + flate + b"\nendstream\nendobj\n")
    out.write(f"startxref\n{start}\n%%EOF\n".encode())
    return out.getvalue(), offsets


def table_of(offsets: list[int]) -> bytes:
    """The decoded cross-reference stream: entry 0 is free, 1..4 are in use, 5 is itself."""
    rows = [b"\x00" + (0).to_bytes(4, "big") + b"\xff"]
    rows += [b"\x01" + offset.to_bytes(4, "big") + b"\x00" for offset in offsets]
    return b"".join(rows)


def test_a_normal_flate_compressed_pdf_still_gives_its_facts() -> None:
    info = b"<< /Title (Plain title) /Author (An author) >>"
    probe, offsets = xref_stream_pdf(b"", info=info)
    del probe
    # Offsets do not depend on the stream bytes: objects 1..4 come first.
    data, _ = xref_stream_pdf(zlib.compress(table_of(offsets)), info=info)
    facts = read_embedded(io.BytesIO(data), "x.pdf")
    assert facts is not None
    assert (facts["title"], facts["author"]) == ("Plain title", "An author")


def test_a_pdf_with_a_flate_bomb_is_refused_without_decoding_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(embedded, "MAX_FLATE_OUT", 1 * MIB)
    bomb = zlib.compress(b"\x00" * (40 * MIB))
    assert len(bomb) < 100_000
    data, _ = xref_stream_pdf(bomb)
    tracemalloc.start()
    try:
        started = time.perf_counter()
        assert read_embedded(io.BytesIO(data), "x.pdf") is None
        elapsed = time.perf_counter() - started
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 20 * MIB, f"decoding the bomb took {peak // MIB} MiB"
    assert elapsed < FAST


def test_a_pdf_with_a_truncated_flate_stream_is_refused_at_once() -> None:
    # About 8 KB of Flate that was cut short: pdfminer used to retry it byte by byte (seconds).
    full = zlib.compress(b"\x00" * (10 * MIB))
    cut = full[:8000]
    assert len(cut) < len(full)
    data, _ = xref_stream_pdf(cut)
    started = time.perf_counter()
    assert read_embedded(io.BytesIO(data), "x.pdf") is None
    assert time.perf_counter() - started < FAST
