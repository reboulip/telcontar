"""Regeneration is byte-identical across processes, whatever the hash seed or job count."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks.corpusgen.cache import REPO_ROOT


def _generate(out: Path, size: str, hash_seed: str, jobs: int) -> dict[str, str]:
    command = [sys.executable, "-m", "benchmarks.corpusgen", "--corpus", "sirh", "--size", size]
    command += ["--out", str(out), "--jobs", str(jobs)]
    environment = {**os.environ, "PYTHONHASHSEED": hash_seed}
    subprocess.run(command, check=True, cwd=REPO_ROOT, env=environment, capture_output=True)
    root = out / f"sirh-{size}"
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _assert_identical(tmp_path: Path, size: str, expected_documents: int) -> None:
    first = _generate(tmp_path / "a", size, hash_seed="1", jobs=1)
    second = _generate(tmp_path / "b", size, hash_seed="4242", jobs=2)
    assert len(first) == expected_documents + 2  # ground truth and marker
    assert first.keys() == second.keys()
    assert [name for name in first if first[name] != second[name]] == []


def test_s_is_byte_identical(tmp_path: Path) -> None:
    _assert_identical(tmp_path, "S", 150)


@pytest.mark.slow
@pytest.mark.parametrize(("size", "count"), [("M", 2000), ("L", 10000)])
def test_large_sizes_are_byte_identical(tmp_path: Path, size: str, count: int) -> None:
    _assert_identical(tmp_path, size, count)
