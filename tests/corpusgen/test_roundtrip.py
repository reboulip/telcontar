"""Every generated file reads back through the extractor, fragment text included."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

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


FORMATS = ["docx", "pptx", "xlsx", "pdf", "md", "txt", "eml", "csv", "png"]
# The binary formats are slow to extract: the default run reads a sample of each.
_SAMPLE = {"sirh": {"docx": 5, "pptx": 5, "pdf": 5}, "household": 3, "labo": 3}


@pytest.fixture(scope="session")
def specs(plan) -> dict:
    return {d.path: d for d in plan.docs}


def _sample(name: str, fmt: str) -> int | None:
    sample = _SAMPLE[name]
    return sample if isinstance(sample, int) else sample.get(fmt)


def _of_format(truth: dict, fmt: str) -> list[dict]:
    return [d for d in truth["documents"] if d["format"] == fmt and not d["expected_failure"]]


def _check(corpus_path: Path, specs: dict, documents: list[dict], fmt: str) -> None:
    assert documents, f"no {fmt} document"
    for document in documents:
        path = corpus_path / "tree" / document["path"]
        if fmt in _NO_ROUNDTRIP:
            assert document["has_text"] is False and document["fragments"] == 0
            continue
        extracted = _squash(extract(path, 1_000_000))
        missing = [t for t in _expected(specs[document["path"]]) if _squash(t) not in extracted]
        assert not missing, f"{document['path']}: not extracted {missing[:3]}"


@pytest.mark.parametrize("fmt", FORMATS)
def test_format_round_trips(
    name: str, corpus_path: Path, truth: dict, specs: dict, fmt: str
) -> None:
    _check(corpus_path, specs, _of_format(truth, fmt)[: _sample(name, fmt)], fmt)


@pytest.mark.slow
@pytest.mark.parametrize("fmt", ["docx", "pdf", "pptx", "xlsx", "eml", "md", "txt", "csv"])
def test_every_document_round_trips(corpus_path: Path, truth: dict, specs: dict, fmt: str) -> None:
    _check(corpus_path, specs, _of_format(truth, fmt), fmt)


def test_eml_headers_decode_with_the_standard_library(corpus_path: Path, truth: dict) -> None:
    from email import policy
    from email.parser import BytesParser

    for document in (d for d in truth["documents"] if d["format"] == "eml"):
        with (corpus_path / "tree" / document["path"]).open("rb") as handle:
            message = BytesParser(policy=policy.default).parse(handle)
        assert message["Subject"] == document["title"]
