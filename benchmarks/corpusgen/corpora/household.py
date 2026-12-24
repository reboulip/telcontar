"""The ``household`` corpus: a family's personal files in British English (``personal_files``).

World, templates and texts are all in ``banks/household.toml``.
"""

from __future__ import annotations

from benchmarks.corpusgen.corpora.generic import data_corpus

CORPUS = data_corpus("household", "personal_files", {"S": 150, "M": 2000})
