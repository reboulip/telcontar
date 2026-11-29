"""Registry of the corpora. One module per corpus exposes ``CORPUS``."""

from __future__ import annotations

from benchmarks.corpusgen.corpora import household, labo, sirh
from benchmarks.corpusgen.pipeline import Corpus

CORPORA: dict[str, Corpus] = {c.name: c for c in (sirh.CORPUS, household.CORPUS, labo.CORPUS)}
