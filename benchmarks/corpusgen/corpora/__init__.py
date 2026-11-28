"""Registry of the corpora. One module per corpus exposes ``CORPUS``."""

from __future__ import annotations

from benchmarks.corpusgen.corpora import sirh
from benchmarks.corpusgen.pipeline import Corpus

CORPORA: dict[str, Corpus] = {corpus.name: corpus for corpus in (sirh.CORPUS,)}
