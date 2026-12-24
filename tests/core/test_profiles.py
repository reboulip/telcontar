"""Profiles v2: the header model and its schema, the loader, ``extends``, and the built-ins."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles import (
    Profile,
    builtin_ids,
    dump_document,
    label_text,
    load_profile,
    parse_document,
    schema_text,
)
from telcontar.core.profiles.loader import MAX_BYTES
from telcontar.core.profiles.model import Translations
from telcontar.core.provenance import DEFAULT_WEIGHTS, FieldSource
from telcontar.core.repository.layout import Layout

SCHEMA_FILE = Path(__file__).parents[2] / "telcontar/core/profiles/schema-v1.json"
BUILTINS = ("generic", "is_it_project", "personal_files", "research_papers")


def doc(header: str, body: str = "") -> str:
    return f"---\n{header.strip()}\n---\n{body}"


MINIMAL = """
schema: 1
id: mine
version: 1
document_types:
  - { id: memo }
"""


def invalid(text: str) -> TctError:
    with pytest.raises(TctError) as caught:
        parse_document(text, "t.md")
    assert caught.value.code == ErrorCode.profile_validation
    return caught.value


def pointers(error: TctError) -> list[str]:
    return [item["pointer"] for item in error.data["errors"]]


# -- schema and built-ins ------------------------------------------------------------------------


def test_the_committed_schema_is_the_one_the_model_generates() -> None:
    assert SCHEMA_FILE.read_text(encoding="utf-8") == schema_text(), (
        'regenerate with: uv run python -c "from telcontar.core.profiles import schema_text; '
        "open('telcontar/core/profiles/schema-v1.json','w',encoding='utf-8',newline='\\n')"
        '.write(schema_text())"'
    )


def test_the_builtin_ids() -> None:
    assert builtin_ids() == tuple(sorted(BUILTINS))


@pytest.mark.parametrize("name", BUILTINS)
def test_a_builtin_validates_against_the_schema_and_round_trips(name: str) -> None:
    text = (Path(__file__).parents[2] / f"telcontar/profiles/{name}.md").read_text(encoding="utf-8")
    first, body, raw = parse_document(text, name)
    jsonschema.Draft202012Validator(json.loads(SCHEMA_FILE.read_text("utf-8"))).validate(raw)
    again, again_body, _ = parse_document(dump_document(first, body), name)
    assert (again, again_body) == (first, body)
    assert first.document_types and first.id == name


@pytest.mark.parametrize("name", BUILTINS)
def test_every_builtin_type_has_a_label_in_every_language(name: str) -> None:
    profile = load_profile(name)
    for item in profile.doc.document_types:
        assert label_text(item.label, "fr", item.id) != item.id
        assert label_text(item.label, "de", item.id) != item.id  # falls back to English
    assert profile.label("de") != name


def test_generic_is_a_neutral_default() -> None:
    generic = load_profile("generic")
    assert generic.document_type_ids() == (
        "report", "minutes", "presentation", "spreadsheet", "correspondence", "contract",
        "invoice", "form", "other",
    )  # fmt: skip
    assert generic.required_fields() == ("title", "type", "summary")
    assert generic.doc.domain_concept_types == []


def test_is_it_project_keeps_its_1x_types_and_gains_the_2x_keys() -> None:
    profile = load_profile("is_it_project")
    assert "releve_de_decision" in profile.document_type_ids()
    assert "purpose" in profile.required_fields() and "provenance" not in profile.doc.fields
    assert profile.doc.ku_types == ["architecture_principle", "risk"]
    assert profile.doc.capitalisation is not None
    assert profile.doc.capitalisation.dispositions["reference"] == 0.75


# -- accessors -----------------------------------------------------------------------------------


def test_field_accessors_follow_the_header(tmp_path: Path) -> None:
    header = (
        MINIMAL
        + """
fields:
  title: { required: true, importance: 3 }
  date: { importance: 2, version: 3 }
source_weights: { filename: 0.1 }
"""
    )
    profile = load_profile_from_text(header, tmp_path)
    assert profile.required_fields() == ("title",)
    assert (profile.importance("title"), profile.importance("date"), profile.importance("x")) == (
        3,
        2,
        1,
    )
    assert (profile.field_version("title"), profile.field_version("date")) == (1, 3)
    assert profile.field_version("gone") is None  # a value stored under it would be stale
    weights = profile.weights()
    assert weights[FieldSource.filename] == 0.1
    assert weights[FieldSource.human] == DEFAULT_WEIGHTS[FieldSource.human]


def test_label_fallbacks() -> None:
    assert label_text("same", "fr", "id") == "same"
    assert label_text(Translations(en="E", fr="F"), "fr", "id") == "F"
    assert label_text(None, "fr", "id") == "id"
    translated = parse_document(doc(MINIMAL + "label: { en: E }"))[0].label
    assert label_text(translated, "de", "id") == "E"
    assert (
        label_text(parse_document(doc(MINIMAL + "label: { fr: F }"))[0].label, "de", "id") == "id"
    )


# -- parsing and errors --------------------------------------------------------------------------


def test_bom_and_crlf_are_accepted() -> None:
    text = "﻿" + doc(MINIMAL, "## Rules\n\n- one\n").replace("\n", "\r\n")
    parsed, body, _ = parse_document(text)
    assert parsed.id == "mine" and body == "## Rules\n\n- one"


def test_a_file_without_front_matter_is_refused() -> None:
    assert pointers(invalid("# just markdown")) == [""]
    assert pointers(invalid("---\nschema: 1\n")) == [""]  # never closed


def test_yaml_syntax_errors_carry_a_position() -> None:
    error = invalid(doc("schema: 1\nid: [unclosed"))
    assert error.data["errors"][0]["pointer"] == "" and error.data["errors"][0]["line"] >= 2


def test_anchors_and_aliases_are_refused() -> None:
    error = invalid(doc(MINIMAL + "roles: &r [a]\nko: *r"))
    assert "anchors and aliases" in error.message


def test_a_profile_over_one_mebibyte_is_refused() -> None:
    assert "1 MiB" in invalid(doc(MINIMAL, "x" * MAX_BYTES)).message


def test_a_header_that_is_not_a_mapping_is_refused() -> None:
    assert pointers(invalid(doc("- a\n- b"))) == [""]


def test_errors_are_json_pointers_into_the_header() -> None:
    bad = doc(MINIMAL + "fields:\n  title: { importance: -1 }\nsalient_actor_cap: 0")
    assert sorted(pointers(invalid(bad))) == ["/fields/title/importance", "/salient_actor_cap"]


def test_a_bad_translated_label_points_at_the_language_key() -> None:
    bad = doc(
        "schema: 1\nid: mine\nversion: 1\ndocument_types:\n  - { id: memo, label: { xx: Memo } }"
    )
    assert pointers(invalid(bad)) == ["/document_types/0/label/xx"]


def test_missing_required_keys_name_the_key() -> None:
    error = invalid(doc("schema: 1\nversion: 1"))
    assert pointers(error) == [""] and "'id' is required" in error.message


def test_unknown_keys_and_bad_ids_are_refused() -> None:
    assert pointers(invalid(doc(MINIMAL + "surprise: 1"))) == ["/surprise"]
    assert pointers(invalid(doc(MINIMAL.replace("id: mine", "id: Not-An-Id")))) == ["/id"]
    assert pointers(invalid(doc(MINIMAL.replace("schema: 1", "schema: 2")))) == ["/schema"]
    assert pointers(invalid(doc(MINIMAL + "source_weights: { nonsense: 0.5 }"))) == [
        "/source_weights/nonsense"
    ]
    assert pointers(invalid(doc(MINIMAL + "source_weights: { path: 1.5 }"))) == [
        "/source_weights/path"
    ]


def test_pointer_segments_are_escaped() -> None:
    error = invalid(doc(MINIMAL + "fields:\n  'a/b~c': { importance: -1 }"))
    assert pointers(error) == ["/fields/a~1b~0c/importance"]


def test_duplicate_type_ids_are_refused() -> None:
    twice = "schema: 1\nid: mine\nversion: 1\ndocument_types:\n  - { id: memo }\n  - { id: memo }"
    assert "unique" in invalid(doc(twice)).message


def test_yaml_booleans_in_an_id_are_an_error_not_a_silent_change() -> None:
    bad = doc(MINIMAL.replace("{ id: memo }", "{ id: no }"))
    assert pointers(invalid(bad)) == ["/document_types/0/id"]
    quoted, _, _ = parse_document(doc(MINIMAL.replace("{ id: memo }", '{ id: "no" }')))
    assert parse_document(dump_document(quoted))[0] == quoted  # dumped with its quotes


def test_an_error_lists_at_most_fifty_problems() -> None:
    many = "\n".join(f"  f{n}: {{ importance: -1 }}" for n in range(80))
    error = invalid(doc(MINIMAL + "fields:\n" + many))
    assert len(error.data["errors"]) == 50 and "and 79 more" in error.message


# -- inheritance and the local profile -----------------------------------------------------------


def load_profile_from_text(text: str, root: Path) -> Profile:
    """Write ``text`` as the local profile of a base at ``root`` and load it."""
    path = Layout(root).profile_md
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.startswith("---") else doc(text), encoding="utf-8")
    return load_profile("local", root=root)


def test_a_local_profile_extends_a_builtin_and_validates_both_sets_of_types(tmp_path: Path) -> None:
    profile = load_profile_from_text(
        "schema: 1\nid: mine\nversion: 2\nextends: is_it_project\n"
        "document_types:\n  - { id: steering_minutes, label: { fr: COPIL } }\n",
        tmp_path,
    )
    parent = load_profile("is_it_project")
    assert profile.document_type_ids() == (*parent.document_type_ids(), "steering_minutes")
    assert profile.lineage == ("is_it_project", "mine") and profile.id == "mine"
    assert profile.version == 2  # the child's own, not the parent's


def test_a_child_that_sets_nothing_keeps_the_parents_values(tmp_path: Path) -> None:
    child = "schema: 1\nid: mine\nversion: 1\nextends: is_it_project\n"
    profile = load_profile_from_text(child, tmp_path)
    parent = load_profile("is_it_project")
    assert profile.doc.salient_actor_cap == parent.doc.salient_actor_cap == 5
    assert profile.doc.fields == parent.doc.fields and profile.doc.roles == parent.doc.roles


def test_maps_merge_by_key_lists_by_id_and_strings_by_union(tmp_path: Path) -> None:
    child = """
schema: 1
id: mine
version: 1
extends: generic
document_types:
  - { id: report, description: "My reports" }
  - { id: memo }
roles: [sponsor, author]
fields:
  summary: { importance: 5 }
  title: { version: 2 }
"""
    profile = load_profile_from_text(child, tmp_path)
    types = {item.id: item for item in profile.doc.document_types}
    assert list(types)[0] == "report" and list(types)[-1] == "memo"  # parent order, new id last
    assert types["report"].description == "My reports"
    assert types["report"].label == load_profile("generic").doc.document_types[0].label  # kept
    assert profile.doc.roles == ["author", "mentioned", "sponsor"]
    assert profile.importance("summary") == 5 and profile.doc.fields["summary"].required is True
    assert profile.field_version("title") == 2 and profile.doc.fields["title"].importance == 3


def test_bodies_concatenate_parent_first(tmp_path: Path) -> None:
    text = doc("schema: 1\nid: mine\nversion: 1\nextends: generic", "## Mine\n\n- local rule\n")
    profile = load_profile_from_text(text, tmp_path)
    assert profile.body.index("## Rules") < profile.body.index("## Mine")


def test_a_local_profile_may_not_extend_another_local_one_or_a_stranger(tmp_path: Path) -> None:
    for target in ("local", "nope"):
        with pytest.raises(TctError) as caught:
            load_profile_from_text(f"schema: 1\nid: mine\nversion: 1\nextends: {target}", tmp_path)
        assert caught.value.code == ErrorCode.profile_validation


def test_a_merged_profile_with_no_document_type_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TctError) as caught:
        load_profile_from_text("schema: 1\nid: mine\nversion: 1", tmp_path)
    assert pointers(caught.value) == ["/document_types"]


def test_unknown_builtin_and_missing_local_profile() -> None:
    with pytest.raises(TctError) as caught:
        load_profile("nope")
    assert caught.value.code == ErrorCode.profile_validation and "generic" in caught.value.hint
    with pytest.raises(TctError) as missing:
        load_profile("local", root=Path("/nonexistent-base"))
    assert missing.value.code == ErrorCode.profile_validation
    with pytest.raises(TctError) as rootless:
        load_profile("local")
    assert rootless.value.code == ErrorCode.invalid_argument


def test_a_local_profile_with_bad_utf8_is_refused(tmp_path: Path) -> None:
    path = Layout(tmp_path).profile_md
    path.parent.mkdir(parents=True)
    path.write_bytes(b"---\nschema: 1\n\xff\n---\n")
    with pytest.raises(TctError) as caught:
        load_profile("local", root=tmp_path)
    assert caught.value.code == ErrorCode.profile_validation
