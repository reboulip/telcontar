"""``kb.duplicates``: groups of identical files (same bytes) and the copy to keep in each.

Exact duplicates only (the same content id), among the live documents of the latest scan. The
canonical copy is one the user has not set aside (excluded, quarantined), then the one in the most populated folder; ties go to the oldest file (lowest
``mtime_ns``), then the shortest path, then the path compared without case, then the raw path.
That rule is a pure function of the scan, so the same base always gives the same answer. The user
can still choose another copy: a plan only trashes what a person approved.
"""

from __future__ import annotations


from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.duplicates import duplicate_groups
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.base import KnowledgeBase


class DuplicatesParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Copy(BaseModel):
    doc_id: str
    path: str


class DuplicateGroup(BaseModel):
    content_id: str
    canonical: Copy
    copies: list[Copy]
    paths: list[str]
    """Every path of the group, sorted (the keys the first ``tct duplicates`` printed)."""


class DuplicatesResult(BaseModel):
    groups: list[DuplicateGroup]
    files: int
    extra: int
    """Copies beyond the canonical one: what a cleanup would trash."""


@command("kb.duplicates", params=DuplicatesParams, result=DuplicatesResult, read_only=True)
def kb_duplicates(ctx: CallContext, params: DuplicatesParams) -> DuplicatesResult:
    """List groups of identical files with the copy to keep in each, from the latest scan."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    groups = []
    for members in duplicate_groups(kb):
        copies = [Copy(doc_id=r["doc_id"], path=r["path"]) for r in members]
        groups.append(
            DuplicateGroup(
                content_id=members[0]["content_id"],
                canonical=copies[0],
                copies=copies[1:],
                paths=sorted(c.path for c in copies),
            )
        )
    groups.sort(key=lambda g: (-(len(g.copies) + 1), g.paths[0]))
    files = sum(len(group.paths) for group in groups)
    return DuplicatesResult(groups=groups, files=files, extra=files - len(groups))
