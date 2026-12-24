"""``doc.list``: the documents of a base with their file-axis state, filtered and paginated.

``state`` and ``duplicate`` are derived on every call from the projection and the id of the latest
**completed** scan (``status.py``), so the list always agrees with the ``counts`` of a scan.

``level`` is the analysis level of a document (``knowledge.doc_level``): the floor ``L1`` when
both the document record and its content record carry the pre-qualification stamp of the current
producer, ``L0`` otherwise (``status.level``), raised to the weakest source among the profile's
required fields once all of them have a value. The ``level`` filter compares this derived value;
any value other than ``L0`` to ``L4`` is an ``invalid_argument``.

Pagination is by keyset on ``doc_id``: ``cursor`` is the ``doc_id`` of the last item of the
previous page, ``next_cursor`` is null on the last page. ``path_prefix`` is a plain string prefix
of the stored path (case-sensitive, ``/`` separated).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import Page, PageParams, command
from telcontar.core.context import CallContext
from telcontar.core.documents import (
    ContentRepository,
    DocumentRepository,
    dump_record,
    merged_fields,
)
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles import Profile, load_profile
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.knowledge import (
    doc_level,
    field_score,
    merged_field_rows,
    stale_reasons,
)
from telcontar.core.state.status import PREQUAL_PRODUCER as PREQUAL_PRODUCER  # re-exported
from telcontar.core.state.status import FileState, Level, level


def _profile(kb: KnowledgeBase) -> Profile:
    return load_profile(kb.settings.profile, root=kb.root)


class DocListParams(PageParams):
    """Filters: ``state`` (any of), ``level``, ``path_prefix``. No filter lists every document."""

    state: list[FileState] | None = None
    level: Level | None = None
    path_prefix: str | None = None


class DocItem(BaseModel):
    """One document. ``from`` is the previous path of a ``moved`` document, else null."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    doc_id: str
    path: str
    state: FileState
    duplicate: bool
    content_id: str
    from_: str | None = Field(default=None, alias="from")
    level: Level


@command("doc.list", params=DocListParams, result=Page[DocItem], read_only=True)
def doc_list(ctx: CallContext, params: DocListParams) -> Page[DocItem]:
    """List documents with their state, duplicate flag and level, filtered and paginated."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
    content_producers = {
        row["content_id"]: row["prequal_producer"]
        for row in kb.state.query("SELECT content_id, prequal_producer FROM contents")
    }
    profile = _profile(kb)
    required = profile.required_fields()
    stored = kb.state.field_rows()
    wanted_states = set(params.state or ())
    items: list[DocItem] = []
    more = False
    for row in rows:  # ordered by doc_id
        if params.cursor is not None and row["doc_id"] <= params.cursor:
            continue
        if wanted_states and row["state"] not in wanted_states:
            continue
        if params.path_prefix is not None and not row["path"].startswith(params.path_prefix):
            continue
        found = doc_level(
            level(
                doc_producer=row["prequal_producer"],
                content_producer=content_producers.get(row["content_id"]),
            ),
            required,
            merged_field_rows(
                stored.get(("doc", row["doc_id"]), {}),
                stored.get(("content", row["content_id"]), {}),
            ),
        )
        if params.level is not None and found != params.level:
            continue
        if len(items) == params.limit:
            more = True
            break
        items.append(
            DocItem.model_validate(
                {
                    "doc_id": row["doc_id"],
                    "path": row["path"],
                    "state": row["state"],
                    "duplicate": bool(row["duplicate"]),
                    "content_id": row["content_id"],
                    "from": row["from"],
                    "level": found,
                }
            )
        )
    return Page[DocItem](items=items, next_cursor=items[-1].doc_id if more else None)


class DocGetParams(BaseModel):
    """``doc`` is a document id or a base-relative path (``/`` separated)."""

    model_config = ConfigDict(extra="forbid")

    doc: str


class DocDetail(BaseModel):
    """One document with everything the records know of it (what ``tct show`` prints).

    ``fields`` is the value a reader sees for each field (strongest source wins) plus its
    provenance, ``owner`` (``doc`` or ``content``), ``stale`` (the reasons it is out of date, empty
    when current) and ``reliability`` (source weight times confidence). ``same_content`` lists the other live
    paths that hold the same bytes.
    """

    doc_id: str
    path: str
    state: FileState
    duplicate: bool
    content_id: str
    from_: str | None = Field(default=None, alias="from")
    level: Level
    size: int
    first_seen: dict[str, Any]
    last_change: dict[str, Any]
    missing: dict[str, Any] | None
    versions: list[dict[str, Any]]
    locations: list[dict[str, Any]]
    fields: dict[str, dict[str, Any]]
    proposals: dict[str, list[dict[str, Any]]]
    markers: dict[str, Any]
    embedded: dict[str, Any] | None
    same_content: list[str]

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


def find_row(kb: KnowledgeBase, ref: str) -> tuple[Any, list[Any]]:
    """The state row of the document an id or a base-relative path names (and all rows), or an error."""
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
    row = next((r for r in rows if r["doc_id"] == ref.upper()), None)
    if row is None:
        matches = [r for r in rows if r["path"] == ref]
        row = next((r for r in matches if r["missing_since"] is None), None) or (
            matches[-1] if matches else None
        )
    if row is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"no document has the id or the path {ref!r}",
            "Give a document id or a path relative to the base, with / separators.",
        )
    return row, rows


@command("doc.get", params=DocGetParams, result=DocDetail, read_only=True)
def doc_get(ctx: CallContext, params: DocGetParams) -> DocDetail:
    """Show one document: state, level, history of its content and paths, fields with provenance."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    row, rows = find_row(kb, params.doc)
    docs = DocumentRepository(kb.records, clock=ctx.engine.clock)
    contents = ContentRepository(kb.records, clock=ctx.engine.clock)
    doc = docs.get(row["doc_id"])
    content = contents.get(row["content_id"])
    if doc is None or content is None:
        raise TctError(ErrorCode.kb_invalid, f"the records of {row['doc_id']} are missing")
    stored = kb.state.field_rows()
    profile = _profile(kb)
    seen = merged_field_rows(
        stored.get(("doc", row["doc_id"]), {}), stored.get(("content", row["content_id"]), {})
    )
    fields = {}
    for name, value in merged_fields(doc, content).items():
        owner = "doc" if doc.fields.get(name) is value else "content"
        reasons = stale_reasons(profile, name, seen[name], row["content_id"])
        fields[name] = {
            **dump_record(value),
            "owner": owner,
            "stale": reasons,
            "reliability": round(field_score(seen[name], profile.weights()), 4),
        }
    failed = content.markers.failed
    proposals = {
        name: [dump_record(value) for value in values]
        for source in (doc.proposals, content.proposals)
        for name, values in source.items()
    }
    return DocDetail.model_validate(
        {
            "doc_id": row["doc_id"],
            "path": doc.path,
            "state": row["state"],
            "duplicate": bool(row["duplicate"]),
            "content_id": doc.content_id,
            "from": row["from"],
            "level": doc_level(
                level(
                    doc_producer=row["prequal_producer"],
                    content_producer=content.prequal.producer if content.prequal else None,
                ),
                profile.required_fields(),
                merged_field_rows(
                    stored.get(("doc", row["doc_id"]), {}),
                    stored.get(("content", row["content_id"]), {}),
                ),
            ),
            "size": content.size,
            "first_seen": dump_record(doc.first_seen),
            "last_change": dump_record(doc.last_change),
            "missing": None if doc.missing is None else dump_record(doc.missing),
            "versions": [dump_record(v) for v in doc.versions],
            "locations": [dump_record(v) for v in doc.locations],
            "fields": fields,
            "proposals": proposals,
            "markers": {
                "excluded": doc.markers.excluded,
                "quarantined": doc.markers.quarantined,
                "trashed": doc.markers.trashed,
                "failed": None if failed is None else dump_record(failed),
            },
            "embedded": content.embedded,
            "same_content": sorted(
                r["path"]
                for r in rows
                if r["content_id"] == doc.content_id
                and r["doc_id"] != row["doc_id"]
                and r["missing_since"] is None
                and not r["ignored"]
            ),
        }
    )
