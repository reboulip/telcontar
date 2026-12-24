"""``DocId`` and ``ContentId``: strict, validated identifier types for records."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from telcontar.core.ids import ContentId, DocId, new_ulid
from tests.support.documents import content_id
from tests.support.repository import counter_ids

DOC = TypeAdapter(DocId)
CONTENT = TypeAdapter(ContentId)


def test_a_canonical_ulid_is_a_doc_id() -> None:
    for ulid in (new_ulid(), counter_ids().new(), "01ARZ3NDEKTSV4RRFFQ69G5FAV"):
        assert DOC.validate_python(ulid) == ulid


@pytest.mark.parametrize(
    "bad",
    [
        "01arz3ndektsv4rrffq69g5fav",  # lower case is not normalised
        "01ARZ3NDEKTSV4RRFFQ69G5FA",  # 25 characters
        "01ARZ3NDEKTSV4RRFFQ69G5FAVX",  # 27 characters
        "01ARZ3NDEKTSV4RRFFQ69G5FAI",  # I is not in the alphabet
        "81ARZ3NDEKTSV4RRFFQ69G5FAV",  # the timestamp would overflow 48 bits
        " 01ARZ3NDEKTSV4RRFFQ69G5FAV",
        "",
        "sha256:" + "0" * 64,
    ],
)
def test_a_doc_id_rejects_what_is_not_a_canonical_ulid(bad: str) -> None:
    with pytest.raises(ValidationError):
        DOC.validate_python(bad)


@pytest.mark.parametrize("bad", [None, 12, ["01ARZ3NDEKTSV4RRFFQ69G5FAV"]])
def test_a_doc_id_must_be_a_string(bad: Any) -> None:
    with pytest.raises(ValidationError):
        DOC.validate_python(bad)


def test_a_sha256_content_id_is_valid() -> None:
    digest = content_id("abc")
    assert CONTENT.validate_python(digest) == digest
    assert digest.startswith("sha256:") and len(digest) == len("sha256:") + 64


@pytest.mark.parametrize(
    "bad",
    [
        "sha256:" + "A" * 64,  # upper-case hex
        "sha256:" + "a" * 63,
        "sha256:" + "a" * 65,
        "a" * 64,  # a bare digest has no prefix
        "sha1:" + "a" * 64,
        "SHA256:" + "a" * 64,
        "sha256:" + "g" * 64,
        "sha256:" + "a" * 64 + "\n",
        "",
    ],
)
def test_a_content_id_rejects_what_is_not_sha256_lower_hex(bad: str) -> None:
    with pytest.raises(ValidationError):
        CONTENT.validate_python(bad)


def test_the_types_work_as_model_fields_and_do_not_change_the_value() -> None:
    class Ref(BaseModel):
        doc: DocId
        content: ContentId

    ref = Ref(doc=new_ulid(), content=content_id(1))
    assert Ref.model_validate(ref.model_dump()) == ref
    with pytest.raises(ValidationError) as caught:
        Ref(doc="nope", content=content_id(1))
    assert "doc" in str(caught.value)
