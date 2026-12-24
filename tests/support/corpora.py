"""Use a synthetic corpus in a test without ever touching the generated original."""

from __future__ import annotations

from benchmarks.corpusgen.cache import copy_tree as copy_corpus

__all__ = ["copy_corpus"]
