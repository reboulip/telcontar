"""Every planted phenomenon is in the manifest, in the counted number, and true of the files."""

from __future__ import annotations

import hashlib
import io
import itertools
import os
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import pytest
from msoffcrypto import OfficeFile

from benchmarks.corpusgen.corpora.generic import load_bank
from benchmarks.corpusgen.corpora.sirh import bank
from benchmarks.corpusgen.hostile import apply_hostile_overlay
from telcontar.core.extraction.text import ExtractionFailed, extract
from tests.corpusgen.test_ground_truth import shingles
from tests.support.corpora import copy_corpus

_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.IGNORECASE)


def settings(name: str) -> dict:
    return (bank() if name == "sirh" else load_bank(name))["phenomena"]


def kinds(truth: dict, kind: str) -> list[dict]:
    return [r for r in truth["relations"] if r["kind"] == kind]


def documents(truth: dict) -> dict[str, dict]:
    return {d["path"]: d for d in truth["documents"]}


def recount(name: str, truth: dict) -> dict[str, int]:
    """The phenomena summary, recomputed from the rest of the manifest."""
    docs = truth["documents"]
    stray = set(settings(name)["stray_folders"])
    validity = Counter(k["validity"] for k in truth["knowledge_units"])
    return {
        "question": len(truth["questions"]),
        "replaced_decision": validity["replaced"],
        "contradiction": len(truth["contradictions"]),
        "version_family": sum(
            any(m["role"] == "superseded" for m in b["members"]) for b in truth["bundles"]
        ),
        "superseded_version": len(kinds(truth, "supersedes")),
        "near_duplicate": len(kinds(truth, "near_duplicate_of")),
        "fragment_reuse": len(kinds(truth, "reuses_fragment")),
        "composite_deck": sum(d["template"] == "composite_deck" for d in docs),
        "wrong_metadata": sum(bool(d["embedded_metadata_wrong"]) for d in docs),
        "sensitivity_label": sum(d["sensitivity"] is not None for d in docs),
        "exact_duplicate": len(kinds(truth, "duplicate_of")),
        "encrypted_file": sum(d["expected_failure"] == "encrypted" for d in docs),
        "corrupt_file": sum(d["expected_failure"] == "corrupt" for d in docs),
        "root_level_file": sum("/" not in d["path"] for d in docs),
        "stray_folder_file": sum(d["path"].split("/")[0] in stray for d in docs),
        "empty_dir": len(truth["empty_dirs"]),
        "clutter_file": len(truth["clutter"]),
        "plan_check_case": len(truth["plan_check_cases"]),
        "title_slide": sum(
            d["format"] == "pptx" and bool(d["fragment_list"]) and d["fragment_list"][0]["poor"]
            for d in docs
        ),
        "trailing_poor_fragment": sum(
            len(d["fragment_list"]) > 1 and d["fragment_list"][-1]["poor"] for d in docs
        ),
        "personal_data_document": sum(any(p["kind"] != "person" for p in d["pii"]) for d in docs),
        "text_free_file": sum(d["format"] == "png" for d in docs),
    }


def test_counts_are_recomputable_and_nothing_is_missing(name: str, truth: dict) -> None:
    summary = truth["phenomena_summary"]
    assert recount(name, truth) == summary
    only_sirh = {"question", "replaced_decision"}
    absent = {key for key, count in summary.items() if not count}
    assert absent == (set() if name == "sirh" else only_sirh)


def test_exact_duplicates_are_the_only_identical_files(truth: dict) -> None:
    by_content = defaultdict(set)
    for document in truth["documents"]:
        by_content[document["content_id"]].add(document["path"])
    for entry in truth["clutter"]:
        by_content[entry["content_id"]].add(entry["path"])
    found = {frozenset(paths) for paths in by_content.values() if len(paths) > 1}
    declared = {frozenset((r["from"], r["to"])) for r in kinds(truth, "duplicate_of")}
    assert found == declared


def test_the_value_classes_follow_the_rule_of_the_product(truth: dict) -> None:
    """Raw notes hold details found nowhere else: archive. An extra copy holds nothing: trash (BL7)."""
    docs = documents(truth)
    copies = {r["from"] for r in kinds(truth, "duplicate_of")}
    assert copies and {docs[path]["value_class"] for path in copies} == {"no_value"}
    copies |= {r["from"] for r in kinds(truth, "near_duplicate_of")}
    notes = [d for d in truth["documents"] if d["type"] == "notes" and d["path"] not in copies]
    assert notes and {d["value_class"] for d in notes} == {"contextual"}


def test_near_duplicates_are_close_but_not_identical(truth: dict, plan) -> None:
    specs = {d.path: d for d in plan.docs}
    docs = documents(truth)
    for relation in kinds(truth, "near_duplicate_of"):
        new, old = relation["from"], relation["to"]
        assert docs[new]["content_id"] != docs[old]["content_id"]
        a, b = shingles(specs[new]), shingles(specs[old])
        assert len(a & b) >= 0.6 * len(a | b), (new, old)


def test_version_families_form_supersede_chains(truth: dict, plan) -> None:
    docs = documents(truth)
    specs = {d.path: d for d in plan.docs}
    older_of = {r["from"]: r["to"] for r in kinds(truth, "supersedes")}
    versions = {(r["from"], r["to"]) for r in kinds(truth, "version_of")}
    assert versions == set(older_of.items())
    lengths = []
    for bundle in truth["bundles"]:
        roles = Counter(m["role"] for m in bundle["members"])
        assert roles["canonical"] == 1
        if not roles["superseded"]:
            continue
        chain = [next(m["doc"] for m in bundle["members"] if m["role"] == "canonical")]
        while chain[-1] in older_of:
            chain.append(older_of[chain[-1]])
        assert set(chain) == {m["doc"] for m in bundle["members"]}
        lengths.append(len(chain))
        dates = [docs[path]["date"] for path in chain]
        assert dates == sorted(dates, reverse=True) and len(set(dates)) == len(dates)
        for path in chain[:-1]:
            paragraphs = [p for u in specs[path].units for p in u.paragraphs]
            assert any(re.search(r"remplace|replaces|ersetzt", p) for p in paragraphs), path
        assert not any(u.kus for path in chain[1:] for u in specs[path].units)
    assert min(lengths) >= 3 and max(lengths) >= 4


def test_contradictions_disagree_across_documents(truth: dict) -> None:
    kus = {k["id"]: k for k in truth["knowledge_units"]}
    declared = {(r["from"], r["to"]) for r in kinds(truth, "contradicts")}
    assert len(declared) == len(truth["contradictions"])
    for item in truth["contradictions"]:
        a, b = kus[item["ku_a"]], kus[item["ku_b"]]
        assert a["statement"] != b["statement"]
        assert a["about"] == b["about"] == [item["concept"]]
        assert a["validity"] == b["validity"] == "contradicted"
        newer, older = b["fragment"].split("#")[0], a["fragment"].split("#")[0]
        assert (newer, older) in declared


def test_reused_slides_are_word_for_word(truth: dict, plan) -> None:
    specs = {d.path: d for d in plan.docs}
    for relation in kinds(truth, "reuses_fragment"):
        later, source = specs[relation["from"]], specs[relation["to"]]
        slides = {(u.heading, tuple(u.paragraphs)) for u in source.units if u.paragraphs}
        assert slides & {(u.heading, tuple(u.paragraphs)) for u in later.units}
        assert later.date >= source.date


def test_sirh_questions_have_answers_and_source_fragments(generated, plans) -> None:
    from benchmarks.corpusgen.cache import load_ground_truth

    truth = load_ground_truth(generated("sirh"))
    docs = documents(truth)
    by_fragment = defaultdict(list)
    for ku in truth["knowledge_units"]:
        by_fragment[ku["fragment"]].append(ku)
    assert len(truth["questions"]) >= 20
    assert len({q["q"] for q in truth["questions"]}) == len(truth["questions"])
    specs = {d.path: d for d in plans("sirh").docs}
    superseded = 0
    for question in truth["questions"]:
        assert question["q"].endswith("?") and question["answer"]
        (source,) = question["sources"]
        path, _, locator = source.partition("#")
        assert locator in {f["locator"] for f in docs[path]["fragment_list"]}
        statements = [k["statement"] for k in by_fragment[source] if k["id"].startswith("ku:q")]
        assert statements and statements[0] in [p for u in specs[path].units for p in u.paragraphs]
        for old in question["superseded_sources"]:
            superseded += 1
            assert docs[old.split("#")[0]]["date"] < docs[path]["date"]
    assert superseded == truth["phenomena_summary"]["replaced_decision"] >= 5


def test_wrong_metadata_disagrees_with_the_document(truth: dict) -> None:
    names = {p["id"]: p["name"] for p in truth["world"]["people"]}
    seen = set()
    for document in truth["documents"]:
        embedded = document["embedded_metadata"]
        for field in document["embedded_metadata_wrong"]:
            seen.add(field)
            if field == "title":
                assert embedded["title"] != document["title"]
            elif field == "author":
                assert embedded["author"] not in [names[a] for a in document["authors"]]
            elif field == "created":
                assert embedded["created"].startswith("2019-")
    assert seen == {"title", "author", "created", "last_modified_by"}


def test_sensitivity_labels_are_in_the_file(corpus_path: Path, truth: dict) -> None:
    for document in (d for d in truth["documents"] if d["sensitivity"]):
        with zipfile.ZipFile(corpus_path / "tree" / document["path"]) as package:
            custom = package.read("docProps/custom.xml").decode()
        assert "MSIP_Label_" in custom and f">{document['sensitivity']}<" in custom


def test_protected_and_corrupt_files_cannot_be_read(corpus_path: Path, truth: dict) -> None:
    for document in (d for d in truth["documents"] if d["expected_failure"]):
        data = (corpus_path / "tree" / document["path"]).read_bytes()
        assert not document["has_text"] and not document["fragment_list"]
        if document["expected_failure"] == "encrypted":
            if document["format"] == "pdf":
                with pytest.raises(ExtractionFailed, match="encrypted"):
                    extract(io.BytesIO(data), "a.pdf")
            else:
                assert OfficeFile(io.BytesIO(data)).is_encrypted()
        elif document["format"] == "pdf":
            with pytest.raises(ExtractionFailed, match="corrupt"):
                extract(io.BytesIO(data), "a.pdf")
        else:
            assert not zipfile.is_zipfile(io.BytesIO(data))


def test_the_messy_tree_is_on_disk(corpus_path: Path, truth: dict) -> None:
    for folder in truth["empty_dirs"]:
        path = corpus_path / "tree" / folder
        # git keeps no empty folder: a committed corpus restores them through copy_corpus
        assert not path.exists() or not any(path.iterdir())
    for entry in truth["clutter"]:
        data = (corpus_path / "tree" / entry["path"]).read_bytes()
        assert entry["content_id"] == "sha256:" + hashlib.sha256(data).hexdigest()
    names = [entry["path"].rpartition("/")[2] for entry in truth["clutter"]]
    assert "Thumbs.db" in names and any(n.startswith("~$") for n in names)


def violations(target: str, existing: set[str]) -> set[str]:
    """An independent reading of the plan checks (specs/safety-policy.md)."""
    parts = target.split("/")
    found = set()
    if len(target) > 260:
        found.add("path_too_long")
    if len(target) > 400:
        found.add("path_too_long_sharepoint")
    if re.search(r'[<>:"|?*\\]', target):
        found.add("forbidden_character")
    if any(_RESERVED.match(part) for part in parts):
        found.add("reserved_name")
    if any(part.endswith((" ", ".")) for part in parts):
        found.add("trailing_dot_or_space")
    if target not in existing and target.casefold() in {p.casefold() for p in existing}:
        found.add("name_collision")
    return found


def test_plan_check_cases_break_the_rules_they_name(truth: dict) -> None:
    existing = {d["path"] for d in truth["documents"]}
    seen = set()
    for case in truth["plan_check_cases"]:
        assert violations(case["target"], existing) == set(case["violations"]), case["target"]
        seen |= set(case["violations"])
    assert len(seen) == 6
    assert not any(violations(path, existing) for path in existing)


@pytest.mark.skipif(os.name != "posix", reason="the names are only legal on POSIX")
def test_hostile_overlay_adds_files_and_overwrites_nothing(
    corpus_path: Path, tmp_path: Path
) -> None:
    tree = tmp_path / "work"
    truth = copy_corpus(corpus_path, tree)
    created = apply_hostile_overlay(tree, truth)
    assert created == [c["target"] for c in truth["plan_check_cases"]]
    assert all((tree / target).is_file() for target in created)
    for document in truth["documents"]:
        data = (tree / document["path"]).read_bytes()
        assert document["content_id"] == "sha256:" + hashlib.sha256(data).hexdigest()
    assert apply_hostile_overlay(tree, truth) == []


def test_sentences_planted_as_facts_are_unique(truth: dict) -> None:
    planted = [k for k in truth["knowledge_units"] if k["id"].startswith(("ku:q", "ku:x"))]
    for first, second in itertools.combinations(planted, 2):
        assert first["statement"] != second["statement"], (first["id"], second["id"])


def test_an_ordinary_decision_never_answers_a_planted_question() -> None:
    words = re.compile(r"histor|pilot", re.IGNORECASE)
    for language in bank().values():
        if isinstance(language, dict):
            assert not [c for c in language.get("choices", []) if words.search(c)]


def test_the_units_of_a_committee_document_have_its_date(truth: dict) -> None:
    docs = documents(truth)
    rewritten = {r["from"] for r in kinds(truth, "supersedes")}  # dated later than the meeting
    for unit in truth["knowledge_units"]:
        document = docs[unit["fragment"].split("#")[0]]
        if document["template"].startswith("copil_") and document["path"] not in rewritten:
            assert unit["date"] == document["date"], unit["id"]
