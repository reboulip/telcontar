"""``sheet.review`` and ``sheet.decide``: the user accepts the sections of the identity sheet one by
one, or says what to write again (ADR-48). The assistant finds the comments at its next discovery."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.clock import to_iso
from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.identity import SECTION_NAMES, IdentitySheet
from telcontar.core.provenance import FieldSource
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers
from telcontar.core.sheet import current_sheet, inspect, render_readme, save_sheet, with_edits


class SheetRow(BaseModel):
    name: str
    text: str
    decided: Literal["confirmed", "commented"] | None
    comment: str


class SheetReview(BaseModel):
    kind: Literal["sheet"] = "sheet"
    rows: list[SheetRow]


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


def _shown(kb: KnowledgeBase) -> IdentitySheet:
    """The latest sheet, with what the user wrote in the README since."""
    found = current_sheet(kb)
    return with_edits(found[1], inspect(kb)) if found else IdentitySheet()


@command("sheet.review", params=NoParams, result=SheetReview, read_only=True)
def sheet_review(ctx: CallContext, params: NoParams) -> SheetReview:
    """The sections of the identity sheet, and what the user decided on each."""
    return SheetReview(
        rows=[
            SheetRow(
                name=s.name,
                text=neutralise_markers(s.text),
                decided="commented"
                if s.comment
                else "confirmed"
                if s.status == "confirmed"
                else None,
                comment=neutralise_markers(s.comment),
            )
            for s in _shown(_kb(ctx)).sections
            if s.text
        ]
    )


class SheetDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=50)
    text: str = Field(description="The words on screen: other words are not decided.")
    comment: str = Field(
        default="", max_length=2000, description="What to write again. Empty: accepted."
    )


class SheetDecideParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[SheetDecision] = Field(min_length=1, max_length=len(SECTION_NAMES))
    via: str | None = None


class SheetDecided(BaseModel):
    saved: int
    dropped: list[str]
    """Sections whose words changed since the user read them."""
    readme: str


@command("sheet.decide", params=SheetDecideParams, result=SheetDecided, read_only=False)
def sheet_decide(ctx: CallContext, params: SheetDecideParams) -> SheetDecided:
    """The user accepts a section as it is written, or comments on it."""
    who = ctx.require_user_or_form("the review of the identity sheet", params.via)
    kb = _kb(ctx)
    now = to_iso(ctx.now())
    dropped: list[str] = []
    with ctx.write_lock():
        # What the user wrote in README.md first: an edit read back later would undo a decision.
        render_readme(kb, actor=ctx.actor, now=now)
        if inspect(kb).state == "edited":
            raise TctError(
                ErrorCode.write_refused,
                "README.md changed and is open in another program",
                "Close it, then answer again.",
            )
        sheet = _shown(kb)
        by_name = {s.name: s for s in sheet.sections}
        for item in params.decisions:
            section = by_name.get(item.name)
            if section is None or neutralise_markers(section.text) != item.text:
                dropped.append(item.name)
                continue
            if comment := item.comment.strip():
                changes = {"comment": comment, "status": "hypothesis", "at": now}
            else:
                human = {"source": FieldSource.human, "producer": who}
                changes = {"comment": "", "status": "confirmed", "at": now, **human}
            by_name[item.name] = section.model_copy(update=changes)
        decided = IdentitySheet(sections=[by_name[s.name] for s in sheet.sections])
        if len(dropped) < len(params.decisions):
            save_sheet(kb, decided, actor=ctx.actor, now=now, via=who, session_id=None)
        readme = render_readme(kb, actor=ctx.actor, now=now)
    return SheetDecided(saved=len(params.decisions) - len(dropped), dropped=dropped, readme=readme)
