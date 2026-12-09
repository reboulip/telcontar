"""Discovery sampling: which documents to read next, and when to stop. Pure functions.

A round draws a small, varied sample so that a model can form hypotheses about a base without
reading it all. The draw is deterministic (ties go by path) and explains each pick with a reason:

* ``zone``: the largest unread file of a zone nobody read yet (a zone is a folder at depth 1; if one
  folder holds 90 % of the documents or more the zones go one level deeper, up to depth 3);
* ``pivot``: a file that exists in many copies (it matters to someone);
* ``outlier``: a file of the rarest format;
* ``fill``: round-robin over the zones, least read first.

Shortcut: no ``oldest``/``newest`` pick. No date is known before the analysis; ``first_seen`` of a
bulk-dumped folder is the same for every file. Add them once ``date`` fields exist (Phase 34 AM).
"""

from __future__ import annotations

import hashlib
import json
import math
import posixpath
from collections import Counter
from dataclasses import dataclass
from typing import Any

MAX_DEPTH = 3
CONCENTRATION = 0.9


@dataclass(frozen=True)
class Doc:
    doc_id: str
    path: str
    content_id: str
    size: int


def folder(path: str, depth: int) -> str:
    parts = path.split("/")[:-1][:depth]
    return "/".join(parts) or "."


def zone_depth(docs: list[Doc]) -> int:
    """Depth 1, or deeper while one zone holds 90 % of the documents and has sub-folders."""
    depth = 1
    while depth < MAX_DEPTH and docs:
        zones = Counter(folder(d.path, depth) for d in docs)
        top, count = zones.most_common(1)[0]
        deeper = {folder(d.path, depth + 1) for d in docs if folder(d.path, depth) == top}
        if count / len(docs) < CONCENTRATION or len(deeper) < 2:
            break
        depth += 1
    return depth


def population(docs: list[Doc]) -> tuple[list[Doc], dict[str, int]]:
    """One document per content (the first path), and how many copies each content has."""
    copies = Counter(d.content_id for d in docs)
    first: dict[str, Doc] = {}
    for doc in sorted(docs, key=lambda d: d.path):
        first.setdefault(doc.content_id, doc)
    return sorted(first.values(), key=lambda d: d.path), dict(copies)


def round_size(count: int, ratio: float, cap: int, remaining: int) -> int:
    return min(cap, max(1, math.ceil(ratio * count)), remaining)


def draw(
    docs: list[Doc], taken: set[str], size: int, copies: dict[str, int]
) -> list[dict[str, Any]]:
    """The next ``size`` picks from ``docs`` (already one per content), skipping ``taken`` ids."""
    depth = zone_depth(docs)
    zone_of = {d.doc_id: folder(d.path, depth) for d in docs}
    left = [d for d in docs if d.doc_id not in taken]
    by_zone: dict[str, list[Doc]] = {}
    for doc in left:
        by_zone.setdefault(zone_of[doc.doc_id], []).append(doc)
    for items in by_zone.values():
        items.sort(key=lambda d: (-d.size, d.path))  # the largest first, ties by path
    total = Counter(zone_of.values())
    read = Counter(zone_of[i] for i in taken if i in zone_of)
    picks: list[dict[str, Any]] = []
    chosen: set[str] = set()

    def add(doc: Doc, reason: str, detail: str) -> None:
        if len(picks) < size and doc.doc_id not in chosen:
            chosen.add(doc.doc_id)
            zone = zone_of[doc.doc_id]
            by_zone[zone].remove(doc)
            read[zone] += 1
            picks.append(
                {"doc_id": doc.doc_id, "path": doc.path, "zone": zone, "reason": reason,
                 "detail": detail, "state": "picked"}
            )  # fmt: skip

    for zone in sorted(total, key=lambda z: (-total[z], z)):  # the largest zones first
        if not read[zone] and by_zone.get(zone):
            add(by_zone[zone][0], "zone", zone)
    pivots = sorted((d for d in left if copies.get(d.content_id, 1) > 1),
                    key=lambda d: (-copies[d.content_id], d.path))  # fmt: skip
    if pivots:
        add(pivots[0], "pivot", f"{copies[pivots[0].content_id]} copies")
    formats = Counter(posixpath.splitext(d.path)[1].lower() or "(none)" for d in docs)
    outliers = sorted(
        (d for d in left if d.doc_id not in chosen),
        key=lambda d: (formats[posixpath.splitext(d.path)[1].lower() or "(none)"], d.path),
    )
    if outliers:
        ext = posixpath.splitext(outliers[0].path)[1].lower() or "(none)"
        add(outliers[0], "outlier", ext)
    while len(picks) < size and any(by_zone.values()):
        zones = [z for z in by_zone if by_zone[z]]
        zone = min(zones, key=lambda z: (read[z] / total[z], z))
        add(by_zone[zone][0], "fill", zone)
    return picks


def digest(hypotheses: list[dict[str, Any]]) -> str:
    """A fingerprint of what the model believes: it is stable when a round changes none of it."""
    rows = sorted(
        (h["id"], h["status"], " ".join(str(h["statement"]).lower().split())) for h in hypotheses
    )
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()[:16]


def zones_report(docs: list[Doc], taken: set[str]) -> list[dict[str, Any]]:
    depth = zone_depth(docs)
    total: Counter[str] = Counter()
    read: Counter[str] = Counter()
    for doc in docs:
        zone = folder(doc.path, depth)
        total[zone] += 1
        read[zone] += doc.doc_id in taken
    return [{"zone": z, "documents": total[z], "read": read[z]} for z in sorted(total)]


def stop_state(
    zones: list[dict[str, Any]],
    rounds: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    closed: bool,
) -> dict[str, Any]:
    """Computed on every call, never stored. Done needs all three: every zone read at least once,
    a stable round (the last one closed without changing a hypothesis), and the user's agreement."""
    uncovered = [z["zone"] for z in zones if not z["read"]]
    last = rounds[-1] if rounds else None
    stable = bool(
        len(rounds) >= 2
        and last is not None
        and all(p["state"] != "picked" for p in last["picks"])
        and last["digest_at_start"] == digest(hypotheses)
    )
    return {
        "zones_covered": not uncovered,
        "uncovered": uncovered,
        "stable": stable,
        "agreed": closed,
        "done": not uncovered and stable and closed,
    }
