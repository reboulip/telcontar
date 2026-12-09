"""Knowledge units and contradictions over the records: typology, validity, ids.

A unit's ``validity`` is derived, never chosen: ``replaced`` when something replaced it,
``contradicted`` while it is in an open contradiction, else ``in_force``. Every write recomputes it
for the units it touched (``settle`` in ``core/commands/ku.py``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

COMMON_KU_TYPES = (
    "decision",
    "definition",
    "requirement",
    "principle",
    "lesson",
    "commitment",
    "reference_figure",
)


def ku_types(profile_types: Iterable[str]) -> list[str]:
    """The common types, then those the profile adds. A profile cannot remove a common one."""
    return list(dict.fromkeys([*COMMON_KU_TYPES, *profile_types]))


def contradiction_id(a: str, b: str) -> str:
    """The same pair always gives the same id, so a repeat changes nothing."""
    low, high = sorted((a, b))
    return f"{low}|{high}"


def validity_of(data: dict[str, Any], open_contradicted: set[str], ku_id: str) -> str:
    if data.get("replaced_by"):
        return "replaced"
    return "contradicted" if ku_id in open_contradicted else "in_force"
