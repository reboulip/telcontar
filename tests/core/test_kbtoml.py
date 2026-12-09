"""``kb.toml`` schema v1: identity, defaults, unknown keys, errors."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import new_ulid
from telcontar.core.repository.kbtoml import (
    SCHEMA_VERSION,
    KbSettings,
    create_kb_toml,
    read_kb_toml,
    update_kb_toml,
)
from telcontar.core.repository.layout import Layout
from telcontar.core.tomlfile import read_toml


@pytest.fixture
def layout(tmp_path: Path) -> Layout:
    return Layout(tmp_path / "base")


def _settings(**changes: object) -> KbSettings:
    values: dict[str, object] = {
        "kb_id": new_ulid(),
        "name": "Projet SIRH",
        "created": "2026-12-05T09:00:00.000Z",
        "profile": "is_it_project",
        "created_by": "2.0.0",
    }
    values.update(changes)
    return KbSettings(**values)  # type: ignore[arg-type]


def test_create_then_read_round_trips(layout: Layout) -> None:
    settings = _settings(lang="fr", cap_tokens=5000, warn_ratio=0.5)
    create_kb_toml(layout, settings)
    assert read_kb_toml(layout.kb_toml) == settings


def test_the_file_has_the_spec_keys_and_no_leftover(layout: Layout) -> None:
    settings = _settings()
    create_kb_toml(layout, settings)
    data = read_toml(layout.kb_toml)
    assert data == {
        "schema": 1,
        "id": settings.kb_id,
        "name": "Projet SIRH",
        "created": "2026-12-05T09:00:00.000Z",
        "profile": "is_it_project",
        "portable": False,
        "budget": {"cap_tokens": 0, "warn_ratio": 0.8},
        "tct": {"created_by": "2.0.0"},
    }
    assert [p.name for p in layout.tct.iterdir()] == ["kb.toml"]


def test_defaults_fill_the_optional_keys(layout: Layout) -> None:
    layout.tct.mkdir(parents=True)
    kb_id = new_ulid()
    layout.kb_toml.write_text(
        f'schema = 1\nid = "{kb_id}"\nname = "x"\ncreated = "2026-12-05T09:00:00Z"\n', "utf-8"
    )
    settings = read_kb_toml(layout.kb_toml)
    assert (settings.profile, settings.portable, settings.lang) == ("generic", False, None)
    assert (settings.cap_tokens, settings.warn_ratio, settings.created_by) == (0, 0.8, "")


def test_a_bom_from_notepad_is_accepted(layout: Layout) -> None:
    create_kb_toml(layout, _settings())
    layout.kb_toml.write_bytes(b"\xef\xbb\xbf" + layout.kb_toml.read_bytes())
    assert read_kb_toml(layout.kb_toml).name == "Projet SIRH"


def test_a_newer_schema_is_readable_not_an_error(layout: Layout) -> None:
    create_kb_toml(layout, _settings(schema=SCHEMA_VERSION + 1))
    assert read_kb_toml(layout.kb_toml).schema == SCHEMA_VERSION + 1


@pytest.mark.parametrize(
    "text",
    [
        "schema = 1\nname = 'x'\ncreated = 'c'\n",  # no id
        "schema = 1\nid = 'not-a-ulid'\nname = 'x'\ncreated = 'c'\n",
        "schema = 1\nid = '../../etc'\nname = 'x'\ncreated = 'c'\n",
        "id = '{id}'\nname = 'x'\ncreated = 'c'\n",  # no schema
        "schema = 0\nid = '{id}'\nname = 'x'\ncreated = 'c'\n",
        "schema = 'one'\nid = '{id}'\nname = 'x'\ncreated = 'c'\n",
        "schema = 1\nid = '{id}'\nname = 3\ncreated = 'c'\n",
        "schema = = 1\n",
    ],
)
def test_a_bad_file_is_kb_invalid(layout: Layout, text: str) -> None:
    layout.tct.mkdir(parents=True)
    layout.kb_toml.write_text(text.replace("{id}", new_ulid()), encoding="utf-8")
    with pytest.raises(TctError) as caught:
        read_kb_toml(layout.kb_toml)
    assert caught.value.code == ErrorCode.kb_invalid
    assert str(layout.kb_toml) in caught.value.hint


def test_unknown_keys_and_comments_survive_a_rewrite(layout: Layout) -> None:
    create_kb_toml(layout, _settings())
    text = layout.kb_toml.read_text(encoding="utf-8")
    layout.kb_toml.write_text(
        "# shared with the team\n" + text + "\n[future]\nkey = 'kept'\n", "utf-8"
    )
    update_kb_toml(layout.kb_toml, {"name": "Renamed"})
    rewritten = layout.kb_toml.read_text(encoding="utf-8")
    assert "# shared with the team" in rewritten
    assert "key = 'kept'" in rewritten
    assert read_kb_toml(layout.kb_toml).name == "Renamed"


def test_the_discovery_sample_is_read_and_clamped(layout: Layout) -> None:
    layout.tct.mkdir(parents=True)
    head = f'schema = 1\nid = "{new_ulid()}"\nname = "x"\ncreated = "2026-12-05T09:00:00Z"\n'
    layout.kb_toml.write_text(head, "utf-8")
    default = read_kb_toml(layout.kb_toml)
    assert (default.discovery_ratio, default.discovery_cap) == (0.10, 30)
    layout.kb_toml.write_text(head + "[discovery]\nsample_ratio = 0.25\nsample_cap = 12\n", "utf-8")
    chosen = read_kb_toml(layout.kb_toml)
    assert (chosen.discovery_ratio, chosen.discovery_cap) == (0.25, 12)
    layout.kb_toml.write_text(head + "[discovery]\nsample_ratio = 9\nsample_cap = 0\n", "utf-8")
    clamped = read_kb_toml(layout.kb_toml)
    assert (clamped.discovery_ratio, clamped.discovery_cap) == (1.0, 1)
