"""Field provenance: sources, weights, validation, staleness and the rules of ``place_field``."""

from __future__ import annotations

import math
from typing import Any

import pytest
from pydantic import ValidationError

from telcontar.core.provenance import (
    DEFAULT_WEIGHTS,
    LOCATION_SOURCES,
    MAX_PROPOSALS,
    Basis,
    Evidence,
    FieldSource,
    FieldValue,
    is_stale,
    place_field,
    strength,
)
from tests.support.documents import content_id, field

A = content_id("a")
B = content_id("b")


def test_there_are_exactly_nine_sources() -> None:
    assert {source.value for source in FieldSource} == {
        "filename",
        "path",
        "embedded",
        "excerpt",
        "fulltext",
        "local_classifier",
        "local_llm",
        "human",
        "migrated_1x",
    }


def test_default_weights_follow_the_spec_table() -> None:
    assert dict(DEFAULT_WEIGHTS) == {
        FieldSource.human: 1.0,
        FieldSource.fulltext: 0.9,
        FieldSource.embedded: 0.8,
        FieldSource.excerpt: 0.7,
        FieldSource.local_classifier: 0.6,
        FieldSource.local_llm: 0.6,
        FieldSource.migrated_1x: 0.6,
        FieldSource.path: 0.4,
        FieldSource.filename: 0.4,
    }
    assert set(DEFAULT_WEIGHTS) == set(FieldSource)


def test_the_weights_cannot_be_changed_by_accident() -> None:
    with pytest.raises(TypeError):
        DEFAULT_WEIGHTS[FieldSource.human] = 0.1  # type: ignore[index]


def test_location_sources_are_filename_and_path() -> None:
    assert LOCATION_SOURCES == {FieldSource.filename, FieldSource.path}


def test_strength_is_the_weight_of_the_source_and_can_be_overridden() -> None:
    assert strength(field(source="embedded")) == 0.8
    assert strength(field(source="embedded"), {**DEFAULT_WEIGHTS, FieldSource.embedded: 0.1}) == 0.1


# -- validation ------------------------------------------------------------------------------------


@pytest.mark.parametrize("confidence", [-0.01, 1.01, math.nan, math.inf])
def test_a_confidence_outside_zero_to_one_is_rejected(confidence: float) -> None:
    with pytest.raises(ValidationError):
        field(confidence=confidence)


@pytest.mark.parametrize("confidence", [0.0, 0.5, 1.0])
def test_a_confidence_inside_the_range_is_accepted(confidence: float) -> None:
    assert field(confidence=confidence).confidence == confidence


def test_a_human_value_must_have_confidence_one() -> None:
    assert field(source="human").confidence == 1.0
    with pytest.raises(ValidationError, match="human"):
        field(source="human", confidence=0.99)
    # A model may be fully confident: only the human rule is one-way.
    assert field(source="fulltext", confidence=1.0).confidence == 1.0


def test_the_time_of_a_value_must_be_iso_8601_with_a_zone() -> None:
    assert field(at="2026-12-01T10:00:00Z").at == "2026-12-01T10:00:00Z"  # kept as given
    for bad in ("yesterday", "2026-12-01T10:00:00", ""):
        with pytest.raises(ValidationError):
            field(at=bad)


def test_a_value_is_any_json_value_but_never_nan() -> None:
    for value in ("2026-03-14", 3, 1.5, True, None, ["a", 1], {"k": [1, {"z": None}]}):
        assert field(value=value).value == value
    for bad in (math.nan, math.inf, [1, math.nan], {"k": -math.inf}):
        with pytest.raises(ValidationError):
            field(value=bad)
    with pytest.raises(ValidationError):
        field(value={1, 2})  # a set is not JSON


def test_a_producer_cannot_be_empty_and_the_basis_needs_a_content_id() -> None:
    with pytest.raises(ValidationError):
        field(producer="")
    with pytest.raises(ValidationError):
        Basis(content_id="not-an-id")


def test_unknown_keys_survive_a_round_trip_at_every_level() -> None:
    wire: dict[str, Any] = {
        "value": "x",
        "source": "fulltext",
        "confidence": 0.5,
        "evidence": [{"fragment": f"{A}#page=1", "quote": "q", "future_e": 1}],
        "basis": {"content_id": A, "profile_version": 3, "future_b": [1]},
        "producer": "p",
        "at": "2026-12-05T09:00:00.000Z",
        "future_f": {"k": True},
    }
    model = FieldValue.model_validate(wire)
    assert model.basis.prompt_version is None
    dumped = model.model_dump(mode="json", by_alias=True)
    assert dumped == {
        **wire,
        "basis": {**wire["basis"], "taxonomy_version": None, "prompt_version": None},
    }
    assert isinstance(model.evidence[0], Evidence)
    assert FieldValue.model_validate(dumped).model_dump(mode="json", by_alias=True) == dumped


# -- staleness -------------------------------------------------------------------------------------


def _stale(**changes: Any) -> bool:
    old = field(content=A, profile_version=3, taxonomy_version=2, prompt_version="p1")
    current = {"content_id": A, "profile_version": 3, "taxonomy_version": 2, "prompt_version": "p1"}
    return is_stale(old, Basis(**{**current, **changes}))


def test_a_field_is_fresh_when_the_basis_is_unchanged() -> None:
    assert _stale() is False


@pytest.mark.parametrize(
    "change",
    [
        {"content_id": B},
        {"profile_version": 4},
        {"taxonomy_version": 3},
        {"prompt_version": "p2"},
        {"profile_version": None},
        {"taxonomy_version": None},
        {"prompt_version": None},
    ],
)
def test_each_of_the_four_basis_keys_makes_a_field_stale(change: dict[str, Any]) -> None:
    assert _stale(**change) is True


def test_a_missing_prompt_version_is_compared_like_any_other_value() -> None:
    no_prompt = field(content=A, profile_version=1)
    assert is_stale(no_prompt, Basis(content_id=A, profile_version=1)) is False
    assert is_stale(no_prompt, Basis(content_id=A, profile_version=1, prompt_version="p1")) is True


# -- place_field -----------------------------------------------------------------------------------


class Slot:
    """The ``fields`` and ``proposals`` of a record, with a short way to place values."""

    def __init__(self) -> None:
        self.fields: dict[str, FieldValue] = {}
        self.proposals: dict[str, list[FieldValue]] = {}

    def place(self, new: FieldValue, name: str = "title") -> bool:
        return place_field(self.fields, self.proposals, name, new)

    def value(self, name: str = "title") -> Any:
        return self.fields[name].value

    def proposed(self, name: str = "title") -> list[Any]:
        return [proposal.value for proposal in self.proposals.get(name, [])]


def test_the_first_value_becomes_the_value() -> None:
    slot = Slot()
    assert slot.place(field("A", content=A)) is True
    assert slot.value() == "A" and slot.proposals == {}


def test_a_model_value_replaces_a_weaker_or_equal_one() -> None:
    slot = Slot()
    slot.place(field("weak", "filename", content=A))
    assert slot.place(field("strong", "fulltext", content=A)) is True
    assert slot.value() == "strong"
    assert slot.place(field("equal", "fulltext", content=A, producer="other")) is True
    assert slot.value() == "equal"
    assert slot.proposed() == ["weak", "strong"]  # replaced on the same bytes: kept as proposals


def test_a_replaced_value_from_other_bytes_is_dropped() -> None:
    slot = Slot()
    slot.place(field("old", "fulltext", content=A))
    assert slot.place(field("new", "fulltext", content=B)) is True
    assert slot.value() == "new" and slot.proposals == {}


def test_a_replaced_value_that_says_the_same_is_not_kept() -> None:
    slot = Slot()
    slot.place(field("same", "filename", content=A))
    slot.place(field("same", "fulltext", content=A))
    assert slot.value() == "same" and slot.proposals == {}


def test_a_migrated_value_a_stronger_reading_replaces_stays_as_a_proposal() -> None:
    slot = Slot()
    slot.place(field("1.x title", "migrated_1x", content=A, producer="telcontar-1.x"))
    slot.place(field("embedded title", "embedded", content=A))
    assert slot.value() == "embedded title" and slot.proposed() == ["1.x title"]


def test_a_human_value_is_never_replaced_by_a_model() -> None:
    slot = Slot()
    slot.place(field("human", "human", content=A))
    assert slot.place(field("model", "fulltext", content=A)) is True  # recorded as a proposal
    assert slot.value() == "human"
    assert slot.proposed() == ["model"]
    # Not even from other bytes, a newer time or a better model.
    slot.place(field("newer", "fulltext", content=B, producer="better", at="2027-01-01T00:00:00Z"))
    assert slot.value() == "human"
    assert slot.proposed() == ["model", "newer"]


def test_a_stronger_old_source_on_the_same_content_keeps_the_value() -> None:
    slot = Slot()
    slot.place(field("full", "fulltext", content=A))
    assert slot.place(field("guess", "local_llm", content=A)) is True
    assert slot.value() == "full"
    assert slot.proposed() == ["guess"]


def test_a_value_from_other_bytes_replaces_even_a_stronger_old_source() -> None:
    slot = Slot()
    slot.place(field("full", "fulltext", content=A))
    slot.place(field("guess", "local_llm", content=B))
    assert slot.value() == "guess" and slot.proposals == {}


def test_a_new_human_value_replaces_an_old_human_value_and_keeps_it_as_a_proposal() -> None:
    slot = Slot()
    slot.place(field("first", "human", content=A, producer="user@1"))
    assert slot.place(field("second", "human", content=A, producer="user@1")) is True
    assert slot.value() == "second"
    assert slot.proposed() == ["first"]
    assert slot.proposals["title"][0].source is FieldSource.human


def test_a_human_value_replaces_a_model_value_without_a_proposal() -> None:
    slot = Slot()
    slot.place(field("model", "fulltext", content=A))
    slot.place(field("human", "human", content=A))
    assert slot.value() == "human" and slot.proposals == {}


def test_a_proposal_that_agrees_with_the_value_is_not_a_competitor() -> None:
    slot = Slot()
    slot.place(field("same", "human", content=A))
    assert slot.place(field("same", "fulltext", content=A)) is False
    assert slot.proposals == {}
    # And when the human arrives later and picks the model's value, that proposal goes.
    other = Slot()
    other.place(field("x", "fulltext", content=A))
    other.place(field("y", "local_llm", content=A))  # proposal
    other.place(field("y", "human", content=A))
    assert other.value() == "y" and other.proposals == {}


def test_the_same_value_again_is_a_no_op_even_with_a_new_time() -> None:
    slot = Slot()
    slot.place(field("A", content=A, at="2026-12-05T09:00:00.000Z"))
    snapshot = {name: value.model_copy(deep=True) for name, value in slot.fields.items()}
    assert slot.place(field("A", content=A, at="2026-12-06T09:00:00.000Z")) is False
    assert slot.fields == snapshot
    assert slot.fields["title"].at == "2026-12-05T09:00:00.000Z"


def test_a_change_of_confidence_or_evidence_is_not_a_no_op() -> None:
    slot = Slot()
    slot.place(field("A", content=A, confidence=0.5))
    assert slot.place(field("A", content=A, confidence=0.6)) is True
    assert slot.fields["title"].confidence == 0.6
    quote = Evidence(fragment=f"{A}#page=1", quote="q")
    assert slot.place(field("A", content=A, confidence=0.6, evidence=[quote])) is True


def test_proposals_are_deduplicated_by_producer_and_value() -> None:
    slot = Slot()
    slot.place(field("keep", "human", content=A))
    slot.place(field("p", "fulltext", content=A, producer="m1", confidence=0.5))
    slot.place(field("p", "fulltext", content=A, producer="m2"))  # other producer: its own entry
    assert [p.producer for p in slot.proposals["title"]] == ["m1", "m2"]
    # Same producer and value, new details: replaces the old entry and moves to the end.
    assert slot.place(field("p", "fulltext", content=A, producer="m1", confidence=0.7)) is True
    assert [(p.producer, p.confidence) for p in slot.proposals["title"]] == [
        ("m2", 0.9),
        ("m1", 0.7),
    ]
    # Same producer and value, only the time differs: nothing changes.
    assert (
        slot.place(
            field(
                "p", "fulltext", content=A, producer="m1", confidence=0.7, at="2027-01-01T00:00:00Z"
            )
        )
        is False
    )
    assert len(slot.proposals["title"]) == 2


def test_proposal_values_that_differ_only_in_json_type_are_different() -> None:
    slot = Slot()
    slot.place(field("keep", "human", content=A))
    for value in (1, True, 1.0, "1"):
        slot.place(field(value, "fulltext", content=A, producer="m"))
    assert len(slot.proposals["title"]) == 4


def test_only_the_newest_five_proposals_are_kept() -> None:
    slot = Slot()
    slot.place(field("keep", "human", content=A))
    for index in range(MAX_PROPOSALS + 3):
        slot.place(field(f"v{index}", "fulltext", content=A, producer="m"))
    assert slot.proposed() == [f"v{index}" for index in range(3, MAX_PROPOSALS + 3)]


def test_each_field_has_its_own_proposals() -> None:
    slot = Slot()
    slot.place(field("t", "human", content=A), "title")
    slot.place(field("a", "human", content=A), "author")
    slot.place(field("t2", "fulltext", content=A), "title")
    assert set(slot.proposals) == {"title"}
    assert slot.value("author") == "a"
