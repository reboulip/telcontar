"""The confidence from which each placement stage is trusted without a person.

``calibrate`` measures it against the placements the user validated: the smallest threshold with a
precision of at least 95 % on at least 20 decisions. Without enough decisions a stage keeps its
default. The classifier and the model have none: they are not trusted until measured.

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


def floor(kb: KnowledgeBase, taxonomy_version: int, stage: str) -> float | None:
    """The confidence ``stage`` needs, or ``None`` when it is not trusted yet."""
    record = _measured(kb).get(str(taxonomy_version)) or {}
    measured = (record.get("thresholds") or {}).get(stage)
    return float(measured) if measured is not None else DEFAULTS.get(stage)
