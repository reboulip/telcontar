"""Worklists: which fields of which documents a runtime must produce, and which fragments to read.

``analyze`` (the job) builds a worklist; ``worklist.next`` serves it in batches. Both use the rules
here. A document is *current at a depth* when each required field of the profile has a value that is
not stale and whose source reaches the depth (``L2`` = a model read an excerpt, ``L3`` = the whole
text; a human value counts for both). A value that already outranks what the depth would write
(MEC-05: an embedded title, 0.8, beats an excerpt reading, 0.7) is not asked for again: a model's
answer could not replace it. The reading *basis* of a fragment is ``(doc_id, depth,
text_hash)``: the same text of the same document is offered at most ``MAX_OFFERS`` times, even
after the document changed and got a new content id. An offer counts when the runtime reads the text,
not when the batch is served: a batch nobody read costs its documents nothing. Within one worklist,
an item is served at most ``MAX_OFFERS`` times, read or not.
"""

from __future__ import annotations

import fnmatch
import json
from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.profiles import Profile
from telcontar.core.state.knowledge import merged_field_rows, row_level, stale_reasons
from telcontar.core.state.status import LEVELS, FileState

Depth = Literal["L2", "L3"]
# P2 and P3 are L2 and L3 of a placement worklist: their offers are counted apart.
SOURCE_OF_DEPTH = {"L2": "excerpt", "L3": "fulltext", "P2": "excerpt", "P3": "fulltext"}
EXCERPT_TOKENS = 2000
MAX_OFFERS = 2
DEFAULT_BATCH_TOKENS = 30_000
PRODUCER_SKILL = "tct-analyse-document@1"


class Selection(BaseModel):
    """Which documents to analyse. No field set: every live document that is not current."""

    model_config = ConfigDict(extra="forbid")

    docs: list[str] | None = Field(default=None, description="Document ids or paths")
    state: list[FileState] | None = None
    path_prefix: str | None = None
    stale: bool = Field(default=False, description="Only documents with a stale field")
    reproduce_by: str | None = Field(
        default=None,
        description="Produce again the fields whose producer matches this pattern (`*` allowed)",
    )
    retry_failed: bool = Field(default=False, description="Try again documents whose text failed")
    placement_run: str | None = Field(
        default=None,
        description="Ask for the category of the documents this placement run left undecided",
    )


def rows_of(kb: Any, doc_id: str, content_id: str) -> dict[str, Mapping[str, Any]]:
    """The row a reader sees for each field of one document."""
    doc: dict[str, Mapping[str, Any]] = {}
    content: dict[str, Mapping[str, Any]] = {}
    for row in kb.state.query(
        "SELECT * FROM fields WHERE (owner_kind = 'doc' AND owner_id = ?) "
        "OR (owner_kind = 'content' AND owner_id = ?)",
        (doc_id, content_id),
    ):
        (doc if row["owner_kind"] == "doc" else content)[row["name"]] = dict(row)
    return merged_field_rows(doc, content)


def wanted_fields(
    profile: Profile, depth: Depth, merged: Mapping[str, Mapping[str, Any]], content_id: str
) -> list[str]:
    """The required fields with no value, a stale one, or one whose ``row_level`` is below
    ``depth``: the same rule as the document's level, so a current document is at that level."""
    wanted = []
    for name in profile.required_fields():
        row = merged.get(name)
        if (
            row is None
            or stale_reasons(profile, name, row, content_id)
            or LEVELS.index(row_level(row)) < LEVELS.index(depth)
        ):
            wanted.append(name)
    return wanted


def reproduced_fields(merged: Mapping[str, Mapping[str, Any]], pattern: str) -> list[str]:
    """The fields whose producer matches ``pattern`` (case-insensitive)."""
    return [
        name
        for name, row in merged.items()
        if fnmatch.fnmatchcase(row["producer"].casefold(), pattern.casefold())
    ]


def has_stale(profile: Profile, merged: Mapping[str, Mapping[str, Any]], content_id: str) -> bool:
    return any(
        name in profile.doc.fields and stale_reasons(profile, name, row, content_id)
        for name, row in merged.items()
    )


def excerpt(fragments: list[Any]) -> list[Any]:
    """The leading fragments up to ``EXCERPT_TOKENS`` tokens, at least one."""
    out: list[Any] = []
    used = 0
    for fragment in fragments:
        if out and used + fragment.tokens > EXCERPT_TOKENS:
            break
        out.append(fragment)
        used += fragment.tokens
    return out


def offer_counts(kb: Any, doc_id: str, depth: str, hashes: Iterable[str]) -> dict[str, int]:
    wanted = list(hashes)
    if not wanted:
        return {}
    marks = ",".join("?" * len(wanted))
    rows = kb.state.query(
        f"SELECT text_hash, count FROM offer WHERE doc_id = ? AND depth = ? "
        f"AND text_hash IN ({marks})",
        (doc_id, depth, *wanted),
    )
    return {r["text_hash"]: r["count"] for r in rows}


def count_read(kb: Any, doc_id: str, content_id: str, fragment_ids: Iterable[str], at: str) -> None:
    """A runtime read these fragments: count one offer for the served items they belong to. The caller
    holds the write lock. An item counts once each time it is served, however many pages it takes;
    several worklists that wait for the same text count once."""
    read = set(fragment_ids)
    waiting = kb.state.query(
        "SELECT i.worklist_id, i.seq, i.fragments_json, w.depth FROM worklist_item i "
        "JOIN worklist w ON w.worklist_id = i.worklist_id "
        "WHERE i.doc_id = ? AND i.content_id = ? AND i.status = 'offered'",
        (doc_id, content_id),
    )
    served = [(row, json.loads(row["fragments_json"])) for row in waiting]
    items = [(row, pieces) for row, pieces in served if any(p["id"] in read for p in pieces)]
    if not items:
        return
    offers = {(row["depth"], p["hash"]) for row, pieces in items for p in pieces}
    with kb.state.transaction() as conn:
        conn.executemany(
            "INSERT INTO offer(doc_id, depth, text_hash, count, at) VALUES (?, ?, ?, 1, ?) "
            "ON CONFLICT(doc_id, depth, text_hash) DO UPDATE SET count = count + 1, "
            "at = excluded.at",
            [(doc_id, depth, text_hash, at) for depth, text_hash in sorted(offers)],
        )
        conn.executemany(
            "UPDATE worklist_item SET status = 'read' WHERE worklist_id = ? AND seq = ?",
            [(row["worklist_id"], row["seq"]) for row, _ in items],
        )


def give_back(kb: Any, worklist_id: str, doc_ids: Iterable[str]) -> None:
    """The run stopped before the model could answer for these documents: undo what ``count_read``
    counted, or two stops would leave them out for good. The caller holds the write lock."""
    with kb.state.transaction() as conn:
        for doc_id in doc_ids:
            for row in conn.execute(
                "SELECT i.seq, i.fragments_json, w.depth FROM worklist_item i "
                "JOIN worklist w ON w.worklist_id = i.worklist_id "
                "WHERE i.worklist_id = ? AND i.doc_id = ? AND i.status = 'read'",
                (worklist_id, doc_id),
            ).fetchall():
                conn.executemany(
                    "UPDATE offer SET count = count - 1 "
                    "WHERE doc_id = ? AND depth = ? AND text_hash = ? AND count > 0",
                    [
                        (doc_id, row["depth"], text_hash)
                        for text_hash in {p["hash"] for p in json.loads(row["fragments_json"])}
                    ],
                )
                conn.execute(
                    "UPDATE worklist_item SET status = 'offered' WHERE worklist_id = ? AND seq = ?",
                    (worklist_id, row["seq"]),
                )


def producer_hint(model: str | None) -> str:
    return f"{model or '<model id>'} / {PRODUCER_SKILL}"


def json_dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)
