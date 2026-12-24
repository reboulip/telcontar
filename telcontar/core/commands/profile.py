"""``kb.profile``: the profile of the base as a runtime needs it to produce fields (the schema).

Served as the resource ``tct://kb/profile`` (the ``schema_ref`` of a worklist). It holds the
document types, the fields to produce with their rules, and the profile's own guidance text. All of
it is the user's profile, not document content: no untrusted-content delimiter applies.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import machinepolicy, yamlfile
from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.ku import ku_types
from telcontar.core.profiles import (
    Profile,
    LOCAL,
    builtin_ids,
    load_profile,
    local_profile,
    schema_text,
    split_front_matter,
)
from telcontar.core.profiles.model import label_text
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.kbtoml import read_kb_toml, update_kb_toml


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


# -- the profile editor (AL2b): the base's own file, never the merged profile ---------------------


class ProfileFile(BaseModel):
    profile: str
    """The ``profile`` of ``kb.toml``: a built-in id, or ``local``."""
    header: dict[str, Any]
    """The header of ``.tct/profile.md``, as written; with no file, a new one that extends the
    base's built-in profile (saving it creates the file and switches the base to it)."""
    body: str
    digest: str | None
    """The SHA-256 of ``.tct/profile.md``; ``None`` when there is none. ``profile.save`` needs it."""
    builtins: list[str]
    json_schema: dict[str, Any]
    """The schema of a header (``schema-v1.json``): the editor's form follows it."""


class ProfileSaveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    header: dict[str, Any]
    body: str = Field(default="", max_length=500_000)
    digest: str | None
    """The ``digest`` ``profile.get`` gave: a file changed since then is not overwritten."""


def _kb(ctx: CallContext) -> KnowledgeBase:
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return kb


def _digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


@command("profile.get", params=ProfileParams, result=ProfileFile, read_only=True)
def profile_get(ctx: CallContext, params: ProfileParams) -> ProfileFile:
    """The base's own profile file, to edit: its header, its Markdown body and its digest."""
    kb = _kb(ctx)
    path = kb.layout.profile_md
    digest = _digest(path)
    if digest is not None:
        head, body = split_front_matter(path.read_text(encoding="utf-8-sig"), str(path))
        header = yamlfile.load(head)
        if not isinstance(header, dict):
            header = {}
    else:
        parent = kb.settings.profile if kb.settings.profile != LOCAL else "generic"
        header = {"schema": 1, "id": f"{parent}_local", "version": 1, "extends": parent}
        body = ""
    return ProfileFile(
        profile=kb.settings.profile,
        header=header,
        body=body,
        digest=digest,
        builtins=list(builtin_ids()),
        json_schema=json.loads(schema_text()),
    )


def _checked(header: dict[str, Any], body: str, path: Path) -> tuple[str, Profile]:
    """The text of the profile file and the profile it makes. Every check of a save is here; one that
    fails raises, and nothing was written."""
    # a local profile counts as the built-in one it extends; one that extends none is refused
    machinepolicy.check_profile(header.get("extends"))
    body = body.strip("\n")
    text = f"---\n{yamlfile.dump(header)}---\n" + (f"\n{body}\n" if body else "")
    return text, local_profile(text, str(path))


class ProfileCheckParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    header: dict[str, Any]
    body: str = Field(default="", max_length=500_000)


class ProfileProblem(BaseModel):
    model_config = ConfigDict(extra="allow")

    pointer: str
    """Where in the header, as a JSON pointer (`/document_types/0/id`); empty for the whole file."""
    message: str


class ProfileCheck(BaseModel):
    valid: bool
    errors: list[ProfileProblem] = Field(default_factory=list)
    document_types: list[str] = Field(default_factory=list)
    """The types a document may have with this profile, the inherited ones included."""


class ProfileDraft(BaseModel):
    """What the MCP tool ``profile_draft`` answers: one part or the other."""

    file: ProfileFile | None = None
    check: ProfileCheck | None = None


@command("profile.check", params=ProfileCheckParams, result=ProfileCheck, read_only=True)
def profile_check(ctx: CallContext, params: ProfileCheckParams) -> ProfileCheck:
    """Check a draft of the base's profile as ``profile.save`` would, and write nothing."""
    try:
        _, profile = _checked(params.header, params.body, _kb(ctx).layout.profile_md)
    except TctError as exc:
        if exc.code != ErrorCode.profile_validation:
            raise
        return ProfileCheck.model_validate({"valid": False, "errors": (exc.data or {})["errors"]})
    return ProfileCheck(valid=True, document_types=list(profile.document_type_ids()))


@command("profile.save", params=ProfileSaveParams, result=ProfileFile, read_only=False)
def profile_save(ctx: CallContext, params: ProfileSaveParams) -> ProfileFile:
    """Write ``.tct/profile.md`` after the same checks as loading it (``profile_validation``), and
    make it the base's profile. For the user only."""
    ctx.require_user("editing the profile")
    kb = _kb(ctx)
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    path = kb.layout.profile_md
    text, checked = _checked(params.header, params.body, path)
    with ctx.write_lock():
        if _digest(path) != params.digest:
            raise TctError(
                ErrorCode.invalid_argument,
                "the profile file changed since it was shown",
                "Open it again, then save.",
                {"reason": "stale_digest"},
            )
        write_atomic(path, text.encode("utf-8"))  # the file first: `local` must find it
        if kb.settings.profile != LOCAL:
            update_kb_toml(kb.layout.kb_toml, {"profile": LOCAL})
            kb.settings = read_kb_toml(kb.layout.kb_toml)
        kb.history.append(
            "profile.saved",
            actor=ctx.actor,
            summary=f"profile {checked.id} v{checked.version} saved",
            data={
                "id": checked.id,
                "version": checked.version,
                "extends": params.header.get("extends"),
            },
        )
    return profile_get(ctx, ProfileParams())
