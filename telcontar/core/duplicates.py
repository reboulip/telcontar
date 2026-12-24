"""Groups of identical files and the copy to keep in each."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from posixpath import basename, dirname, splitext
from typing import Any

from telcontar.core.repository.base import KnowledgeBase


def looks_like_a_copy(path: str) -> bool:
    """True when the file name is one a copy gets by default, so another copy is likelier the original."""
    stem = splitext(basename(path))[0]
    return bool(re.match(r"^(copie de|copy of|kopie von) ", stem, re.I)) or bool(
        re.search(r"( - (copie|copy|kopie)( \(\d+\))?| \(\d+\))$", stem, re.I)
    )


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
                looks_like_a_copy(r["path"]),  # "Copie de x", "x (2)": the original name wins
                -population[dirname(r["path"])],
                mtimes.get(r["path"], 1 << 62),
                len(r["path"]),
                r["path"].casefold(),
                r["path"],
            )
        )
    return list(by_content.values())
