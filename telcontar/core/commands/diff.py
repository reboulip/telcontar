"""``kb.diff``: what changed in a base since a point in time (what ``tct diff`` prints).

``since`` is a date (midnight UTC, included), a date-time with a time zone (included), a history
event id or a scan id (the moment of that event, excluded: only what came after it). The answer comes from the projection: a document is
``new`` if first seen at or after the point, ``modified`` or ``moved`` if its last change is at or
after the point and it was first seen before, ``missing`` if it went missing at or after the point.
Only the last change of a document is known, so a document modified twice shows its last change.
Lists are sorted by path and capped at ``limit`` entries each (``truncated`` says so).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.clock import parse_iso, to_iso
from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid
from telcontar.core.repository.base import KnowledgeBase


class DiffParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    since: str
    limit: int = Field(default=200, ge=1, le=5000)


class Moved(BaseModel):
    from_: str = Field(serialization_alias="from")
    to: str

    model_config = ConfigDict(serialize_by_alias=True)


class DiffResult(BaseModel):
    since: str
    new: list[str]
    modified: list[str]
    moved: list[Moved]
    missing: list[str]
    truncated: bool


@command("kb.diff", params=DiffParams, result=DiffResult, read_only=True)
def kb_diff(ctx: CallContext, params: DiffParams) -> DiffResult:
    """List the documents new, modified, moved or missing since a date, an event or a scan."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    moment, inclusive = _moment(kb, params.since)
    point = to_iso(moment)

    def after(stamp: str) -> bool:
        return stamp >= point if inclusive else stamp > point

    new: list[str] = []
    modified: list[str] = []
    moved: list[Moved] = []
    missing: list[str] = []
    for row in kb.state.query("SELECT * FROM documents WHERE ignored = 0 ORDER BY path"):
        first = row["first_seen_at"] or ""
        change = row["last_change_at"] or ""
        if row["missing_since"] is not None:
            if after(row["missing_since"]):
                missing.append(row["path"])
        elif first and after(first):
            new.append(row["path"])
        elif change and after(change) and row["last_change_kind"] == "modified":
            modified.append(row["path"])
        elif change and after(change) and row["last_change_kind"] == "moved":
            moved.append(Moved(from_=row["last_change_from"] or "", to=row["path"]))
    cap = params.limit
    return DiffResult(
        since=point,
        new=new[:cap],
        modified=modified[:cap],
        moved=moved[:cap],
        missing=missing[:cap],
        truncated=any(len(found) > cap for found in (new, modified, moved, missing)),
    )


def _moment(kb: KnowledgeBase, since: str) -> tuple[datetime, bool]:
    """The point in time, and whether a change exactly at it counts."""
    text = since.strip()
    if is_ulid(text.upper()):
        found = kb.history.find(text)
        if found is None:  # not an event id: a scan id
            page = kb.history.query(kinds=["scan"], limit=500)
            found = next((e for e in page.events if e.data.get("scan_id") == text.upper()), None)
        if found is None:
            raise TctError(
                ErrorCode.invalid_argument,
                f"no event or scan has the id {text}",
                "Use a date, a date-time with a time zone, or an id shown by `tct log`.",
            )
        return parse_iso(found.at), False
    if len(text) == 10:
        try:
            return datetime.combine(date.fromisoformat(text), time.min, tzinfo=UTC), True
        except ValueError:
            pass  # fall through: parse_iso reports it
    return parse_iso(text), True
