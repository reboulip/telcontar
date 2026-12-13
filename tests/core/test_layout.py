"""Where each kind of record lives under ``.tct/``."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import shard_of
from telcontar.core.repository.layout import KINDS, Layout, check_kind, shard_key


@pytest.fixture
def layout(tmp_path: Path) -> Layout:
    return Layout(tmp_path / "base")


def test_the_well_known_folders(layout: Layout) -> None:
    root = layout.root
    assert layout.tct == root / ".tct"
    assert layout.kb_toml == root / ".tct" / "kb.toml"
    assert layout.profile_md == root / ".tct" / "profile.md"
    assert layout.records == root / ".tct" / "records"
    assert layout.journal == root / ".tct" / "journal"
    assert layout.bin == root / ".tct" / "bin"
    assert layout.ignore_file == root / ".tctignore"


@pytest.mark.parametrize(
    ("kind", "folder"),
    [("doc", "docs"), ("content", "contents"), ("fragment", "fragments"), ("ku", "ku")],
)
def test_sharded_kinds_have_one_file_per_shard(layout: Layout, kind: str, folder: str) -> None:
    assert layout.file_for(kind, "3f") == layout.records / folder / "3f.jsonl"


@pytest.mark.parametrize(
    ("kind", "rel"),
    [
        ("concept", "graph/concepts.jsonl"),
        ("entity", "graph/entities.jsonl"),
        ("relation", "graph/relations.jsonl"),
        ("event", "graph/events.jsonl"),
        ("contradiction", "graph/contradictions.jsonl"),
        ("bundle", "bundles.jsonl"),
        ("placement", "placements.jsonl"),
        ("sheet", "sheet.jsonl"),
        ("discovery", "discovery.jsonl"),
    ],
)
def test_single_file_kinds_ignore_the_shard(layout: Layout, kind: str, rel: str) -> None:
    assert layout.file_for(kind) == layout.records / rel
    assert layout.file_for(kind, "3f") == layout.records / rel


def test_a_sharded_kind_needs_its_shard(layout: Layout) -> None:
    with pytest.raises(TctError) as caught:
        layout.file_for("doc")
    assert caught.value.code == ErrorCode.invalid_argument


def test_an_unknown_kind_is_refused(layout: Layout) -> None:
    for call in (lambda: layout.file_for("nope", "00"), lambda: check_kind("nope")):
        with pytest.raises(TctError) as caught:
            call()
        assert caught.value.code == ErrorCode.invalid_argument
    assert KINDS == {
        "doc",
        "content",
        "fragment",
        "ku",
        "concept",
        "entity",
        "relation",
        "event",
        "contradiction",
        "bundle",
        "capitalisation",
        "placement",
        "sheet",
        "discovery",
    }


def test_a_fragment_is_sharded_by_its_content_id() -> None:
    content_id = "sha256:" + "ab" * 32
    assert shard_key("fragment", f"{content_id}#page=3") == content_id
    assert shard_key("content", content_id) == content_id
    assert shard_key("doc", "01JD") == "01JD"
    assert shard_key("concept", "01JD") is None


def test_file_for_id_uses_the_hash_of_the_shard_key(layout: Layout) -> None:
    content_id = "sha256:" + "ab" * 32
    fragment = layout.file_for_id("fragment", f"{content_id}#slide=2")
    assert fragment == layout.file_for("fragment", shard_of(content_id))
    assert fragment == layout.file_for_id(
        "fragment", f"{content_id}#slide=9"
    )  # same content, same file
    assert layout.file_for_id("placement", "01JD") == layout.file_for("placement")


def test_relative_names_use_posix_separators(layout: Layout) -> None:
    assert layout.relative(layout.file_for("doc", "3f")) == "docs/3f.jsonl"
    assert layout.relative(layout.file_for("bundle")) == "bundles.jsonl"
