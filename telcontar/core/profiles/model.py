"""The header of a profile (``specs/profiles.md``): one Pydantic model, both the validator and the
source of the committed ``schema-v1.json``.

Every key the spec mentions exists now, so the later phases (34-36) read keys that are already
valid and never need a ``schema: 2``. Only ``schema``, ``id`` and ``version`` are required: a
profile that ``extends`` another one states just what it changes.

Labels and descriptions are a plain string (the same in every language) or a ``{en, fr, de}``
map; a missing language falls back to English, then to the id (``label_text``).
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from telcontar.core.provenance import FieldSource
from telcontar.core.userconfig import Language

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Translations(_Strict):
    en: str | None = None
    fr: str | None = None
    de: str | None = None


Label = str | Translations


class DocumentType(_Strict):
    id: Slug
    label: Label | None = None
    description: Label | None = None


class FieldDef(_Strict):
    """One extraction field. ``version`` is bumped by hand when the *meaning* of the field changes
    (ADR-33): it is what a stored value's ``basis.profile_version`` is compared with."""

    required: bool = False
    importance: int = Field(default=1, ge=0)
    evidence_required: bool = False
    version: int = Field(default=1, ge=1)
    label: Label | None = None
    description: Label | None = None


class Naming(_Strict):
    pattern: str | None = None
    max_length: int | None = Field(default=None, ge=1)


THRESHOLDS = {"reference": 0.75, "useful": 0.5, "contextual": 0.2}
"""From which value each capitalisation disposition starts, when the profile does not say."""


class Capitalisation(_Strict):
    durable: list[str] = Field(default_factory=list)
    dispositions: dict[str, float] = Field(default_factory=dict)

    @field_validator("dispositions")
    @classmethod
    def _thresholds(cls, value: dict[str, float]) -> dict[str, float]:
        """From which value each disposition starts; below the last one: no value."""
        order = list({**THRESHOLDS, **value}.values())
        if len(order) != len(THRESHOLDS) or order != sorted(order, reverse=True):
            raise ValueError("dispositions are reference >= useful >= contextual")
        if any(not 0 <= v <= 1 for v in order):
            raise ValueError("a threshold is between 0 and 1")
        return value


class ProfileDoc(BaseModel):
    """The validated front matter of one profile file (before ``extends`` is applied)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: Literal[1] = Field(alias="schema")
    id: Slug
    version: int = Field(ge=1)
    label: Label | None = None
    description: Label | None = None
    extends: Slug | None = None
    document_types: list[DocumentType] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    salient_actor_cap: int | None = Field(default=None, ge=1)
    fields: dict[str, FieldDef] = Field(default_factory=dict)
    source_weights: dict[FieldSource, Annotated[float, Field(ge=0, le=1)]] = Field(
        default_factory=dict
    )
    naming: Naming | None = None
    domain_concept_types: list[str] = Field(default_factory=list)
    ku_types: list[str] = Field(default_factory=list)
    capitalisation: Capitalisation | None = None
    expected_documents: list[str] = Field(default_factory=list)
    taxonomy_templates: list[str] = Field(default_factory=list)
    synthesis_template: str | None = None

    @model_validator(mode="after")
    def _unique_type_ids(self) -> ProfileDoc:
        ids = [item.id for item in self.document_types]
        if len(ids) != len(set(ids)):
            raise ValueError("document type ids must be unique")
        return self


def label_text(label: Label | None, lang: Language | None, fallback: str) -> str:
    """The text of a label in ``lang``: a plain string as is; else ``lang``, then English, then
    ``fallback`` (the id)."""
    if isinstance(label, str):
        return label
    if label is not None:
        for code in (lang, "en"):
            text = getattr(label, code, None) if code else None
            if text:
                return str(text)
    return fallback


def schema_text() -> str:
    """The JSON Schema of the header, as committed in ``schema-v1.json`` (a test compares them)."""
    schema = ProfileDoc.model_json_schema(by_alias=True)
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
