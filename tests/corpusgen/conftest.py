"""One S corpus of each kind generated per test session, shared read-only."""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from pathlib import Path

import pytest

from benchmarks.corpusgen.cache import ensure_corpus, load_ground_truth
from benchmarks.corpusgen.corpora import CORPORA
from benchmarks.corpusgen.model import Plan
from benchmarks.corpusgen.pipeline import build_plan

NAMES = sorted(CORPORA)


@pytest.fixture(scope="session")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], Path]:
    root = tmp_path_factory.mktemp("corpora")
    return cache(lambda name: ensure_corpus(name, "S", root=root))


@pytest.fixture(scope="session")
def plans() -> Callable[[str], Plan]:
    """Plans are shared: tests must not change them."""
    return cache(lambda name: build_plan(CORPORA[name], "S", 42))


@pytest.fixture(scope="session", params=NAMES)
def name(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture(scope="session")
def corpus_path(generated: Callable[[str], Path], name: str) -> Path:
    return generated(name)


@pytest.fixture(scope="session")
def truth(corpus_path: Path) -> dict:
    return load_ground_truth(corpus_path)


@pytest.fixture(scope="session")
def plan(plans: Callable[[str], Plan], name: str) -> Plan:
    return plans(name)


@pytest.fixture(scope="session")
def sirh_s(generated: Callable[[str], Path]) -> Path:
    return generated("sirh")
