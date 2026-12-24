"""The file axis of a document, derived from stored facts (ADR-31). Pure functions, no database.

``state.db`` keeps the raw inputs (``ignored``, ``missing``, ``last_change_*``); the state a reader
sees is computed here, from those inputs and the id of the latest **completed** scan. That keeps
``state.db`` free of history, so deleting it and rebuilding gives the very same data.

Derivation order, first match wins:

1. the path matches the current ``.tctignore``                     -> ``ignored``
2. the document is marked missing                                   -> ``missing``
3. its last change was made by the latest completed scan            -> that change's kind
   (``new``, ``modified`` or ``moved``)
4. otherwise                                                        -> ``unchanged``

``duplicate`` is a separate flag (it combines with the state): true for a live document (neither
missing nor ignored) when at least two live documents share its ``content_id``. ``from`` is the old
path of a document whose state is ``moved``.

``level`` is the provisional analysis level of a document (Phase 29): ``L1`` once the L1
pre-qualification has stamped both the document record and its content record, ``L0`` before.
The later analysis levels replace this rule; the stamp producer is ``PREQUAL_PRODUCER``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any, Literal

FileState = Literal["new", "unchanged", "modified", "moved", "missing", "ignored"]
FILE_STATES: tuple[FileState, ...] = ("new", "unchanged", "modified", "moved", "missing", "ignored")
CHANGE_KINDS: frozenset[str] = frozenset({"new", "modified", "moved"})

Level = Literal["L0", "L1", "L2", "L3", "L4"]
LEVELS: tuple[Level, ...] = ("L0", "L1", "L2", "L3", "L4")
PREQUAL_PRODUCER = "tct-prequal@1"
"""The producer (and version) of the L1 pre-qualification. A stamp with another producer is out of
date: the sweep runs again on that record. Bump the number when the rules change."""


def file_state(
    *,
    ignored: bool,
    missing: bool,
    last_change_kind: str | None,
    last_change_scan: str | None,
    latest_scan: str | None,
) -> FileState:
    """The state of one document. ``latest_scan`` is ``None`` when no scan has completed."""
    if ignored:
        return "ignored"
    if missing:
        return "missing"
    if (
        latest_scan is not None
        and last_change_scan == latest_scan
        and last_change_kind in CHANGE_KINDS
    ):
        if last_change_kind == "new":
            return "new"
        if last_change_kind == "modified":
            return "modified"
        return "moved"
    return "unchanged"


def level(*, doc_producer: str | None, content_producer: str | None) -> Level:
    """The floor of a document's level: ``L1`` when the pre-qualification stamp of its document
    record and the one of its content record both carry the current producer, else ``L0``.
    ``knowledge.doc_level`` raises it from the sources of the required fields."""
    if doc_producer == PREQUAL_PRODUCER and content_producer == PREQUAL_PRODUCER:
        return "L1"
    return "L0"


def is_live(row: Mapping[str, Any]) -> bool:
    """A live document is on disk as far as the records know: neither missing nor ignored."""
    return row["missing_since"] is None and not row["ignored"]


def annotate_states(
    rows: Iterable[Mapping[str, Any]],
    latest_scan: str | None,
    copies: Mapping[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Each ``documents`` row as a dict, plus ``state``, ``duplicate`` and ``from``.

    ``duplicate`` counts the live documents of each content across ``rows``, which must then hold
    every document of these contents, or it takes ``copies``, that count by content id.
    """
    rows = list(rows)
    shared = copies
    if shared is None:
        shared = Counter(row["content_id"] for row in rows if is_live(row))
    annotated = []
    for row in rows:
        state = file_state(
            ignored=bool(row["ignored"]),
            missing=row["missing_since"] is not None,
            last_change_kind=row["last_change_kind"],
            last_change_scan=row["last_change_scan"],
            latest_scan=latest_scan,
        )
        annotated.append(
            {
                **row,
                "state": state,
                "duplicate": is_live(row) and shared[row["content_id"]] > 1,
                "from": row["last_change_from"] if state == "moved" else None,
            }
        )
    return annotated
