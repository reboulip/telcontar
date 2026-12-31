"""``taxonomy.save`` and ``kb.taxonomy``: write a version of the taxonomy, read it and its gaps."""

from __future__ import annotations

from importlib import resources
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from telcontar.core import placements, policy, taxonomy, yamlfile
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles import load_profile
from telcontar.core.profiles.model import Translations, label_text
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.taxonomy import Taxonomy, TaxonomyBody

Via = Literal["elicitation", "view"]


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


class TaxonomySaveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int | None = Field(
        default=None, ge=1, description="The latest version you read: refused if it changed."
    )
    updated_at: str | None = Field(
        default=None,
        description="The updated_at you read: refused if the taxonomy was written since.",
    )
    taxonomy: TaxonomyBody | None = Field(default=None, description="The whole taxonomy.")
    template: str | None = Field(default=None, description="Start from a template of the profile.")
    status: Literal["draft", "validated"] = "draft"
    reason: str = Field(default="", max_length=500, description="Why, for the user.")
    via: Via | None = Field(default=None, description="Set by the MCP facade, not by a caller.")


class TaxonomySaved(BaseModel):
    version: int
    status: str
    created: bool
    changed: bool
    file: str
    summary: placements.Summary
    warnings: list[str]
    policy: int | None = Field(
        default=None,
        description="The policy version this validation put in force: sure filings run at once.",
    )


def templates_of(kb: KnowledgeBase) -> list[str]:
    return list(load_profile(kb.settings.profile, root=kb.root).doc.taxonomy_templates)


def from_template(kb: KnowledgeBase, template: str, lang: str) -> TaxonomyBody:
    """A template of the active profile, its names in the language of the base."""
    if template not in templates_of(kb):
        raise TctError(
            ErrorCode.invalid_argument,
            f"the profile has no taxonomy template {template!r}",
            "kb_read with the view taxonomy (`tct taxonomy show`) gives the templates.",
            {"reason": "unknown_template"},
        )
    source = resources.files("telcontar").joinpath("profiles", "templates", f"{template}.yaml")
    raw = yamlfile.load(source.read_text(encoding="utf-8"))
    for category in raw["categories"]:
        label = Translations.model_validate(category["name"])
        category["name"] = label_text(label, lang, category["id"])
    return TaxonomyBody.model_validate(raw)


def _unknown_examples(kb: KnowledgeBase, body: TaxonomyBody) -> list[str]:
    live = placements.live_paths(kb)
    return [
        f"{c.id}: no document {doc!r}"
        for c in body.categories
        for doc in c.examples
        if doc.upper() not in live
    ]


@command("taxonomy.save", params=TaxonomySaveParams, result=TaxonomySaved, read_only=False)
def taxonomy_save(ctx: CallContext, params: TaxonomySaveParams) -> TaxonomySaved:
    """Write the taxonomy: a draft is rewritten, a validated version gets a successor."""
    kb = _kb(ctx)
    if params.taxonomy is not None and params.template is not None:
        raise TctError(ErrorCode.invalid_argument, "give `taxonomy` or `template`, not both")
    if params.template is not None and params.status == "validated" and not ctx.human:
        # The user must see the categories they vouch for: the draft comes first.
        raise TctError(
            ErrorCode.invalid_argument, "save the template as a draft, then validate that draft"
        )
    versions, _ = taxonomy.load_all(kb.layout)
    latest = versions[max(versions)] if versions else None
    if params.version is not None and (latest is None or params.version != latest.version):
        raise TctError(
            ErrorCode.invalid_argument,
            f"version {params.version} is not the latest one",
            "Read it again: kb_read with the view taxonomy, or `tct taxonomy show`.",
            {"reason": "stale", "latest": latest.version if latest else 0},
        )
    if params.updated_at is not None and (latest is None or params.updated_at != latest.updated_at):
        raise TctError(
            ErrorCode.invalid_argument,
            "the taxonomy was written since you read it",
            "Read it again.",
            {"reason": "stale"},
        )
    lang = kb.settings.lang or ctx.config.language or "en"
    if params.taxonomy is not None:
        body = params.taxonomy
    elif params.template is not None:
        body = from_template(kb, params.template, lang)
    elif latest is not None and params.status == "validated":
        body = latest.body()
    else:
        raise TctError(ErrorCode.invalid_argument, "give `taxonomy`, `template` or a validation")

    before = {c.id: c for c in latest.categories} if latest else {}
    newly = [c for c in body.categories if c.status == "validated" and before.get(c.id) != c]
    # A frozen version saved again unchanged is already validated: nothing to do.
    validating = params.status == "validated" and (
        latest is None or latest.status == "draft" or body != latest.body()
    )
    who = None
    if validating or newly:
        who = ctx.require_user_or_form("validating a taxonomy", params.via)
    if params.status == "validated":
        body = body.model_copy(
            update={
                "categories": [
                    c.model_copy(update={"status": "validated"}) for c in body.categories
                ]
            }
        )

    now = to_iso(ctx.now())
    warnings = _unknown_examples(kb, body)
    validated = {"status": "validated", "validated_at": now, "validated_by": who}
    same = latest is not None and body == latest.body()
    created = changed = False
    in_force = None
    if latest is not None and same and not validating:
        saved = latest
    else:
        header: dict[str, Any] = {
            "profile": kb.settings.profile,
            "updated_at": now,
            "updated_by": ctx.actor,
            "status": "draft",
        }
        if params.template is not None:
            header["template"] = params.template
        if validating:
            header |= validated
        fields = {name: getattr(body, name) for name in TaxonomyBody.model_fields}
        changed = True
        if latest is not None and latest.status == "draft":
            saved = latest.model_copy(update={**fields, **header})
            taxonomy.write(kb.layout, saved)
        else:
            created = True
            try:
                saved = Taxonomy.model_validate(
                    {
                        **fields,
                        **header,
                        "version": latest.version + 1 if latest else 1,
                        "based_on": latest.version if latest else None,
                        "created_at": now,
                        "created_by": ctx.actor,
                    }
                )
            except ValidationError as exc:  # pragma: no cover - the body was validated above
                raise TctError(
                    ErrorCode.internal, f"the saved taxonomy has {exc.error_count()} problem(s)"
                ) from exc
            saved = taxonomy.create(kb.layout, saved)
        kb.history.append(
            "taxonomy.validated" if validating else "taxonomy.saved",
            actor=ctx.actor,
            summary=f"taxonomy v{saved.version} {saved.status}",
            data={
                "version": saved.version,
                "status": saved.status,
                "categories": len(saved.categories),
                "reason": params.reason,
                "via": who,
            },
        )
        if validating:  # one gesture: the person vouches for the categories and their policy
            in_force = policy.follow_taxonomy(
                kb, saved.version, actor=ctx.actor, via=str(who), at=now
            )
    return TaxonomySaved(
        version=saved.version,
        status=saved.status,
        created=created,
        changed=changed,
        file=f".tct/taxonomy/taxonomy-v{saved.version}.yaml",
        summary=placements.summary(kb, saved),
        warnings=warnings,
        policy=in_force.version if in_force else None,
    )


class TaxonomyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int | None = Field(default=None, ge=1, description="Default: the latest version.")
    limit: int = Field(default=200, ge=1, le=5000, description="The most gaps to list.")


class VersionInfo(BaseModel):
    version: int
    status: str
    updated_at: str


class TaxonomyView(BaseModel):
    version: int
    """0: this base has no taxonomy yet."""
    status: str
    taxonomy: dict[str, Any] | None
    versions: list[VersionInfo]
    target_version: int | None
    """The version the tree is meant to follow: the highest validated or applied."""
    templates: list[str]
    summary: placements.Summary | None
    gaps: list[placements.Gap]
    truncated: bool
    problems: list[str]


@command("kb.taxonomy", params=TaxonomyParams, result=TaxonomyView, read_only=True)
def kb_taxonomy(ctx: CallContext, params: TaxonomyParams) -> TaxonomyView:
    """The taxonomy, how documents spread over it and where the disk differs from it."""
    kb = _kb(ctx)
    versions, problems = taxonomy.load_all(kb.layout)
    if params.version is not None:
        shown: Taxonomy | None = taxonomy.get(kb.layout, params.version)
    else:
        shown = versions[max(versions)] if versions else None
    target = taxonomy.target(kb.layout)
    found, truncated = placements.gaps(kb, shown, params.limit) if shown else ([], False)
    return TaxonomyView(
        version=shown.version if shown else 0,
        status=shown.status if shown else "",
        taxonomy=shown.model_dump(mode="json", by_alias=True) if shown else None,
        versions=[
            VersionInfo(version=v, status=t.status, updated_at=t.updated_at)
            for v, t in sorted(versions.items())
        ],
        target_version=target.version if target else None,
        templates=templates_of(kb),
        summary=placements.summary(kb, shown) if shown else None,
        gaps=found,
        truncated=truncated,
        problems=problems,
    )
