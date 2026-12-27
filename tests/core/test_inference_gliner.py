"""The ONNX inference code, run on fake sessions (no weights, no download)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.inference import gliner, store
from telcontar.core.inference.gliner import (
    Classifier,
    EntityExtractor,
    flat_spans,
    split_words,
)
from tests.support.tier0 import (
    FakeBoundary,
    FakeDecide,
    FakeEncoder,
    FakeTokenizer,
    tiny_entry,
)

LABELS = list(tiny_entry().labels)  # person, organization, date, email address
TEXT = "Marie Durand met Acme on 2026-01-05"


def extractor(boundary: FakeBoundary) -> EntityExtractor:
    return EntityExtractor(FakeTokenizer(), FakeEncoder(), boundary, tiny_entry())


def test_split_words_lowercases_and_keeps_character_spans() -> None:
    words = split_words("Marie-Claire écrit à marie@example.org.")
    assert [w[0] for w in words] == ["marie-claire", "écrit", "à", "marie@example.org", "."]
    assert all("Marie-Claire écrit à marie@example.org."[s:e].lower() == w for w, s, e in words)


def test_a_word_above_the_threshold_becomes_a_span_with_its_surface_text() -> None:
    found = extractor(FakeBoundary({(0, 0): 4.0, (1, 3): 4.0})).extract(TEXT)
    assert [(s.kind, s.start, s.end, s.text) for s in found] == [
        ("person", 0, 5, "Marie"),
        ("organisation", 17, 21, "Acme"),
    ]
    assert all(0.9 < s.score <= 1 for s in found)


def test_a_score_under_the_threshold_of_its_kind_is_dropped() -> None:
    # sigmoid(0.0) = 0.5 is not above the 0.5 threshold of "person"; sigmoid(0.2) = 0.55 is.
    assert extractor(FakeBoundary({(0, 0): -0.01})).extract(TEXT) == []
    assert [s.text for s in extractor(FakeBoundary({(0, 0): 0.2})).extract(TEXT)] == ["Marie"]


def test_a_text_of_one_word_never_reaches_the_boundary_model() -> None:
    # The real boundary head fails on a one-word window; an empty text normalises to ".".
    boundary = FakeBoundary({})
    for text in ("", "\n", "."):
        assert extractor(boundary).extract(text) == []
    assert boundary.windows == 0


def test_a_label_the_model_abstains_for_gives_nothing() -> None:
    assert extractor(FakeBoundary({(0, 0): 9.0}, null=(0,))).extract(TEXT) == []


def test_a_span_found_in_two_overlapping_windows_is_reported_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gliner, "ENTITY_BUDGET", 6)  # six words per window, 15 words of overlap...
    long = " ".join(f"w{i}" for i in range(40)) + " Marie"
    boundary = FakeBoundary({(0, 0): 5.0})  # the first word of every window
    found = extractor(boundary).extract(long)
    assert boundary.windows > 1
    assert len({(s.start, s.end) for s in found}) == len(found)


def test_flat_spans_keeps_the_best_non_overlapping_set() -> None:
    items = [(0.9, 0, 10, "a"), (0.5, 0, 4, "b"), (0.5, 5, 10, "c"), (0.7, 20, 25, "d")]
    assert {row[3] for row in flat_spans(items)} == {
        "b",
        "c",
        "d",
    }  # 0.5 + 0.5 + 0.7 beats 0.9 + 0.7
    assert flat_spans([]) == []


def test_flat_spans_prefers_the_higher_total() -> None:
    assert {r[3] for r in flat_spans([(0.9, 0, 10, "a"), (0.3, 0, 4, "b"), (0.3, 5, 10, "c")])} == {
        "a"
    }
    assert {r[3] for r in flat_spans([(0.5, 0, 10, "a"), (0.4, 0, 4, "b"), (0.4, 5, 10, "c")])} == {
        "b",
        "c",
    }


def test_a_tokenizer_that_misses_a_special_token_is_refused() -> None:
    with pytest.raises(ValueError, match="special token"):
        EntityExtractor(FakeTokenizer(missing="[E]"), FakeEncoder(), FakeBoundary({}), tiny_entry())


def test_the_classifier_sends_the_marker_position_of_each_label() -> None:
    model = FakeDecide([0.1, 2.0, -1.0])
    result = Classifier(FakeTokenizer(), model, tiny_entry()).classify(
        "an invoice for a supplier", "document type", ["invoice", "contract", "memo"]
    )
    assert result == pytest.approx([0.1, 2.0, -1.0])
    feeds = model.feeds
    assert feeds["marker_positions"].shape == (1, 3)
    assert feeds["input_ids"].shape == feeds["attention_mask"].shape
    marks = feeds["marker_positions"][0]
    assert list(marks) == sorted(marks) and marks[0] > 0


def test_the_classifier_cuts_the_document_to_the_budget() -> None:
    model = FakeDecide([0.0, 0.0])
    classifier = Classifier(FakeTokenizer(), model, tiny_entry())
    classifier.classify("word " * 5000, "t", ["a", "b"], budget=50)
    short = model.feeds["input_ids"].shape[1]
    classifier.classify("word " * 5000, "t", ["a", "b"], budget=200)
    assert model.feeds["input_ids"].shape[1] - short == 150


def test_the_factories_say_why_a_model_cannot_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = TctHome(tmp_path / "home")
    monkeypatch.setattr(store, "extras_missing", list)
    with pytest.raises(TctError) as caught:
        gliner.entity_extractor(home)
    assert caught.value.code == ErrorCode.model_unavailable
    assert (caught.value.data or {})["reason"] == "not_installed"
    monkeypatch.setattr(store, "extras_missing", lambda: ["onnxruntime"])
    with pytest.raises(TctError) as caught:
        gliner.classifier(home)
    assert (caught.value.data or {})["reason"] == "extra_missing"
    with pytest.raises(TctError):
        gliner.entity_extractor(home, "gliner25-decide-q8")  # a classifier is not an extractor


@pytest.mark.skipif(
    not os.environ.get("TCT_TEST_MODELS"),
    reason="set TCT_TEST_MODELS to a TCT_HOME with the weights",
)
def test_the_real_entity_model_finds_a_person_and_an_email() -> None:
    home = TctHome(Path(os.environ["TCT_TEST_MODELS"]))
    found = gliner.entity_extractor(home).extract(
        "Contact Marie Durand at marie.durand@example.org about the invoice."
    )
    assert {"person", "email"} <= {s.kind for s in found}


def test_the_real_tokenizer_library_reads_a_file_and_ignores_its_padding(tmp_path: Path) -> None:
    """The other tests fake the tokenizer: this one fails when the library changes its functions."""
    source = {
        "version": "1.0",
        "truncation": {"direction": "Right", "max_length": 1, "strategy": "LongestFirst", "stride": 0},
        "padding": {
            "strategy": {"Fixed": 4}, "direction": "Right", "pad_to_multiple_of": None,
            "pad_id": 0, "pad_type_id": 0, "pad_token": "[UNK]",
        },
        "added_tokens": [],
        "normalizer": None,
        "pre_tokenizer": {"type": "Whitespace"},
        "post_processor": None,
        "decoder": None,
        "model": {"type": "WordLevel", "vocab": {"[UNK]": 0, "a": 1, "b": 2}, "unk_token": "[UNK]"},
    }  # fmt: skip
    path = tmp_path / "tokenizer.json"
    path.write_text(json.dumps(source), encoding="utf-8")
    tok = gliner._tokenizer(path)
    assert list(tok.encode("a b", add_special_tokens=False).ids) == [1, 2]
