"""The confidence from which each placement stage is trusted without a person.

``calibrate`` measures it against the placements the user validated: the smallest threshold with a
precision of at least 95 % on at least 20 decisions. A measured stage decides from that threshold,
and never when enough decisions show no confidence is precise enough. A stage with too few
decisions keeps its default: the model's is 0, so the policy threshold alone decides (ADR-40);
the classifier has none for unattended runs.

The result lets plans run unattended, so it is kept per machine, like the policy approval: a file
that travels with the folder can never grant it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.base import KnowledgeBase

FILE = "calibration.json"

STAGES = ("rules", "neighbours", "classifier", "llm")
DEFAULTS: dict[str, float | None] = {
    "rules": 0.9,
    "neighbours": 0.9,
    "classifier": None,
    "llm": 0.0,  # ADR-40: at or above the policy threshold; the control sample still lists some
}
PRECISION = 0.95
MIN_DECISIONS = 20
DECIDE = 0.6
"""From which confidence an unmeasured stage decides (a person still reads the plan)."""
NEVER = 1.01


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


def _measured(kb: KnowledgeBase) -> dict[str, Any]:
    """``{taxonomy version: {thresholds, decisions, validated, at}}``."""
    try:
        data = json.loads((kb.local_dir / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(kb: KnowledgeBase, taxonomy_version: int, result: dict[str, Any]) -> None:
    data = {**_measured(kb), str(taxonomy_version): result}
    kb.local_dir.mkdir(parents=True, exist_ok=True)
    write_atomic(kb.local_dir / FILE, json.dumps(data).encode("utf-8"))


def _stage(kb: KnowledgeBase, taxonomy_version: int, stage: str) -> tuple[float | None, bool]:
    """The measured threshold of a stage, and whether it was measured and found imprecise."""
    record = _measured(kb).get(str(taxonomy_version)) or {}
    measured = (record.get("thresholds") or {}).get(stage)
    if measured is not None:
        return float(measured), False
    return None, (record.get("decisions") or {}).get(stage, 0) >= MIN_DECISIONS


def floor(kb: KnowledgeBase, taxonomy_version: int, stage: str) -> float | None:
    """The confidence ``stage`` needs to run unattended, or ``None`` when it is not trusted."""
    measured, imprecise = _stage(kb, taxonomy_version, stage)
    if measured is not None:
        return measured
    return None if imprecise else DEFAULTS.get(stage)


def decides_from(kb: KnowledgeBase, taxonomy_version: int) -> dict[str, float]:
    """From which confidence each stage decides a document instead of passing it on."""
    out = {}
    for stage in STAGES:
        measured, imprecise = _stage(kb, taxonomy_version, stage)
        out[stage] = measured if measured is not None else NEVER if imprecise else DECIDE
    return out
