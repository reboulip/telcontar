"""Mutation sets: the expected file-axis states must be what a walk of the tree would find."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from benchmarks.corpusgen import mutate
from benchmarks.corpusgen.cache import FIXTURES_DIR
from tests.support.corpora import copy_corpus


def _walk(tree: Path) -> dict[str, str]:
    return {
        p.relative_to(tree).as_posix(): "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()
        for p in tree.rglob("*")
        if p.is_file()
    }


def _check(tree: Path, before: dict[str, str], expected: dict) -> None:
    after = _walk(tree)
    skipped = set(expected["not_asserted"])
    states = {s["path"]: s for s in expected["states"]}
    assert set(after) - skipped == {p for p, s in states.items() if s["state"] != "missing"}
    ignored = [op["path"].strip("/") for op in expected["operations"] if op["op"] == "ignore"]
    live = Counter(
        digest
        for path, digest in after.items()
        if path not in skipped and not any(path.startswith(f"{f}/") for f in ignored)
    )
    old_contents = {d for p, d in before.items() if p not in skipped}
    for path, state in states.items():
        kind = state["state"]
        if kind == "ignored":
            assert any(path.startswith(f"{f}/") for f in ignored)
            assert not state["duplicate"]
            continue
        if kind == "missing":
            assert path in before and path not in after and before[path] not in live
            assert not state["duplicate"]
            continue
        digest = after[path]
        assert state["content_id"] == digest
        assert state["duplicate"] == (live[digest] > 1), path
        if kind == "unchanged":
            assert before[path] == digest
        elif kind == "modified":
            assert path in before and before[path] != digest and digest not in old_contents
        elif kind == "moved":
            assert path not in before and before[state["from"]] == digest
            assert state["from"] not in after
        else:  # new: an unknown path, with unknown content or a copy of a file still there
            assert kind == "new" and path not in before
            assert digest not in old_contents or live[digest] > 1


def test_expected_states_match_the_tree(corpus_path: Path, tmp_path: Path) -> None:
    _mutate_and_check(corpus_path, tmp_path, "default")


@pytest.mark.parametrize("mutation_set", sorted(set(mutate.SETS) - {"default"}))
def test_the_other_mutation_sets(sirh_s: Path, tmp_path: Path, mutation_set: str) -> None:
    _mutate_and_check(sirh_s, tmp_path, mutation_set)


def _mutate_and_check(corpus_path: Path, tmp_path: Path, mutation_set: str) -> None:
    tree = tmp_path / "work"
    copy_corpus(corpus_path, tree)
    (tree / ".tct").mkdir()  # what a product leaves behind must not disturb the mutations
    before = _walk(tree)
    expected = mutate.apply_mutations(tree, corpus_path, 1, mutation_set)
    _check(tree, before, expected)
    done = Counter(op["op"] for op in expected["operations"])
    assert done == Counter({k: v for k, v in mutate.SETS[mutation_set].items() if v})
    states = Counter(s["state"] for s in expected["states"])
    assert states["moved"] == done["move"] + done["rename"]
    assert states["modified"] == done["modify"]
    assert states["missing"] == done["delete"]
    assert states["new"] == done["copy"] + done["add"]
    assert bool(states["ignored"]) == bool(done["ignore"])


def test_mutations_are_seeded(generated, tmp_path: Path) -> None:
    corpus = generated("household")  # the smallest to copy
    results = []
    for number, seed in enumerate((7, 7, 8)):
        copy_corpus(corpus, tmp_path / str(number))
        results.append(mutate.apply_mutations(tmp_path / str(number), corpus, seed))
    assert results[0] == results[1]
    assert results[0]["operations"] != results[2]["operations"]
    assert _walk(tmp_path / "0") == _walk(tmp_path / "1")


def test_protected_corpora_are_never_mutated(sirh_s: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="mutate a copy"):
        mutate.apply_mutations(FIXTURES_DIR / "sirh-S" / "tree", sirh_s)


def test_a_tree_that_changed_already_is_refused(sirh_s: Path, tmp_path: Path) -> None:
    truth = copy_corpus(sirh_s, tmp_path / "work")
    (tmp_path / "work" / truth["documents"][0]["path"]).write_bytes(b"other")
    with pytest.raises(ValueError, match="does not match"):
        mutate.apply_mutations(tmp_path / "work", sirh_s)


def test_command_line_creates_the_copy_and_never_overwrites(sirh_s: Path, tmp_path: Path) -> None:
    tree = tmp_path / "work"
    assert mutate.main([str(sirh_s), str(tree), "--seed", "3"]) == 0
    out = tmp_path / "work.expected_states.json"
    expected = json.loads(out.read_text(encoding="utf-8"))
    assert expected["mutation_seed"] == 3 and expected["base"]["corpus"] == "sirh"
    with pytest.raises(SystemExit):
        mutate.main([str(sirh_s), str(tree)])
