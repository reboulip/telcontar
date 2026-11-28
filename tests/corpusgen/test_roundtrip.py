"""Every generated file reads back through the extractor, fragment text included."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from benchmarks.corpusgen.corpora import CORPORA
from benchmarks.corpusgen.pipeline import build_plan
from server.extract import extract

# What markitdown cannot give back. .eml has no markitdown converter (the raw message is
# returned: the 8bit body is readable, non-ASCII headers stay RFC 2047 encoded) and .png has
# no text at all.
_NO_ROUNDTRIP = {"png"}


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def _expected(spec) -> list[str]:
    texts = []
    for unit in spec.units:
        if spec.format in ("docx", "pptx", "pdf", "md", "txt"):
            texts.append(unit.heading)
        texts += unit.paragraphs
        texts += [cell for row in unit.table for cell in row]
        if spec.format == "pptx":
            texts += unit.notes
    return [text for text in texts if text]


@pytest.fixture(scope="module")
def specs() -> dict:
    return {d.path: d for d in build_plan(CORPORA["sirh"], "S", 42).docs}


FORMATS = ["docx", "pptx", "xlsx", "pdf", "md", "txt", "eml", "csv", "png"]
# The binary formats are slow to extract: the default run reads a sample of each.
_SAMPLE = {"docx": 12, "pptx": 12, "pdf": 12}


def _check(sirh_s: Path, specs: dict, documents: list[dict], fmt: str) -> None:
    assert documents, f"no {fmt} document in sirh S"
    for document in documents:
        path = sirh_s / "tree" / document["path"]
        if fmt in _NO_ROUNDTRIP:
            assert document["has_text"] is False and document["fragments"] == 0
            continue
        extracted = _squash(extract(path, 1_000_000))
        missing = [t for t in _expected(specs[document["path"]]) if _squash(t) not in extracted]
        assert not missing, f"{document['path']}: not extracted {missing[:3]}"


@pytest.mark.parametrize("fmt", FORMATS)
def test_format_round_trips(sirh_s: Path, truth: dict, specs: dict, fmt: str) -> None:
    documents = [d for d in truth["documents"] if d["format"] == fmt]
    _check(sirh_s, specs, documents[: _SAMPLE.get(fmt)], fmt)


@pytest.mark.slow
@pytest.mark.parametrize("fmt", sorted(_SAMPLE))
def test_every_binary_document_round_trips(
    sirh_s: Path, truth: dict, specs: dict, fmt: str
) -> None:
    _check(sirh_s, specs, [d for d in truth["documents"] if d["format"] == fmt], fmt)


def test_eml_headers_decode_with_the_standard_library(sirh_s: Path, truth: dict) -> None:
    from email import policy
    from email.parser import BytesParser

    for document in (d for d in truth["documents"] if d["format"] == "eml"):
        with (sirh_s / "tree" / document["path"]).open("rb") as handle:
            message = BytesParser(policy=policy.default).parse(handle)
        assert message["Subject"] == document["title"]
