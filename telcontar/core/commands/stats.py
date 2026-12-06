"""``kb.stats``: an inventory of a base that needs no model (what ``tct stats --json`` prints).

The result is deterministic: no timestamp, every list sorted. Only live documents (neither
missing nor ignored) count, except ``by_state`` which counts every document. ``folders`` groups
live documents by their first ``depth`` path segments; a file at the root belongs to ``.``.
``years`` comes from the value of the ``date`` field a reader sees (strongest source, then the
newest, then the content's); ``coverage`` is the number of live documents that have each field.
"""

from __future__ import annotations

import json
import posixpath
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.provenance import DEFAULT_WEIGHTS, FieldSource
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.status import FILE_STATES, is_live


class StatsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depth: int = Field(default=1, ge=1, le=8)


class FolderCount(BaseModel):
    path: str
    documents: int


class StatsResult(BaseModel):
    documents: int
    by_state: dict[str, int]
    duplicates: int
    contents: int
    size_bytes: int
    formats: dict[str, int]
    folders: list[FolderCount]
    years: dict[str, int]
    coverage: dict[str, int]


@command("kb.stats", params=StatsParams, result=StatsResult, read_only=True)
def kb_stats(ctx: CallContext, params: StatsParams) -> StatsResult:
    """Count the documents of a base by state, format, folder, year and metadata coverage."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
    live = [row for row in rows if is_live(row)]
    live_ids = {row["doc_id"] for row in live}
    sizes = {row["content_id"]: row["size"] for row in kb.state.query("SELECT * FROM contents")}
    live_contents = {row["content_id"] for row in live}
    folders = Counter(_folder(row["path"], params.depth) for row in live)
    formats = Counter(posixpath.splitext(row["path"])[1].lower() or "(none)" for row in live)
    by_state = Counter(row["state"] for row in rows)
    owner_doc = {row["doc_id"]: row["content_id"] for row in live}
    content_docs: dict[str, list[str]] = {}
    for doc_id, content_id in owner_doc.items():
        content_docs.setdefault(content_id, []).append(doc_id)
    best: dict[tuple[str, str], tuple[float, str, int, object]] = {}
    covered: dict[str, set[str]] = {}
    for field in kb.state.query("SELECT * FROM fields"):
        targets = (
            [field["owner_id"]]
            if field["owner_kind"] == "doc"
            else content_docs.get(field["owner_id"], [])
        )
        for doc_id in targets:
            if doc_id not in live_ids:
                continue
            covered.setdefault(field["name"], set()).add(doc_id)
            rank = (
                DEFAULT_WEIGHTS[FieldSource(field["source"])],
                field["at"],
                1 if field["owner_kind"] == "content" else 0,
                field["value_json"],
            )
            key = (doc_id, field["name"])
            if field["name"] == "date" and (key not in best or rank[:3] >= best[key][:3]):
                best[key] = rank
    years = Counter(year for rank in best.values() if (year := _year(str(rank[3]))) is not None)
    return StatsResult(
        documents=len(live),
        by_state={state: by_state.get(state, 0) for state in FILE_STATES},
        duplicates=sum(1 for row in live if row["duplicate"]),
        contents=len(live_contents),
        size_bytes=sum(sizes.get(content_id, 0) for content_id in live_contents),
        formats=dict(sorted(formats.items())),
        folders=[FolderCount(path=p, documents=n) for p, n in sorted(folders.items())],
        years=dict(sorted(years.items())),
        coverage={name: len(ids) for name, ids in sorted(covered.items())},
    )


def _folder(path: str, depth: int) -> str:
    parts = path.split("/")[:-1][:depth]
    return "/".join(parts) or "."


def _year(value_json: str) -> str | None:
    try:
        value = json.loads(value_json)
    except ValueError:
        return None
    text = str(value)[:4]
    return text if len(text) == 4 and text.isdigit() else None
