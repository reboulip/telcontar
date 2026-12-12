"""The tier-0 benchmark harness, with fake sessions: no weights, no network, no onnxruntime."""

from __future__ import annotations

import pytest

from benchmarks import run as runner
from benchmarks import tier0
from telcontar.core.inference.gliner import Classifier, EntityExtractor
from tests.support.tier0 import FakeBoundary, FakeDecide, FakeEncoder, FakeTokenizer, tiny_entry

KINDS = set(tiny_entry().labels.values())


def docs() -> list[tier0.Doc]:
    text = "Alice met Bob in Paris. " * 40
    return [
        {"text": text, "mentions": {("person", "alice")}, "pii": set(), "label": "memo"},
        {
            "text": text,
            "mentions": {("person", "alice"), ("person", "carol")},
            "pii": {("person", "alice")},
            "label": "report",
        },
    ]


def extractor() -> EntityExtractor:
    # label 0 is "person"; word 0 ("Alice") is a hit in every window
    boundary = FakeBoundary({(0, 0): 6.0})
    return EntityExtractor(FakeTokenizer(), FakeEncoder(), boundary, tiny_entry())


def test_the_metrics_match_hand_computed_values() -> None:
    gold = {("person", "a"), ("person", "b"), ("email", "x")}
    row = tier0.counts(gold, {("person", "a"), ("person", "z")}, {"person", "email"})
    assert (row["person/tp"], row["person/pred"], row["person/gold"]) == (1, 2, 2)
    result = tier0.scores([row], {"person", "email"})
    assert result["f1:person"] == pytest.approx(0.5) and result["f1:email"] == 0.0
    assert result["micro_f1"] == pytest.approx(2 * (1 / 2) * (1 / 3) / (1 / 2 + 1 / 3))
    assert result["macro_f1"] == pytest.approx(0.25)
    assert tier0.ece([(0.9, True)] * 10) == pytest.approx(0.1)
    assert tier0.ece([(0.95, True), (0.95, False)]) == pytest.approx(0.45)
    low, high = tier0.bootstrap([row] * 5, {"person", "email"})
    assert low <= result["micro_f1"] <= high
    assert tier0.norm("iban", "FR76 3000 1007") == "fr7630001007"
    assert tier0.norm("email", "A@B.example.") == "a@b.example"


def test_a_run_reports_quality_speed_and_the_floor() -> None:
    model = Classifier(FakeTokenizer(), FakeDecide([0.1, 2.0]), tiny_entry())
    result = tier0.run(extractor(), model, docs(), KINDS, speed_docs=2, floor=0.0001)
    assert result["ok"] and result["quality"]["mentions"]["documents"] == 2
    mentions, pii = result["quality"]["mentions"], result["quality"]["pii"]
    assert mentions["f1:person"] == pytest.approx(0.8)  # 2 of 3 gold, nothing extra
    assert pii["recall"]["person"] == 1.0 and pii["f1:person"] == pytest.approx(2 / 3)  # own gold
    assert result["classification"]["accuracy"] == 0.5  # always the second label
    assert result["entity_speed"]["n"] == 2 and result["peak_rss_mb"] > 0
    report = tier0.render(result, "Corpus fake.")
    assert "## Entities" in report and "## PII" in report
    assert "## Classification" in report and "met" in report
    assert "NOT MET" not in report


def test_the_run_fails_below_the_speed_floor() -> None:
    result = tier0.run(extractor(), None, docs(), KINDS, speed_docs=2, floor=1e9)
    assert not result["ok"] and "classification" not in result
    assert "NOT MET" in tier0.render(result, "Corpus fake.")


def test_the_fixed_inputs_have_the_asked_length() -> None:
    (text,) = tier0.fixed_inputs(extractor(), docs(), 1, tokens=100)
    assert len(text.split()) == 100  # the fake tokenizer gives one id per word


def test_the_runner_knows_the_tier0_name() -> None:
    with pytest.raises(SystemExit):
        runner.main(["nope"])
