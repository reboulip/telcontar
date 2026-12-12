"""The confidence from which each placement stage is trusted without a person.

``calibrate`` measures it against the placements the user validated: the smallest threshold with a
precision of at least 95 % on at least 20 decisions. Without enough decisions a stage keeps its
default. The classifier and the model have none: they are not trusted until measured.
"""

from __future__ import annotations

from collections.abc import Iterable

from telcontar.core.repository.base import KnowledgeBase

STAGES = ("rules", "neighbours", "classifier", "llm")
DEFAULTS: dict[str, float | None] = {
    "rules": 0.9,
    "neighbours": 0.9,
    "classifier": None,
    "llm": None,
}
PRECISION = 0.95
MIN_DECISIONS = 20


def threshold(samples: Iterable[tuple[float, bool]]) -> float | None:
    """The smallest confidence from which the decisions are right often enough, or ``None``."""
    ranked = sorted(samples, reverse=True)
    best, right = None, 0
    for count, (confidence, correct) in enumerate(ranked, start=1):
        right += correct
        tied = count < len(ranked) and ranked[count][0] == confidence
        if not tied and count >= MIN_DECISIONS and right / count >= PRECISION:
            best = confidence
    return best


def floor(kb: KnowledgeBase, taxonomy_version: int, stage: str) -> float | None:
    """The confidence ``stage`` needs, or ``None`` when it is not trusted yet."""
    record = kb.records.get("calibration", str(taxonomy_version)) or {}
    measured = (record.get("thresholds") or {}).get(stage)
    return float(measured) if measured is not None else DEFAULTS.get(stage)
