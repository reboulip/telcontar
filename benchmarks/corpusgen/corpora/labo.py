"""The ``labo`` corpus: an urban-climate group, German and English (``research_papers``).

World, templates and texts are all in ``banks/labo.toml``.
"""

from __future__ import annotations

from benchmarks.corpusgen.corpora.generic import data_corpus

CORPUS = data_corpus("labo", "research_papers", {"S": 150, "M": 2000})
