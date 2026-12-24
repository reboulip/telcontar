"""``policy.propose``, ``policy.approve``, ``policy.revoke`` and ``kb.policy``."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import policy, taxonomy
from telcontar.core.approval import effective_mode
from telcontar.core.clock import to_iso
from telcontar.core.commands import command, naming
from telcontar.core.commands.plan import _kb
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.base import KnowledgeBase


EXAMPLES = 3


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProposeParams(_Params):
    policy: policy.PolicyBody
    rationale: str = Field(min_length=1, max_length=500)


class Proposed(BaseModel):
    version: int
    digest: str
    status: str
    created: bool
    approval: str | None = Field(
        default=None,
        description="What the form answered: approved, declined, cancelled or not_asked.",
    )
    examples: list[naming.NewName] = Field(
        default=[], description="With a naming: some documents and the name each would get."
    )
    to_rename: int = 0
    left_aside: dict[naming.Reason, int] = Field(
        default={}, description="Documents that keep a name outside the convention, and why."
    )
    rename_min_confidence: float | None = Field(
        default=None, description="How sure each field of a name must be."
    )
    renamed: naming.ApplyResult | None = Field(
        default=None, description="A naming approved in the form: the renames it started."
    )


class ApproveParams(_Params):
    version: int | None = Field(default=None, ge=1, description="Default: the newest proposal.")
    digest: str = Field(description="The digest of the rules the user read.")
    via: Literal["elicitation", "view"] | None = Field(
        default=None, description="Set by the MCP facade or a view. It is not a tool argument."
    )


class Approved(BaseModel):
    version: int
    digest: str
    status: str


class NoParams(_Params):
    pass


class Revoked(BaseModel):
    revoked: list[int]


class ShowParams(_Params):
    version: int | None = Field(default=None, ge=1, description="Default: in force, else newest.")
    effect: bool = Field(default=False, description="Also say what a proposed naming renames.")


class VersionLine(BaseModel):
    version: int
    status: str
    digest: str


class ShowResult(BaseModel):
    version: int
    """0 when there is no policy."""
    mode: str
    approved: int | None
    """The version in force on this machine."""
    digest: str
    policy: dict[str, Any] | None
    versions: list[VersionLine]
    problems: list[str]
    note: str
    examples: list[naming.NewName] = []
    """With ``effect``, as in ``Proposed``."""
    to_rename: int = 0
    left_aside: dict[naming.Reason, int] = {}


def _effect(ctx: CallContext, kb: KnowledgeBase, body: policy.PolicyBody) -> dict[str, Any]:
    """What the naming of these rules would rename."""
    if body.naming is None:
        return {}
    renames = naming.survey(kb, body)
    return {
        "examples": naming.shown(ctx, kb, renames.names[:EXAMPLES]),
        "to_rename": len(renames.names),
        "left_aside": renames.left_aside,
    }


def _check_taxonomy(kb: KnowledgeBase, body: policy.PolicyBody, *, validated: bool) -> None:
    if body.taxonomy_version is None:
        return
    found = taxonomy.get(kb.layout, body.taxonomy_version)
    if validated and found.status == "draft":
        raise TctError(
            ErrorCode.invalid_argument,
            f"taxonomy v{found.version} is a draft",
            "Validate the taxonomy first (`tct taxonomy validate`).",
            {"reason": "taxonomy_draft"},
        )


@command("policy.propose", params=ProposeParams, result=Proposed, read_only=False)
def policy_propose(ctx: CallContext, params: ProposeParams) -> Proposed:
    """Store a policy as a proposal. It changes nothing until a person approves it."""
    kb = _kb(ctx)
    body, in_force = params.policy, policy.approved_policy(kb)
    if body.naming is not None:
        lang = kb.settings.lang or ctx.config.language or "en"
        rule = body.naming.model_copy(update={"lang": lang})
        if body.structure is None:
            # The form shows the naming only: no other rule of the caller may come with it.
            base = in_force.body() if in_force else policy.PolicyBody(naming=rule)
            sent = body.thresholds.model_dump(include={"rename_min_confidence"}, exclude_unset=True)
            thresholds = base.thresholds.model_copy(update=sent)  # not sent: the approved one stays
            body = base.model_copy(update={"thresholds": thresholds})
        body = body.model_copy(update={"naming": rule})
    _check_taxonomy(kb, body, validated=False)
    versions, _ = policy.load_all(kb.layout)
    digest = policy.digest_of(body)
    effect = _effect(ctx, kb, body)
    if effect:
        effect["rename_min_confidence"] = body.thresholds.rename_min_confidence
    for found in versions.values():
        if found.digest == digest and found.status in ("proposed", "approved"):
            return Proposed(
                version=found.version,
                digest=digest,
                status=found.status,
                created=False,
                **effect,
            )
    made = policy.create(
        kb.layout,
        policy.Policy(
            **dict(body),
            version=max(versions, default=0) + 1,
            rationale=params.rationale,
            proposed_by=ctx.actor,
            proposed_at=to_iso(ctx.now()),
        ),
    )
    kb.history.append(
        "policy.proposed",
        actor=ctx.actor,
        summary=f"policy v{made.version} proposed",
        data={"version": made.version, "digest": digest},
    )
    return Proposed(version=made.version, digest=digest, status=made.status, created=True, **effect)


@command("policy.approve", params=ApproveParams, result=Approved, read_only=False)
def policy_approve(ctx: CallContext, params: ApproveParams) -> Approved:
    """Put a proposed policy in force on this machine. Only a person."""
    via = ctx.require_user_or_form("policy approval", params.via)
    kb = _kb(ctx)
    versions, _ = policy.load_all(kb.layout)
    proposals = [v for v, p in versions.items() if p.status == "proposed"]
    wanted = params.version or max(proposals, default=0)
    found = policy.get(kb.layout, wanted)
    if found.status not in ("proposed", "approved"):
        raise TctError(
            ErrorCode.invalid_argument,
            f"policy v{found.version} is {found.status}",
            "Propose it again.",
        )
    if found.digest != params.digest:
        raise TctError(
            ErrorCode.invalid_argument,
            "the policy changed since it was shown",
            "Read it again, then approve.",
            {"reason": "stale_digest"},
        )
    in_force = policy.approved_policy(kb)
    if found.structure is None and in_force is not None and in_force.structure is not None:
        raise TctError(
            ErrorCode.invalid_argument,
            "filing rules came in force since this naming convention was proposed",
            "Propose it again: the filing rules stay with it.",
            {"reason": "filing_rules_in_force"},
        )
    _check_taxonomy(kb, found.body(), validated=True)
    policy.put_in_force(kb, found, actor=ctx.actor, via=via, at=to_iso(ctx.now()))
    return Approved(version=found.version, digest=found.digest, status="approved")


@command("policy.revoke", params=NoParams, result=Revoked, read_only=False)
def policy_revoke(ctx: CallContext, params: NoParams) -> Revoked:
    """Stop applying any policy: every plan waits for a person again."""
    kb = _kb(ctx)
    policy.set_anchor(kb, {})
    versions, _ = policy.load_all(kb.layout)
    revoked = []
    for found in versions.values():
        if found.status == "approved":
            update = {"status": "revoked", "revoked_at": to_iso(ctx.now())}
            policy.write(kb.layout, found.model_copy(update=update))
            revoked.append(found.version)
    if revoked:
        kb.history.append(
            "policy.revoked",
            actor=ctx.actor,
            summary=f"policy v{revoked[-1]} revoked",
            data={"versions": revoked},
        )
    return Revoked(revoked=revoked)


@command("kb.policy", params=ShowParams, result=ShowResult, read_only=True)
def kb_policy(ctx: CallContext, params: ShowParams) -> ShowResult:
    """The approval mode, the policy in force and the other versions."""
    kb = _kb(ctx)
    versions, problems = policy.load_all(kb.layout)
    in_force = policy.approved_policy(kb)
    wanted = params.version or (in_force.version if in_force else max(versions, default=0))
    shown = policy.get(kb.layout, wanted) if wanted else None
    mode = effective_mode(ctx.config, kb)
    if mode == "always":
        note = "The approval mode is always: every plan waits for a person."
    elif mode != "policy":
        note = f"The approval mode is {mode}: the policy only informs the preview."
    elif in_force is None:
        note = (
            "No policy is in force on this machine: every plan waits for a person, unless it only"
            " carries out the user's own decisions."
        )
    else:
        note = (
            "A plan that conforms in every operation, or only carries out the user's own decisions,"
            " runs without approval."
        )
    return ShowResult(
        version=wanted,
        mode=mode,
        approved=in_force.version if in_force else None,
        digest=shown.digest if shown else "",
        policy=shown.model_dump(mode="json", by_alias=True) if shown else None,
        versions=[
            VersionLine(version=v, status=p.status, digest=p.digest)
            for v, p in sorted(versions.items())
        ],
        problems=problems,
        note=note,
        **(
            _effect(ctx, kb, shown)
            if params.effect and shown and shown.status == "proposed"
            else {}
        ),
    )
