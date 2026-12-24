"""Locator rules, merge rules, caching, and the extension points phenomena build on."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from benchmarks.corpusgen import cache
from benchmarks.corpusgen.corpora import CORPORA
from benchmarks.corpusgen.model import DocSpec, Plan, Relation, Unit
from benchmarks.corpusgen.pipeline import build_plan, describe_only, fragment_list, render
from benchmarks.corpusgen.writers import WRITERS
from tests.support.corpora import copy_corpus


def _spec(fmt: str, units: list[Unit]) -> DocSpec:
    return DocSpec(
        key="t:1",
        path=f"t.{fmt}",
        format=fmt,
        template="t",
        type="autre",
        generic_type="other",
        language="fr",
        category="x",
        date=None,
        title="t",
        authors=[],
        value_class="useful",
        fs_mtime="2026-01-01T00:00:00Z",
        units=units,
    )


def test_section_locators_follow_heading_levels() -> None:
    units = [
        Unit(heading=h, level=level) for h, level in zip("abcde", (1, 2, 2, 1, 2), strict=True)
    ]
    expected = ["section=1", "section=1.1", "section=1.2", "section=2", "section=2.1"]
    assert WRITERS["docx"].locate(_spec("docx", units)) == expected
    assert WRITERS["md"].locate(_spec("md", units)) == expected


def test_long_sheets_split_into_blocks_of_200_rows() -> None:
    row = ["a", "b"]
    units = [Unit(sheet="S", table=[row] * n) for n in (200, 200, 50)]
    assert WRITERS["xlsx"].locate(_spec("xlsx", units)) == [
        "sheet=S,rows=1-200",
        "sheet=S,rows=201-400",
        "sheet=S,rows=401-450",
    ]
    assert WRITERS["csv"].locate(_spec("csv", [Unit(table=[row] * 200)])) == ["sheet=csv"]
    with pytest.raises(ValueError, match="one unit per block"):
        WRITERS["csv"].locate(_spec("csv", [Unit(table=[row] * 201)]))


def test_long_text_splits_into_blocks_on_paragraphs() -> None:
    units = [Unit(paragraphs=["mot " * 900]) for _ in range(3)]
    assert WRITERS["txt"].locate(_spec("txt", units)) == ["block=1", "block=2", "block=3"]


def test_poor_fragments_merge_forward_and_a_trailing_one_backward() -> None:
    units = [Unit(paragraphs=["w " * n]) for n in (5, 60, 3)]
    merged = fragment_list(_spec("pptx", units), ["slide=1", "slide=2", "slide=3"])
    assert [(f.poor, f.merged_into) for f in merged] == [
        (True, "slide=2"),
        (False, None),
        (True, "slide=2"),
    ]


def test_a_copy_under_another_path_is_an_exact_duplicate() -> None:
    plan = build_plan(CORPORA["sirh"], "S", 42)
    for fmt in ("docx", "pptx", "xlsx", "pdf", "eml", "png"):
        source = next(d for d in plan.docs if d.format == fmt)
        copy = dataclasses.replace(source, key="copy", path=f"x/y.{fmt}", copy_of=source.key)
        assert render(copy)[0] == render(source)[0], fmt


def test_another_seed_gives_other_content() -> None:
    first, second = (build_plan(CORPORA["sirh"], "S", seed) for seed in (42, 43))
    assert [d.path for d in first.docs] != [d.path for d in second.docs]


@pytest.mark.slow
def test_sizes_do_not_share_documents() -> None:
    small = {describe_only(d).content_id for d in build_plan(CORPORA["sirh"], "S", 42).docs}
    medium = build_plan(CORPORA["sirh"], "M", 42).docs[:300]
    assert not small & {describe_only(d).content_id for d in medium if d.format != "png"}


def test_a_phenomenon_extends_the_plan_within_the_exact_count() -> None:
    class Copies:
        name = "exact_duplicate"

        def reserve(self, total: int) -> int:
            return 2

        def apply(self, plan: Plan) -> None:
            for number, source in enumerate(plan.docs[:2], start=1):
                key = f"dup:{number}"
                path = f"Copies/{number}.{source.format}"
                plan.docs.append(
                    dataclasses.replace(source, key=key, path=path, copy_of=source.key)
                )
                plan.relations.append(Relation("duplicate_of", key, source.key))
            plan.phenomena_summary[self.name] = 2

    corpus = dataclasses.replace(CORPORA["sirh"], phenomena=[Copies()])
    plan = build_plan(corpus, "S", 42)
    assert len(plan.docs) == 150 and len(plan.relations) == 2


def test_manifest_only_writes_no_files(tmp_path: Path) -> None:
    target = cache.ensure_corpus("sirh", "S", root=tmp_path, manifest_only=True)
    truth = cache.load_ground_truth(target)
    assert truth["manifest_only"] and len(truth["documents"]) == 150
    assert not (target / "tree").exists()


def test_ensure_corpus_reuses_a_complete_corpus(sirh_s: Path) -> None:
    stamp = (sirh_s / cache.TRUTH_NAME).stat().st_mtime_ns
    assert cache.ensure_corpus("sirh", "S", root=sirh_s.parent) == sirh_s
    assert (sirh_s / cache.TRUTH_NAME).stat().st_mtime_ns == stamp
    assert not list(sirh_s.parent.glob(".tmp-*"))


def test_a_foreign_folder_is_never_replaced(tmp_path: Path) -> None:
    target = tmp_path / "sirh-S"
    target.mkdir()
    (target / "mine.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        cache.ensure_corpus("sirh", "S", root=tmp_path)
    assert (target / "mine.txt").read_text(encoding="utf-8") == "keep"


def test_copy_corpus_restores_times_and_empty_folders(sirh_s: Path, tmp_path: Path) -> None:
    truth = copy_corpus(sirh_s, tmp_path / "work")
    document = truth["documents"][0]
    copied = tmp_path / "work" / document["path"]
    assert copied.stat().st_mtime == cache.mtime_seconds(document["fs_mtime"])
    assert copied.read_bytes() == (sirh_s / "tree" / document["path"]).read_bytes()
