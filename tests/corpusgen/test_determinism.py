"""Regeneration is byte-identical across processes, whatever the hash seed or job count, and
reproduces the committed S corpora."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import zlib
from collections.abc import Callable
from pathlib import Path

import pytest

from benchmarks.corpusgen.cache import (
    FIXTURES_DIR,
    MARKER,
    REPO_ROOT,
    TRUTH_NAME,
    ensure_corpus,
    load_ground_truth,
)
from benchmarks.corpusgen.corpora import CORPORA


def _hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _generate(out: Path, name: str, size: str, hash_seed: str, jobs: int) -> dict[str, str]:
    command = [sys.executable, "-m", "benchmarks.corpusgen", "--corpus", name, "--size", size]
    command += ["--out", str(out), "--jobs", str(jobs)]
    environment = {**os.environ, "PYTHONHASHSEED": hash_seed}
    subprocess.run(command, check=True, cwd=REPO_ROOT, env=environment, capture_output=True)
    return _hashes(out / f"{name}-{size}")


def _assert_identical(tmp_path: Path, name: str, size: str) -> None:
    first = _generate(tmp_path / "a", name, size, hash_seed="1", jobs=1)
    second = _generate(tmp_path / "b", name, size, hash_seed="4242", jobs=2)
    truth = load_ground_truth(tmp_path / "a" / f"{name}-{size}")
    assert len(truth["documents"]) == CORPORA[name].sizes[size]
    assert len(first) == len(truth["documents"]) + len(truth["clutter"]) + 2
    assert first.keys() == second.keys()
    assert [path for path in first if first[path] != second[path]] == []


def test_sirh_s_is_byte_identical(generated: Callable[[str], Path], tmp_path: Path) -> None:
    """This process against another one with another hash seed and two rendering processes."""
    first = _hashes(generated("sirh"))
    second = _generate(tmp_path / "b", "sirh", "S", hash_seed="4242", jobs=2)
    truth = load_ground_truth(generated("sirh"))
    # every document and clutter file, plus the ground truth and the marker
    assert len(first) == len(truth["documents"]) + len(truth["clutter"]) + 2
    assert first == second


@pytest.mark.slow
@pytest.mark.parametrize(
    ("name", "size"),
    [
        ("household", "S"),
        ("labo", "S"),
        ("sirh", "M"),
        ("household", "M"),
        ("labo", "M"),
        ("sirh", "L"),
    ],  # fmt: skip
)
def test_other_corpora_are_byte_identical(tmp_path: Path, name: str, size: str) -> None:
    _assert_identical(tmp_path, name, size)


@pytest.mark.skipif(
    "zlib-ng" in zlib.ZLIB_RUNTIME_VERSION, reason="another zlib compresses other bytes"
)
def test_generation_reproduces_the_committed_corpus(
    name: str, generated: Callable[[str], Path]
) -> None:
    committed = FIXTURES_DIR / f"{name}-S"
    fresh, kept = _hashes(generated(name)), _hashes(committed)
    del fresh[MARKER], kept[MARKER]  # a generated copy also records the source fingerprint
    assert fresh.keys() == kept.keys(), "regenerate with --update-fixtures"
    assert [path for path in fresh if fresh[path] != kept[path]] == []


def test_committed_corpora_are_returned_and_stay_small(name: str) -> None:
    committed = ensure_corpus(name, "S")
    assert committed == FIXTURES_DIR / f"{name}-S"
    sizes = [p.stat().st_size for p in FIXTURES_DIR.rglob("*") if p.is_file()]
    assert max(sizes) <= 1_000_000 and sum(sizes) <= 20_000_000
    assert (committed / TRUTH_NAME).is_file()
