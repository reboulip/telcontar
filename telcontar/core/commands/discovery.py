"""``discovery.sample``, ``discovery.save`` and ``kb.readme``: the discovery journey (UC-DEC).

A model reads a small, varied sample of the documents, forms hypotheses, writes the sections of the
identity sheet and asks the user to confirm. The session and the sheet live in the records (kinds
``discovery`` and ``sheet``), so they survive a restart and a rebuild of ``state.db``. The sheet is
shown in the root ``README.md`` between two markers (``core/sheet.py``).

Trust: a model writes hypotheses and sections with a source that is not ``human``. Marking one
``confirmed`` raises trust: the user does it in ``tct`` or the app, or answers in the chat and the
model relays it (producer ``chat``, gate G4: Claude Desktop shows no form). The stored source
becomes ``human``. A model never overwrites a confirmed or human section with a mere hypothesis.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.clock import to_iso
from telcontar.core.commands import NoParams, command
from telcontar.core.commands.doc_write import EvidenceInput, ReadSource
from telcontar.core.context import CallContext
from telcontar.core.discovery import (
    Doc,
    digest,
    draw,
    population,
    round_size,
    stop_state,
    zones_report,
)
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.identity import (
    GUIDE,
    SECTION_NAMES,
    IdentitySheet,
    SheetSection,
    render_block,
)
from telcontar.core.ids import new_ulid
from telcontar.core.provenance import FieldSource
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line, wrap_untrusted
from telcontar.core.safety.egress import LOCAL_ACTORS
from telcontar.core.sheet import (
    README_NOTES,
    current_sheet,
    inspect,
    render_readme,
    save_sheet,
    with_edits,
)
from telcontar.core.state.status import is_live

_ZONE = re.compile(r"^zone:.{1,300}$")
MAX_ITEMS = 50


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


def _docs(kb: KnowledgeBase) -> list[Doc]:
    """The live documents a discovery may read: not excluded, quarantined, failed or trashed."""
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
    contents = {
        r["content_id"]: r
        for r in kb.state.query("SELECT content_id, size, failed_reason FROM contents")
    }
    return [
        Doc(r["doc_id"], r["path"], r["content_id"], int(contents[r["content_id"]]["size"]))
        for r in rows
        if is_live(r)
        and not (r["excluded"] or r["quarantined"] or r["trashed"])
        and r["content_id"] in contents
        and not contents[r["content_id"]]["failed_reason"]
    ]


def _session(kb: KnowledgeBase, session_id: str | None) -> tuple[str, dict[str, Any]]:
    if session_id is not None:
        data = kb.records.get("discovery", session_id)
        if data is None:
            raise TctError(
                ErrorCode.invalid_argument,
                f"no discovery session has the id {session_id}",
                "Call discovery_sample without session_id to open or resume one.",
            )
        return session_id, data
    for record_id, data in kb.records.live("discovery"):
        if data.get("status") == "open":
            return record_id, data
    return "", {}


def _picked(session: dict[str, Any]) -> set[str]:
    return {p["doc_id"] for r in session.get("rounds", []) for p in r["picks"]}


def _safe(text: object) -> str:
    """A folder or file name comes from the corpus: one bounded line with no forged marker."""
    return one_line(neutralise_markers(str(text)), 300)


def _zones(docs: list[Doc], read: set[str]) -> list[dict[str, Any]]:
    return [{**z, "zone": _safe(z["zone"])} for z in zones_report(docs, read)]


def _view(picks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {**p, "path": _safe(p["path"]), "zone": _safe(p["zone"]), "detail": _safe(p.get("detail", ""))}
        for p in picks
    ]  # fmt: skip


# -- discovery.sample ------------------------------------------------------------------------------


class SampleParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(
        default=None, max_length=100, description="Resume this session. Absent: the open one."
    )


class Pick(BaseModel):
    doc_id: str
    path: str
    zone: str
    reason: str
    detail: str
    state: str


class ZoneCount(BaseModel):
    zone: str
    documents: int
    read: int


class Stop(BaseModel):
    zones_covered: bool
    uncovered: list[str]
    stable: bool
    agreed: bool
    done: bool


class HypothesisView(BaseModel):
    id: str
    about: str
    statement: str
    status: str
    confidence: float


class SectionComment(BaseModel):
    name: str
    comment: str


class SampleResult(BaseModel):
    session_id: str
    round: int
    resumed: bool
    picks: list[Pick]
    population: int
    zones: list[ZoneCount]
    hypotheses: list[HypothesisView]
    stop: Stop
    sheet_version: int | None
    comments: list[SectionComment] = Field(default_factory=list)
    """What the user asked to write again in the sheet."""


def _hypotheses_view(session: dict[str, Any]) -> list[HypothesisView]:
    return [
        HypothesisView(
            id=h["id"],
            about=one_line(neutralise_markers(h["about"]), 100),
            statement=one_line(neutralise_markers(h["statement"]), 500),
            status=h["status"],
            confidence=h["confidence"],
        )
        for h in session.get("hypotheses", [])
    ]


def _answer(
    kb: KnowledgeBase, session_id: str, session: dict[str, Any], docs: list[Doc], resumed: bool
) -> SampleResult:
    rounds = session.get("rounds", [])
    zones = _zones(population(docs)[0], _picked(session) - _unread(session))
    sheet = current_sheet(kb)
    return SampleResult(
        session_id=session_id,
        round=len(rounds),
        resumed=resumed,
        picks=[Pick(**p) for p in _view(rounds[-1]["picks"])] if rounds else [],
        population=len(population(docs)[0]),
        zones=[ZoneCount(**z) for z in zones],
        hypotheses=_hypotheses_view(session),
        stop=Stop(
            **stop_state(
                zones, rounds, session.get("hypotheses", []), session.get("status") == "closed"
            )
        ),
        sheet_version=sheet[0] if sheet else None,
        comments=[
            SectionComment(name=s.name, comment=neutralise_markers(s.comment))
            for s in (sheet[1].sections if sheet else [])
            if s.comment
        ],
    )


def _unread(session: dict[str, Any]) -> set[str]:
    """Picked but skipped or not read yet: a skipped file was not read, so its zone is not covered."""
    return {
        p["doc_id"] for r in session.get("rounds", []) for p in r["picks"] if p["state"] != "read"
    }


@command("discovery.sample", params=SampleParams, result=SampleResult, read_only=False)
def discovery_sample(ctx: CallContext, params: SampleParams) -> SampleResult:
    """Open or resume the discovery session and give the next documents to read."""
    kb = _kb(ctx)
    docs = _docs(kb)
    if not docs:
        raise TctError(
            ErrorCode.invalid_argument,
            "the base has no document to sample",
            "Run kb_scan first (a scan finds the documents).",
        )
    now = to_iso(ctx.now())
    with ctx.write_lock():
        render_readme(kb, actor=ctx.actor, now=now)  # reads back what the user edited, first
        session_id, session = _session(kb, params.session_id)
        if session.get("status") == "closed":
            raise TctError(
                ErrorCode.invalid_argument,
                f"session {session_id} is closed",
                "Call discovery_sample without session_id to open a new one.",
            )
        if not session_id:
            session_id = new_ulid()
            session = dict[str, Any](status="open", created=now, rounds=[], hypotheses=[])
        rounds = session["rounds"]
        if rounds and any(p["state"] == "picked" for p in rounds[-1]["picks"]):
            return _answer(kb, session_id, session, docs, resumed=True)  # not read yet: resume
        unique, copies = population(docs)
        remaining = len(unique) - len(_picked(session))
        size = round_size(
            len(unique), kb.settings.discovery_ratio, kb.settings.discovery_cap, max(remaining, 0)
        )
        picks = draw(unique, _picked(session), size, copies) if size > 0 else []
        if picks:
            rounds.append(
                {
                    "n": len(rounds) + 1,
                    "picks": picks,
                    "digest_at_start": digest(session["hypotheses"]),
                    "at": now,
                }
            )
            kb.history.append(
                "discovery.round",
                actor=ctx.actor,
                summary=f"discovery round {len(rounds)}: {len(picks)} document(s)",
                data={"session_id": session_id, "round": len(rounds), "picks": len(picks)},
            )
        kb.records.upsert("discovery", session_id, session)
        kb.records.flush()
    return _answer(kb, session_id, session, docs, resumed=False)


# -- discovery.save --------------------------------------------------------------------------------


class SkippedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(max_length=100)
    reason: str = Field(max_length=200)


class HypothesisItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=20, description="`h3`: update this hypothesis.")
    about: str = Field(
        max_length=300, description="A section name (see the sheet) or `zone:<folder>`."
    )
    statement: str = Field(min_length=1, max_length=500)
    status: Literal["hypothesis", "refuted", "confirmed"] = Field(
        default="hypothesis", description="`confirmed` is for the user."
    )
    confidence: float = Field(ge=0, le=1)
    evidence: list[EvidenceInput] = Field(default_factory=list, max_length=10)
    source: ReadSource = "fulltext"
    producer: str = Field(min_length=1, max_length=200)


class SectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        max_length=50,
        description="; ".join(f"`{name}`: {what}" for name, what in GUIDE.items())
        + ". An older sheet can hold other names: move what is useful, then send them with no text (one the user confirmed stays).",
    )
    text: str = Field(
        max_length=4000,
        description="Markdown, a `## ` heading first. Empty: the section is left out. No `tct:` marker.",
    )
    status: Literal["hypothesis", "confirmed"] = Field(
        default="hypothesis", description="`confirmed` is for the user."
    )
    source: ReadSource = "fulltext"
    producer: str = Field(min_length=1, max_length=200)


class SaveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(max_length=100)
    read: list[str] = Field(default_factory=list, max_length=MAX_ITEMS, description="Doc ids read.")
    skipped: list[SkippedItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    hypotheses: list[HypothesisItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    sections: list[SectionItem] = Field(default_factory=list, max_length=len(SECTION_NAMES))
    close: bool = Field(default=False, description="Close the session: the user agrees it is done.")
    reason: str = Field(default="", max_length=500)


class SavedHypothesis(BaseModel):
    id: str
    status: str


class SavedSection(BaseModel):
    name: str
    changed: bool


class SaveResult(BaseModel):
    session_id: str
    round: int
    read: int
    skipped: int
    hypotheses: list[SavedHypothesis]
    sections: list[SavedSection]
    dropped: list[str]
    """Items a model sent over what the user confirmed: left out."""
    replaced_comments: list[SectionComment] = Field(default_factory=list)
    """What the user had asked about the sections written now: the new words must answer it."""
    readme: str
    readme_hint: str | None = None
    """Why README.md was left alone, for the user. A model never edits README.md itself."""
    sheet_version: int | None
    stop: Stop


def raises_trust(params: SaveParams) -> bool:
    return any(h.status == "confirmed" or h.source == "human" for h in params.hypotheses) or any(
        s.status == "confirmed" or s.source == "human" for s in params.sections
    )


def _problems(
    kb: KnowledgeBase, params: SaveParams, session: dict[str, Any]
) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    picked = _picked(session)
    for doc_id in [*params.read, *(s.doc_id for s in params.skipped)]:
        if doc_id not in picked:
            problems.append({"item": doc_id, "message": "not a document of this session's picks"})
    known = {h["id"] for h in session["hypotheses"]}
    for number, item in enumerate(params.hypotheses):
        where = f"hypotheses[{number}]"
        if item.id is not None and item.id not in known:
            problems.append({"item": where, "message": f"no hypothesis has the id {item.id}"})
        if item.about not in SECTION_NAMES and not _ZONE.match(item.about):
            problems.append({"item": where, "message": "about: a section name or zone:<folder>"})
        for evidence in item.evidence:
            if kb.records.get("fragment", evidence.fragment) is None:
                problems.append({"item": where, "message": f"unknown fragment {evidence.fragment}"})
    for number, section in enumerate(params.sections):
        where = f"sections[{number}]"
        if section.name not in SECTION_NAMES:
            problems.append({"item": where, "message": f"unknown section {section.name!r}"})
            continue
        try:
            SheetSection(
                name=section.name, text=section.text, source=FieldSource(section.source),
                producer=section.producer, at="x",
            )  # fmt: skip
        except ValueError as exc:
            problems.append({"item": where, "message": str(exc).splitlines()[-1][:200]})
    return problems


@command("discovery.save", params=SaveParams, result=SaveResult, read_only=False)
def discovery_save(ctx: CallContext, params: SaveParams) -> SaveResult:
    """Save what a discovery round read, the hypotheses, and the sheet sections; render the README."""
    kb = _kb(ctx)
    now = to_iso(ctx.now())
    with ctx.write_lock():
        session_id, session = _session(kb, params.session_id)
        if session.get("status") == "closed":
            raise TctError(ErrorCode.invalid_argument, f"session {session_id} is closed")
        errors = _problems(kb, params, session)
        if errors:
            raise TctError(
                ErrorCode.invalid_argument,
                f"{len(errors)} problem(s) found; nothing was written",
                "Fix the items listed in data.errors and send them again.",
                {"errors": errors[:20]},
            )
        # Gate G4 (user decision 2026-12-18): the user's answer in the chat confirms; no form.
        # A headless run or a `system` actor has no user to relay: person_or_chat refuses them.
        who = (
            "user"
            if ctx.human
            else ctx.person_or_chat("confirming discovery", None)
            if raises_trust(params)
            else ctx.actor
        )
        dropped: list[str] = []
        saved_h = _save_hypotheses(session, params, who, now, dropped)
        answered: list[SectionComment] = []
        sheet_version = _save_sections(kb, ctx, params, who, now, session_id, dropped, answered)
        for round_ in session["rounds"]:
            for pick in round_["picks"]:
                if pick["doc_id"] in params.read:
                    pick["state"] = "read"
                for skipped in params.skipped:
                    if pick["doc_id"] == skipped.doc_id and pick["state"] == "picked":
                        pick.update(state="skipped", detail=skipped.reason)
        if params.close:
            session.update(
                status="closed",
                closed={"by": ctx.actor, "reason": params.reason, "at": now},
            )
        kb.records.upsert("discovery", session_id, session)
        kb.records.flush()
        readme = render_readme(kb, actor=ctx.actor, now=now, session_id=session_id)
        if params.close:
            kb.history.append(
                "discovery.closed",
                actor=ctx.actor,
                summary=f"discovery session {session_id} closed",
                data={"session_id": session_id, "reason": params.reason},
            )
        current = current_sheet(kb)
    docs = _docs(kb)
    zones = _zones(population(docs)[0], _picked(session) - _unread(session))
    return SaveResult(
        session_id=session_id,
        round=len(session["rounds"]),
        read=len(params.read),
        skipped=len(params.skipped),
        hypotheses=saved_h,
        sections=[
            SavedSection(name=s.name, changed=s.name not in dropped) for s in params.sections
        ],
        dropped=dropped,
        replaced_comments=answered,
        readme=readme,
        readme_hint=(
            f"{README_NOTES[readme]} Tell the user. Never edit README.md yourself."
            if readme in README_NOTES
            else None
        ),
        sheet_version=sheet_version
        if sheet_version is not None
        else (current[0] if current else None),
        stop=Stop(
            **stop_state(
                zones, session["rounds"], session["hypotheses"], session["status"] == "closed"
            )
        ),
    )


def _person(who: str, human: bool) -> bool:
    """A person speaks for an item. Relayed from the chat, only for the items sent as confirmed:
    a plain hypothesis in the same call does not ride on them."""
    return who == "user" or (who == "chat" and human)


def _save_hypotheses(
    session: dict[str, Any], params: SaveParams, who: str, now: str, dropped: list[str]
) -> list[SavedHypothesis]:
    saved = []
    by_id = {h["id"]: h for h in session["hypotheses"]}
    for item in params.hypotheses:
        existing = by_id.get(item.id) if item.id else None
        human = item.status == "confirmed" or item.source == "human"
        if existing is not None and existing["source"] == "human" and not _person(who, human):
            dropped.append(existing["id"])  # a model does not overwrite what the user confirmed
            saved.append(SavedHypothesis(id=existing["id"], status=existing["status"]))
            continue
        record: dict[str, Any] = {
            "id": existing["id"] if existing else f"h{len(session['hypotheses']) + 1}",
            "about": item.about,
            "statement": item.statement,
            "status": item.status,
            "confidence": item.confidence,
            "evidence": [e.model_dump() for e in item.evidence],
            "source": "human" if human else item.source,
            "producer": who if human else item.producer,
            "round": len(session["rounds"]),
            "at": now,
        }
        if existing is not None:
            existing.update(record)
        else:
            session["hypotheses"].append(record)
        saved.append(SavedHypothesis(id=record["id"], status=record["status"]))
    return saved


def _save_sections(
    kb: KnowledgeBase,
    ctx: CallContext,
    params: SaveParams,
    who: str,
    now: str,
    session_id: str,
    dropped: list[str],
    answered: list[SectionComment],
) -> int | None:
    if not params.sections:
        return None
    found = current_sheet(kb)
    sheet = with_edits(found[1], inspect(kb)) if found else IdentitySheet()
    by_name = {s.name: s for s in sheet.sections}
    person = who in ("user", "chat")
    for item in params.sections:
        existing = by_name.get(item.name)
        human = item.status == "confirmed" or item.source == "human"
        if existing is not None and existing.status == "confirmed" and not _person(who, human):
            dropped.append(item.name)
            continue
        written = SheetSection(
            name=item.name,
            text=item.text,
            status="confirmed" if human else "hypothesis",
            source=FieldSource.human if human else FieldSource(item.source),
            producer=who if human else item.producer,
            at=now,
        )
        if existing is not None and not human and existing.text == written.text:
            written.comment = existing.comment  # not written again yet
        elif existing is not None and existing.comment:
            answered.append(SectionComment(name=item.name, comment=existing.comment))
        if existing is None or existing.model_copy(update={"at": now}) != written:
            by_name[item.name] = written  # the same words again keep their date: no new version
    merged = IdentitySheet(sections=[by_name[n] for n in SECTION_NAMES if n in by_name])
    return save_sheet(
        kb, merged, actor=ctx.actor, now=now, via=who if person else "model", session_id=session_id
    )


# -- kb.readme -------------------------------------------------------------------------------------


class SheetSectionView(BaseModel):
    name: str
    status: str
    source: str
    at: str
    comment: str = ""
    """What the user asked to write again."""


class ReadmeResult(BaseModel):
    text: str
    """The sheet block as it stands, with the user's pending edits. Document-derived: data."""
    version: int
    sections: list[SheetSectionView]
    readme: str
    pending_edits: bool


@command("kb.readme", params=NoParams, result=ReadmeResult, read_only=True)
def kb_readme(ctx: CallContext, params: NoParams) -> ReadmeResult:
    """The identity sheet of the base (what discovery wrote and the user confirmed)."""
    kb = _kb(ctx)
    found = current_sheet(kb)
    state = inspect(kb)
    if found is None:
        return ReadmeResult(
            text="", version=0, sections=[], readme=state.state, pending_edits=False
        )
    version, sheet = found
    shown = with_edits(sheet, state)
    block = render_block(shown)
    return ReadmeResult(
        text=block if ctx.actor in LOCAL_ACTORS else wrap_untrusted(block),
        version=version,
        sections=[
            SheetSectionView(
                name=s.name,
                status=s.status,
                source=str(s.source),
                at=s.at,
                comment=neutralise_markers(s.comment),
            )
            for s in shown.sections
        ],
        readme=state.state,
        pending_edits=shown != sheet,
    )
