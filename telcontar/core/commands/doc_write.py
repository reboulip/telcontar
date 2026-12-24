"""``doc.set_metadata`` and ``doc.set_state``: the writes a model may make on a document.

The trust rule: a model may **lower** trust, never **raise** it. Writing a field it read
(``excerpt``, ``fulltext``, ``local_*``) and setting the ``excluded`` or ``quarantined`` marker are
open to every actor. Writing a ``human`` value, validating a document, including it again or
releasing it from quarantine raise trust: a person does them, or the MCP facade after the user
answered a form (``via="elicitation"``; ``CallContext.require_user_or_form``). A ``human`` value
may also come from the chat: the model relays what the user just said, stored with producer
``chat`` (Gate G4, AL10; ``CallContext.person_or_chat``). The state transitions keep the form.

Provenance is kept: the basis (content id, field version) is computed here, a field outside the
profile or a document type it does not have is refused, and so is a value that needs evidence and
has none.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.doc import find_row
from telcontar.core.context import CallContext
from telcontar.core.documents import ContentRepository, DocumentRepository, merged_fields
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles import load_profile
from telcontar.core.provenance import Basis, Evidence, FieldSource, FieldValue
from telcontar.core.repository.base import KnowledgeBase

ReadSource = Literal["excerpt", "fulltext", "local_classifier", "local_llm", "human"]
Via = Literal["elicitation"]


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


def _live(kb: KnowledgeBase, ref: str) -> Any:
    row, _ = find_row(kb, ref)
    if row["missing_since"] is not None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"document {row['doc_id']} is missing from the folder",
            "Scan the base, or restore it from the trash.",
        )
    return row


class EvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fragment: str = Field(max_length=200, description="Where it is: `sha256:...#page=1`.")
    quote: str = Field(max_length=1000, description="The words that back the value.")


class FieldInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: JsonValue
    source: ReadSource = Field(description="How the value was read. `human` is for the user.")
    confidence: float | None = Field(default=None, ge=0, le=1, description="0 to 1.")
    evidence: list[EvidenceInput] = Field(default_factory=list, max_length=10)
    producer: str | None = Field(
        default=None, max_length=200, description="The model and skill that read it."
    )


class SetMetadataParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str
    fields: dict[str, FieldInput] = Field(min_length=1, max_length=50)
    reason: str = Field(default="", max_length=500, description="Why, kept in the history.")
    via: Via | None = Field(
        default=None, description="Set by the MCP facade, not by a tool caller."
    )


class FieldResult(BaseModel):
    field: str
    changed: bool


class SetMetadataResult(BaseModel):
    doc_id: str
    fields: list[FieldResult]


@command("doc.set_metadata", params=SetMetadataParams, result=SetMetadataResult, read_only=False)
def doc_set_metadata(ctx: CallContext, params: SetMetadataParams) -> SetMetadataResult:
    """Write fields of a document with their source, confidence and evidence."""
    kb = _kb(ctx)
    row = _live(kb, params.doc)
    profile = load_profile(kb.settings.profile, root=kb.root)
    errors: list[dict[str, str]] = []
    for name, field in params.fields.items():
        problem = _problem(profile, name, field)
        if problem:
            errors.append({"field": name, "message": problem})
    if errors:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{len(errors)} field(s) are not valid; none was written",
            "Fix the fields listed in data.errors and send them again.",
            {"errors": errors},
        )
    via = "user"
    if any(f.source == "human" for f in params.fields.values()):
        via = ctx.person_or_chat("writing a human value", params.via)
    now = to_iso(ctx.now())
    content_id = row["content_id"]
    contents = ContentRepository(kb.records, clock=ctx.engine.clock)
    results = []
    with ctx.write_lock():
        for name, field in params.fields.items():
            human = field.source == "human"
            value = FieldValue(
                value=field.value,
                source=FieldSource(field.source),
                confidence=1.0 if human else float(field.confidence or 0),
                evidence=[Evidence(fragment=e.fragment, quote=e.quote) for e in field.evidence],
                basis=Basis(content_id=content_id, profile_version=profile.field_version(name)),
                producer="chat" if human and via == "chat" else field.producer or ctx.actor,
                at=now,
            )
            results.append(
                FieldResult(field=name, changed=contents.set_field(content_id, name, value))
            )
        kb.records.flush()
        kb.state.catch_up()
        kb.history.append(
            "doc.metadata",
            actor=ctx.actor,
            summary=f"{len(results)} field(s) written on {row['doc_id']}",
            data={
                "doc_id": row["doc_id"],
                "fields": {n: params.fields[n].source for n in params.fields},
                "reason": params.reason,
                "via": via,
            },
        )
    return SetMetadataResult(doc_id=row["doc_id"], fields=results)


def _problem(profile: Any, name: str, field: FieldInput) -> str | None:
    definition = profile.doc.fields.get(name)
    if definition is None:
        return f"the profile has no field {name!r} (fields: {', '.join(profile.doc.fields)})"
    if name == "type" and field.value not in (valid := profile.document_type_ids()):
        return f"the profile has no document type {field.value!r} (types: {', '.join(valid)})"
    if field.source != "human":
        if field.confidence is None:
            return "confidence is required (0 to 1)"
        if not field.producer:
            return "producer is required: say which model and skill read the value"
    if (
        field.source in ("excerpt", "fulltext")
        and definition.evidence_required
        and not field.evidence
    ):
        return f"{name} needs evidence (a fragment and a quote) for a {field.source} value"
    return None


State = Literal["exclude", "include", "quarantine", "release", "validate"]
RAISING: frozenset[str] = frozenset({"include", "release", "validate"})


class SetStateParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str
    state: State = Field(
        description="exclude or quarantine lower trust. include, release and validate raise it."
    )
    reason: str = Field(default="", max_length=500)
    via: Via | None = Field(
        default=None, description="Set by the MCP facade, not by a tool caller."
    )


class SetStateResult(BaseModel):
    doc_id: str
    state: State
    changed: bool


@command("doc.set_state", params=SetStateParams, result=SetStateResult, read_only=False)
def doc_set_state(ctx: CallContext, params: SetStateParams) -> SetStateResult:
    """Exclude or quarantine a document (a model may), or include, release or validate it (the
    user, or the user's answer to a form)."""
    kb = _kb(ctx)
    row = _live(kb, params.doc)
    via = "user"
    if params.state in RAISING:
        via = ctx.require_user_or_form(f"{params.state} of a document", params.via)
    docs = DocumentRepository(kb.records, clock=ctx.engine.clock)
    doc_id = row["doc_id"]
    with ctx.write_lock():
        if params.state == "validate":
            changed = _validate(ctx, kb, docs, row)
        else:
            marker = "excluded" if params.state in ("exclude", "include") else "quarantined"
            changed = docs.set_marker(doc_id, marker, params.state in ("exclude", "quarantine"))
        kb.records.flush()
        kb.state.catch_up()
        kb.history.append(
            "doc.state",
            actor=ctx.actor,
            summary=f"{doc_id}: {params.state}" + (f" ({params.reason})" if params.reason else ""),
            data={"doc_id": doc_id, "state": params.state, "reason": params.reason, "via": via},
        )
    return SetStateResult(doc_id=doc_id, state=params.state, changed=changed)


def _validate(ctx: CallContext, kb: KnowledgeBase, docs: DocumentRepository, row: Any) -> bool:
    """The user vouches for the values a reader sees now: each becomes a ``human`` value."""
    contents = ContentRepository(kb.records, clock=ctx.engine.clock)
    doc, content = docs.get(row["doc_id"]), contents.get(row["content_id"])
    if doc is None:
        raise TctError(ErrorCode.kb_invalid, f"the record of {row['doc_id']} is missing")
    profile = load_profile(kb.settings.profile, root=kb.root)
    now, changed = to_iso(ctx.now()), False
    for name, current in merged_fields(doc, content).items():
        if current.source is FieldSource.human:
            continue
        human = FieldValue(
            value=current.value,
            source=FieldSource.human,
            confidence=1.0,
            basis=Basis(content_id=row["content_id"], profile_version=profile.field_version(name)),
            producer=ctx.actor,
            at=now,
        )
        changed |= contents.set_field(row["content_id"], name, human)
    return changed
