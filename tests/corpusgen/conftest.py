"""One S corpus generated per test session, shared read-only."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.corpusgen.cache import ensure_corpus, load_ground_truth


@pytest.fixture(scope="session")
def sirh_s(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return ensure_corpus("sirh", "S", root=tmp_path_factory.mktemp("corpora"))


@pytest.fixture(scope="session")
def truth(sirh_s: Path) -> dict:
    return load_ground_truth(sirh_s)
