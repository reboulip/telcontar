"""Levels, reliability and staleness (``telcontar.core.state.knowledge``)."""

from __future__ import annotations

import itertools
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.documents import ContentRecord, DocumentRecord, merged_fields
from telcontar.core.profiles import Profile, load_profile
from telcontar.core.provenance import DEFAULT_WEIGHTS, FieldSource, FieldValue
from telcontar.core.repository.layout import Layout
from telcontar.core.state.knowledge import (
    SOURCE_LEVEL,
    aggregate,
    current_basis,
    doc_level,
    field_score,
    merged_field_rows,
    reliability,
    row_level,
    stale_reasons,
)
from tests.support.documents import content_id, field

CID = content_id("a")
PROFILE_TEXT = """---
schema: 1
id: mine
version: 1
document_types: [{ id: memo }]
fields:
  title: { required: true, importance: 3 }
  type: { required: true, importance: 1 }
  date: { importance: 2, version: 2 }
---
"""


@pytest.fixture
def profile(tmp_path: Path) -> Profile:
    path = Layout(tmp_path).profile_md
    path.parent.mkdir(parents=True)
    path.write_text(PROFILE_TEXT, encoding="utf-8")
    return load_profile("local", root=tmp_path)


def row(value: Any = "x", source: str = "fulltext", **kw: Any) -> dict[str, Any]:
    """The ``fields``-table row of a value."""
    stored = field(value, source, content=kw.pop("content", CID), **kw)
    return {
        "source": stored.source.value,
        "confidence": stored.confidence,
        "at": stored.at,
        "value_json": json.dumps(stored.value),
        "basis_json": stored.basis.model_dump_json(),
    }


# -- level ---------------------------------------------------------------------------------------


def test_every_source_has_a_level() -> None:
    assert set(SOURCE_LEVEL) == set(FieldSource)
    assert SOURCE_LEVEL[FieldSource.human] == "L4" and SOURCE_LEVEL[FieldSource.filename] == "L1"


def test_a_level_is_the_weakest_required_source_over_the_floor() -> None:
    merged = {"title": row(source="fulltext"), "type": row(source="human")}
    assert doc_level("L0", ["title", "type"], merged) == "L3"
    merged["type"] = row(source="filename")
    assert doc_level("L0", ["title", "type"], merged) == "L1"
    assert doc_level("L1", ["title", "type"], {**merged, "title": row(source="path")}) == "L1"


def test_a_value_an_analysis_could_not_replace_counts_at_that_depth() -> None:
    # G3 R-06: an embedded title (0.8) outranks an excerpt reading (0.7), so after an L2 analysis
    # the document is L2 (the worklist calls it current), not L1; only a fulltext reading makes L3.
    assert row_level(row(source="embedded")) == "L2"
    assert row_level(row(source="filename")) == "L1"
    assert row_level(row(source="local_llm")) == "L3"
    merged = {"title": row(source="embedded"), "type": row(source="excerpt")}
    assert doc_level("L1", ["title", "type"], merged) == "L2"
    merged["type"] = row(source="fulltext")
    assert doc_level("L1", ["title", "type"], merged) == "L2"


def test_a_missing_required_field_or_a_profile_without_any_keeps_the_floor() -> None:
    merged = {"title": row(source="human")}
    assert doc_level("L1", ["title", "type"], merged) == "L1"
    assert doc_level("L0", [], merged) == "L0"
    assert doc_level("L2", ["title"], {"title": row(source="path")}) == "L2"  # never lowers


# -- merge parity --------------------------------------------------------------------------------


def as_row(value: FieldValue) -> dict[str, Any]:
    return {"source": value.source.value, "at": value.at, "confidence": value.confidence}


def test_merging_rows_picks_the_same_value_as_merging_records() -> None:
    sources = ["filename", "excerpt", "fulltext", "human"]
    ats = ["2026-12-05T09:00:00.000Z", "2026-12-06T09:00:00.000Z"]
    cases = list(itertools.product(sources, ats, sources, ats))
    for n, (s1, a1, s2, a2) in enumerate(cases):
        doc_side = field(f"doc{n}", "path", at=a1, content=CID)
        content_side = field(f"content{n}", s2, at=a2, content=CID)
        doc = DocumentRecord.model_construct(fields={"title": doc_side})
        content = ContentRecord.model_construct(fields={"title": content_side})
        expected = merged_fields(doc, content)["title"]
        got = merged_field_rows({"title": as_row(doc_side)}, {"title": as_row(content_side)})
        assert got["title"] == as_row(expected), (s1, a1, s2, a2)


# -- scores and aggregates -----------------------------------------------------------------------


def test_a_field_score_is_weight_times_confidence() -> None:
    assert field_score(row(source="fulltext", confidence=0.5), DEFAULT_WEIGHTS) == pytest.approx(
        0.45
    )
    assert field_score(row(source="human"), DEFAULT_WEIGHTS) == 1.0
    assert field_score(row(source="path"), {**DEFAULT_WEIGHTS, FieldSource.path: 0.1}) == (
        pytest.approx(0.09)
    )


def test_aggregate_is_an_importance_weighted_mean() -> None:
    assert aggregate([(3, 1.0), (1, 0.0)]) == 0.75
    assert aggregate([(2, 0.123456)]) == 0.1235
    assert aggregate([]) is None
    assert aggregate([(0, 1.0)]) is None


def test_reliability_counts_a_missing_required_field_as_zero(profile: Profile) -> None:
    both = {"title": row(source="human"), "type": row("memo", "human")}
    only_title = {"title": row(source="human")}
    result = reliability(profile, [("a/x.txt", both), ("a/b/y.txt", only_title)])
    # doc1: title 3*1 + type 1*1 ; doc2: title 3*1 + type 1*0 ; date is optional and absent
    assert result.base == round((3 + 1 + 3 + 0) / 8, 4)
    assert result.by_field == {"title": 1.0, "type": 0.5, "date": None}


def test_an_optional_field_counts_once_it_has_a_value(profile: Profile) -> None:
    merged = {"title": row(source="human"), "type": row("memo", "human"), "date": row("2026")}
    assert (
        reliability(profile, [("x.txt", merged)]).by_field["date"] == 0.81
    )  # weight 0.9 x confidence 0.9


def test_fields_outside_the_profile_are_ignored(profile: Profile) -> None:
    merged = {"title": row(source="human"), "type": row("memo", "human"), "colour": row("red")}
    assert reliability(profile, [("x.txt", merged)]).base == 1.0


def test_reliability_by_type_and_folder(profile: Profile) -> None:
    good = {"title": row(source="human"), "type": row("memo", "human")}
    bad: dict[str, Any] = {}
    docs = [("top.txt", good), ("a/x.txt", good), ("a/b/y.txt", bad), ("a/b/z.txt", bad)]
    result = reliability(profile, docs, {"top.txt": 4, "a/x.txt": 1, "a/b/y.txt": 2})
    assert [(b.key, b.units) for b in result.by_folder] == [("a", 3), ("a/b", 2)]
    assert result.at_root is not None and result.at_root.units == 4
    assert [(b.key, b.value, b.documents) for b in result.by_type] == [
        ("memo", 1.0, 2),
        (None, 0.0, 2),  # no type last; a document with no value scores 0 on its required fields
    ]
    assert [(b.key, b.value, b.documents) for b in result.by_folder] == [
        ("a", 0.3333, 3),
        ("a/b", 0.0, 2),
    ]  # subtree semantics, no entry for the root
    top = result.at_root
    assert top is not None and (top.key, top.value, top.documents) == (".", 1.0, 1)


def test_nothing_to_measure_gives_none(profile: Profile) -> None:
    result = reliability(profile, [])
    assert (result.base, result.by_type, result.by_folder) == (None, [], [])
    assert result.at_root is None


# -- staleness -----------------------------------------------------------------------------------


def test_a_current_value_is_not_stale(profile: Profile) -> None:
    assert stale_reasons(profile, "date", row(profile_version=2), CID) == []
    assert current_basis(profile, "date", CID).profile_version == 2


def test_each_basis_key_gives_its_reason(profile: Profile) -> None:
    other = content_id("b")
    assert stale_reasons(profile, "date", row(profile_version=2), other) == ["content"]
    assert stale_reasons(profile, "date", row(profile_version=1), CID) == ["profile"]
    assert stale_reasons(profile, "date", row(profile_version=2, taxonomy_version=3), CID) == [
        "taxonomy"
    ]
    assert stale_reasons(profile, "date", row(profile_version=2, prompt_version="p1"), CID) == [
        "prompt"
    ]
    assert stale_reasons(profile, "date", row(profile_version=1), other) == ["content", "profile"]


def test_a_profile_agnostic_producer_is_never_profile_stale(profile: Profile) -> None:
    assert stale_reasons(profile, "date", row(profile_version=None), CID) == []


def test_a_type_the_profile_does_not_list_is_a_mismatch(profile: Profile) -> None:
    assert stale_reasons(profile, "type", row("memo", profile_version=1), CID) == []
    assert stale_reasons(profile, "type", row("novel", profile_version=1), CID) == [
        "profile_mismatch"
    ]


def test_a_value_under_a_field_the_profile_dropped_is_stale(profile: Profile) -> None:
    assert stale_reasons(profile, "gone", row(profile_version=1), CID) == ["profile"]


# -- import cycle --------------------------------------------------------------------------------


def test_the_state_package_does_not_import_knowledge() -> None:
    code = "import sys, telcontar.core.state as s; sys.exit(0 if 'telcontar.core.state.knowledge' not in sys.modules else 1)"
    assert subprocess.run([sys.executable, "-I", "-c", code], check=False).returncode == 0
