"""``kb.profile``: the profile of the base as a runtime needs it to produce fields (the schema).

Served as the resource ``tct://kb/profile`` (the ``schema_ref`` of a worklist). It holds the
document types, the fields to produce with their rules, and the profile's own guidance text. All of
it is the user's profile, not document content: no untrusted-content delimiter applies.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.ku import ku_types
from telcontar.core.profiles import load_profile
from telcontar.core.profiles.model import label_text
from telcontar.core.repository.base import KnowledgeBase


class ProfileParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileField(BaseModel):
    name: str
    required: bool
    importance: int
    evidence_required: bool
    """True: a value from an excerpt or the full text needs evidence (a fragment and a quote)."""
    version: int
    label: str
    description: str | None


class ProfileType(BaseModel):
    id: str
    label: str


class ProfileView(BaseModel):
    id: str
    version: int
    label: str
    document_types: list[ProfileType]
    fields: list[ProfileField]
    concept_types: list[str]
    """The concept types a concept may carry (`concept_type`); none under a profile without any."""
    roles: list[str]
    ku_types: list[str]
    """The knowledge unit types: the common ones, then those the profile adds."""
    body: str
    """The guidance text of the profile (Markdown), written by the user."""


@command("kb.profile", params=ProfileParams, result=ProfileView, read_only=True)
def kb_profile(ctx: CallContext, params: ProfileParams) -> ProfileView:
    """The profile of the base: document types and the fields to produce."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    profile = load_profile(kb.settings.profile, root=kb.root)
    fields = []
    for name, definition in profile.doc.fields.items():
        fields.append(
            ProfileField(
                name=name,
                required=definition.required,
                importance=definition.importance,
                evidence_required=definition.evidence_required,
                version=definition.version,
                label=label_text(definition.label, None, name),
                description=label_text(definition.description, None, "") or None,
            )
        )
    return ProfileView(
        id=profile.id,
        version=profile.version,
        label=profile.label(),
        document_types=[
            ProfileType(id=item.id, label=label_text(item.label, None, item.id))
            for item in profile.doc.document_types
        ],
        fields=fields,
        concept_types=list(profile.doc.domain_concept_types),
        roles=list(profile.doc.roles),
        ku_types=ku_types(profile.doc.ku_types),
        body=profile.body,
    )
