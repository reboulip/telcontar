"""Groups of identical files and the copy to keep in each."""

from __future__ import annotations

from collections import Counter, defaultdict
from posixpath import dirname
from typing import Any

from telcontar.core.repository.base import KnowledgeBase


def duplicate_groups(kb: KnowledgeBase) -> list[list[dict[str, Any]]]:
    """The document rows of each group of identical files, the one to keep first."""
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
    population = Counter(dirname(r["path"]) for r in rows if r["missing_since"] is None)
    mtimes = {
        row["path"]: row["mtime_ns"]
        for row in kb.state.query("SELECT path, mtime_ns FROM fingerprints")
    }
    by_content: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["duplicate"]:
            by_content[row["content_id"]].append(row)
    for members in by_content.values():
        members.sort(
            key=lambda r: (
                bool(
                    r["excluded"] or r["quarantined"]
                ),  # a copy the user set aside is not the one to keep
                -population[dirname(r["path"])],
                mtimes.get(r["path"], 1 << 62),
                len(r["path"]),
                r["path"].casefold(),
                r["path"],
            )
        )
    return list(by_content.values())
