"""Deterministic synthetic corpora with ground truth (ADR-22).

Same seed, same generator version, same library versions: byte-identical files.
Nothing here imports ``telcontar``, so the ground truth stays independent of the code it judges.
"""

GENERATOR_VERSION = "1.0"

__all__ = ["GENERATOR_VERSION"]
