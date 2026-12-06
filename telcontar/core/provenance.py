"""Field provenance: where a value came from, how far to trust it, and which value wins.

Every metadata field of a document stores its value together with its provenance (MEC-04): the
``source`` (filename, embedded metadata, an excerpt, the full text, a local model, a human, a 1.x
import), the ``producer`` that made it, a ``confidence``, the ``evidence`` and the ``basis`` it was
derived from. The basis lets the core compute staleness without storing a flag.

This module holds the models and two pure pieces of policy:

* ``place_field`` decides what happens when a new value arrives for a field that may already have
  one (the rules are in its docstring). A human value is never overwritten by a model: the model's
  value is kept as a competing *proposal* instead.
* ``is_stale`` compares a field's basis with the current one.

The repositories in ``documents.py`` apply ``place_field`` to records; nothing here touches disk.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from telcontar.core.clock import parse_iso
from telcontar.core.errors import TctError
from telcontar.core.ids import ContentId

MAX_PROPOSALS = 5
"""Competing proposals kept per field (the newest ones)."""


class FieldSource(StrEnum):
    """Where a field value comes from (``specs/document-state.md``, "Provenance per field")."""

    filename = "filename"
    path = "path"
    embedded = "embedded"
    excerpt = "excerpt"
    fulltext = "fulltext"
    local_classifier = "local_classifier"
    local_llm = "local_llm"
    human = "human"
    migrated_1x = "migrated_1x"


DEFAULT_WEIGHTS: Mapping[FieldSource, float] = MappingProxyType(
    {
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
)
"""Default reliability weight of each source (MEC-05). The profile may override them later."""

LOCATION_SOURCES: frozenset[FieldSource] = frozenset({FieldSource.filename, FieldSource.path})
"""Sources deduced from where a file is: their fields belong to the document record, not to the
content record (two copies of one file have the same content but different names)."""


class StoredModel(BaseModel):
    """Base of every stored model: unknown keys survive a round trip (a newer writer's fields)."""

    model_config = ConfigDict(extra="allow")


class Evidence(StoredModel):
    """A quote that backs a value: ``fragment`` is ``sha256:...#page=1``-style, ``quote`` the text."""

    fragment: str
    quote: str


class Basis(StoredModel):
    """What a value was derived from. A field is stale when the current basis differs."""

    content_id: ContentId
    profile_version: int | None = None
    taxonomy_version: int | None = None
    prompt_version: str | None = None


def _not_finite(value: Any) -> bool:
    """True if a JSON value holds NaN or an infinity (not valid JSON)."""
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, list):
        return any(_not_finite(item) for item in value)
    if isinstance(value, dict):
        return any(_not_finite(item) for item in value.values())
    return False


class FieldValue(StoredModel):
    """One value of one field, with its provenance."""

    value: JsonValue
    source: FieldSource
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[Evidence] = Field(default_factory=list)
    basis: Basis
    producer: str = Field(min_length=1)
    at: str

    @field_validator("value")
    @classmethod
    def _value_is_finite(cls, value: JsonValue) -> JsonValue:
        if _not_finite(value):
            raise ValueError("NaN and infinity are not JSON values")
        return value

    @field_validator("at")
    @classmethod
    def _at_is_iso(cls, value: str) -> str:
        try:
            parse_iso(value)
        except TctError as exc:
            raise ValueError(exc.message) from exc
        return value

    @model_validator(mode="after")
    def _human_is_certain(self) -> Self:
        if self.source is FieldSource.human and self.confidence != 1.0:
            raise ValueError("a human value has confidence 1.0")
        return self


def strength(field: FieldValue, weights: Mapping[FieldSource, float] = DEFAULT_WEIGHTS) -> float:
    """The reliability weight of a value's source."""
    return weights[field.source]


def is_stale(field: FieldValue, current: Basis) -> bool:
    """True if any of the four basis keys differs from the current basis.

    The comparison is plain inequality, ``None`` included: a field produced with no prompt version
    is stale once a prompt version exists. The staleness flag is never stored.
    """
    old = field.basis
    return (
        old.content_id != current.content_id
        or old.profile_version != current.profile_version
        or old.taxonomy_version != current.taxonomy_version
        or old.prompt_version != current.prompt_version
    )


# -- placing a value -----------------------------------------------------------------------------


def _dump(model: BaseModel, **options: Any) -> dict[str, Any]:
    return model.model_dump(mode="json", by_alias=True, **options)


def _value_key(value: JsonValue) -> str:
    """A canonical text of a JSON value (so ``1``, ``1.0`` and ``true`` stay different)."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _same_but_at(first: FieldValue, second: FieldValue) -> bool:
    return _dump(first, exclude={"at"}) == _dump(second, exclude={"at"})


def _snapshot(
    fields: dict[str, FieldValue], proposals: dict[str, list[FieldValue]], name: str
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    current = fields.get(name)
    return (
        None if current is None else _dump(current),
        [_dump(proposal) for proposal in proposals.get(name, [])],
    )


def _propose(proposals: dict[str, list[FieldValue]], name: str, value: FieldValue) -> None:
    """Add a competing value: one per ``(producer, value)``, the newest ``MAX_PROPOSALS`` kept."""
    key = (value.producer, _value_key(value.value))
    kept = []
    for existing in proposals.get(name, []):
        if (existing.producer, _value_key(existing.value)) == key:
            if _same_but_at(existing, value):
                return  # already there: leave the list as it is
            continue  # the new one replaces it, as the newest entry
        kept.append(existing)
    kept.append(value)
    proposals[name] = kept[-MAX_PROPOSALS:]


def _adopt(
    fields: dict[str, FieldValue],
    proposals: dict[str, list[FieldValue]],
    name: str,
    value: FieldValue,
) -> None:
    """Make ``value`` the value of the field. A proposal that says the same is no longer a
    competitor, so it goes."""
    fields[name] = value
    key = _value_key(value.value)
    remaining = [p for p in proposals.get(name, []) if _value_key(p.value) != key]
    if remaining:
        proposals[name] = remaining
    else:
        proposals.pop(name, None)


def place_field(
    fields: dict[str, FieldValue],
    proposals: dict[str, list[FieldValue]],
    name: str,
    new: FieldValue,
) -> bool:
    """Apply a new value for field ``name`` to ``fields`` and ``proposals``, in place.

    Return True if anything changed. The rules:

    * No current value: the new value becomes the value.
    * Identical to the current value, ``at`` aside: nothing changes (so a rescan never rewrites).
    * New value from a human: it becomes the value; a current human value moves to ``proposals``.
    * Current value from a human, new value from anything else: the new value goes to
      ``proposals`` (unless it says the same as the human value).
    * Otherwise, if the current source is strictly stronger than the new one and both rest on the
      same ``basis.content_id``: the new value goes to ``proposals``. A value derived from other
      bytes replaces it.
    * Otherwise the new value replaces the current one. If both rest on the same
      ``basis.content_id`` the replaced value is kept in ``proposals`` (a migrated 1.x reading, for
      instance, is not lost when a scan finds a stronger one); a value derived from other bytes is
      dropped.

    ``proposals[name]`` holds one entry per ``(producer, value)`` and at most ``MAX_PROPOSALS``.
    """
    before = _snapshot(fields, proposals, name)
    current = fields.get(name)
    if current is None:
        _adopt(fields, proposals, name, new)
    elif _same_but_at(current, new):
        pass
    elif new.source is FieldSource.human:
        if current.source is FieldSource.human:
            _propose(proposals, name, current)
        _adopt(fields, proposals, name, new)
    elif current.source is FieldSource.human or (
        strength(current) > strength(new) and current.basis.content_id == new.basis.content_id
    ):
        if _value_key(new.value) != _value_key(current.value):
            _propose(proposals, name, new)
    else:
        if current.basis.content_id == new.basis.content_id:
            _propose(proposals, name, current)
        _adopt(fields, proposals, name, new)
    return before != _snapshot(fields, proposals, name)
