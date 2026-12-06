"""``doc.list``: the documents of a base with their file-axis state, filtered and paginated.

``state`` and ``duplicate`` are derived on every call from the projection and the id of the latest
**completed** scan (``status.py``), so the list always agrees with the ``counts`` of a scan.

``level`` is the analysis level of a document: ``L1`` when both the document record and its
content record carry the pre-qualification stamp of the current producer, ``L0`` otherwise (the
provisional rule of Phase 29, ``status.level``; the analysis phases refine it). The scan's L1
pre-qualification writes the stamps, so a document is ``L0`` until a scan has pre-qualified it
and its content. The ``level`` filter compares this derived value; any value other than ``L0``
or ``L1`` is an ``invalid_argument``.

Pagination is by keyset on ``doc_id``: ``cursor`` is the ``doc_id`` of the last item of the
previous page, ``next_cursor`` is null on the last page. ``path_prefix`` is a plain string prefix
of the stored path (case-sensitive, ``/`` separated).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import Page, PageParams, command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.status import PREQUAL_PRODUCER as PREQUAL_PRODUCER  # re-exported
from telcontar.core.state.status import FileState, Level, level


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
        found = level(
            doc_producer=row["prequal_producer"],
            content_producer=content_producers.get(row["content_id"]),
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
