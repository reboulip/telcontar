"""``convert_toml``: the three 1.x profiles become valid, faithful 2.x profiles."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles import convert_toml, dump_document, parse_document

FIXTURES = Path(__file__).parents[1] / "fixtures/profiles-1x"
NAMES = ("is_it_project", "personal_files", "research_papers")


@pytest.mark.parametrize("name", NAMES)
def test_a_1x_profile_converts_to_a_valid_profile_that_round_trips(name: str) -> None:
    doc, body, _ = parse_document(convert_toml(FIXTURES / f"{name}.toml"), name)
    again, again_body, _ = parse_document(dump_document(doc, body), name)
    assert (again, again_body) == (doc, body)


@pytest.mark.parametrize("name", NAMES)
def test_the_conversion_keeps_types_roles_and_required_fields(name: str) -> None:
    old = tomllib.loads((FIXTURES / f"{name}.toml").read_text(encoding="utf-8"))
    doc, body, _ = parse_document(convert_toml(FIXTURES / f"{name}.toml"), name)
    assert doc.id == old["name"] and doc.version == 1
    assert [t.id for t in doc.document_types] == [t["id"] for t in old["document_types"]]
    assert [t.label for t in doc.document_types] == [t["label"] for t in old["document_types"]]
    assert doc.roles == old["entities"]["role_taxonomy"]
    assert doc.salient_actor_cap == old["entities"]["salient_cap"]
    renamed = lambda f: "purpose" if f == "provenance" else f  # noqa: E731
    required = {renamed(f) for f in old["extraction"]["required"]} | {"type"}
    assert {n for n, f in doc.fields.items() if f.required} == required
    assert all(doc.fields[n].importance == 3 for n in required)
    optional = {renamed(f) for f in old["extraction"]["optional"]}
    assert optional <= set(doc.fields) and not any(doc.fields[n].required for n in optional)
    assert "provenance" not in doc.fields
    assert "## Synthesis" in body and "## Naming" in body
    assert doc.synthesis_template and doc.synthesis_template.startswith("# ")


def test_the_converter_leaves_the_1x_output_plumbing_out() -> None:
    text = convert_toml(FIXTURES / "is_it_project.toml")
    for dropped in ("sinks", "kinds", "convention", "local_markdown"):
        assert dropped not in text


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "p.toml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "text",
    [
        "this is not toml [",
        'description = "no name"\n[[document_types]]\nid = "a"\n',
        'name = "x"\n',
        'name = "x"\n[[document_types]]\nlabel = "no id"\n',
        'name = "x"\n[[document_types]]\nid = "a"\n[[document_types]]\nid = "a"\n',
        'name = "Not A Slug"\n[[document_types]]\nid = "a"\n',
    ],
)
def test_an_unusable_1x_file_is_an_invalid_argument(tmp_path: Path, text: str) -> None:
    with pytest.raises(TctError) as caught:
        convert_toml(write(tmp_path, text))
    assert caught.value.code == ErrorCode.invalid_argument


def test_a_missing_file_is_an_error_not_a_crash(tmp_path: Path) -> None:
    with pytest.raises((TctError, OSError)):
        convert_toml(tmp_path / "absent.toml")
