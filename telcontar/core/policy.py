"""The approval policy of a base: versioned YAML files ``.tct/policy/policy-v<N>.yaml``.

A policy says which operations of a plan need no one to look at them in the ``policy`` approval
mode. Anyone may propose; only a person approves. The approval is per machine: an anchor in the
local state holds the version and the digest of the rules, so a file edited or synced in from
elsewhere approves nothing.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_serializer,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from telcontar.core import taxonomy, yamlfile
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.naming import placeholders
from telcontar.core.plans.fsops import move_no_clobber
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.layout import TCT_DIR, Layout

PolicyStatus = Literal["proposed", "approved", "superseded", "revoked"]
TrashCriterion = Literal[
    "exact_duplicate_non_canonical", "empty_file", "temp_office_file", "system_file"
]
QuarantineCriterion = Literal["failed_extraction", "conflicting_type"]
ArchiveCriterion = Literal["superseded_after_capitalisation"]
_FILE = re.compile(r"policy-v([1-9]\d*)\.yaml")
ANCHOR = "policy.json"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Structure(_Strict):
    taxonomy_version: int = Field(ge=1, description="The folder plan the moves must follow.")


class Naming(_Strict):
    pattern: str = Field(max_length=300, description="e.g. {date:%Y-%m-%d} {type} - {title}")
    max_length: int | None = Field(default=None, ge=20, le=255)
    lang: SkipJsonSchema[str | None] = None
    """The language of the labels ``{type}`` gives. ``policy.propose`` sets it, never the caller.
    ``None``: a convention approved before ADR-44, which keeps its narrower meaning (``{type}`` is
    the id, a field a model filled never counts)."""

    @model_serializer(mode="wrap")
    def _as_before(self, handler: Any) -> Any:
        """Without ``lang``, the same bytes as before ADR-44: the approved digests stay valid."""
        data = handler(self)
        if data.get("lang") is None:
            data.pop("lang", None)
        return data

    @model_validator(mode="after")
    def _renders(self) -> Naming:
        placeholders(self.pattern)
        return self


class Thresholds(_Strict):
    placement_min_confidence: float = Field(default=0.9, ge=0.5, le=1)
    rename_min_confidence: float = Field(default=0.8, ge=0.5, le=1)


class PolicyBody(_Strict):
    """The rules. Without a criterion, no operation of that kind is automatic."""

    structure: Structure | None = Field(
        default=None,
        description="Left out: only the naming changes, the other rules in force stay.",
    )
    naming: Naming | None = None
    trash_criteria: list[TrashCriterion] = Field(default_factory=list)
    quarantine_criteria: list[QuarantineCriterion] = Field(default_factory=list)
    archive_criteria: list[ArchiveCriterion] = Field(default_factory=list)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    control_sample: float = Field(
        default=0.05, ge=0, le=1, description="Share of automatic operations to check by hand."
    )

    @model_validator(mode="after")
    def _says_something(self) -> PolicyBody:
        if self.structure is None and self.naming is None:
            raise ValueError("a policy needs a structure, a naming, or both")
        return self

    @property
    def taxonomy_version(self) -> int | None:
        """The folder plan the policy covers; ``None`` for a naming convention approved alone."""
        return self.structure.taxonomy_version if self.structure else None


class Policy(PolicyBody):
    """One stored version: the rules and their history."""

    schema_: int = Field(default=1, alias="schema")
    version: int = Field(ge=1)
    status: PolicyStatus = "proposed"
    rationale: str = Field(default="", max_length=500)
    proposed_by: str = ""
    proposed_at: str = ""
    approved_by: str | None = None
    approved_at: str | None = None
    revoked_at: str | None = None

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def body(self) -> PolicyBody:
        return PolicyBody.model_validate(
            {name: getattr(self, name) for name in PolicyBody.model_fields}
        )

    @property
    def digest(self) -> str:
        return digest_of(self.body())


def digest_of(body: PolicyBody) -> str:
    rules = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(rules.encode()).hexdigest()


def load_all(layout: Layout) -> tuple[dict[int, Policy], list[str]]:
    """Every readable version, and one line per file that is not."""
    found: dict[int, Policy] = {}
    problems: list[str] = []
    files = sorted(layout.policy.glob("*.yaml")) if layout.policy.is_dir() else []
    for path in files:
        match = _FILE.fullmatch(path.name)  # a sync conflict copy does not match
        if match is None:
            continue
        try:
            if path.stat().st_size > yamlfile.MAX_BYTES:
                raise ValueError("larger than 1 MiB")
            policy = Policy.model_validate(yamlfile.load(path.read_text(encoding="utf-8-sig")))
            if policy.version != int(match.group(1)):
                raise ValueError("the version does not match the file name")
        except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
            problems.append(f"{path.name}: {str(exc).splitlines()[0]}")
            continue
        found[policy.version] = policy
    return found, problems


def get(layout: Layout, version: int) -> Policy:
    versions, problems = load_all(layout)
    if version not in versions:
        raise TctError(
            ErrorCode.invalid_argument,
            f"there is no readable policy version {version}",
            "kb_read with the view policy (`tct policy show`) gives the versions.",
            {"reason": "unknown_version", "problems": problems},
        )
    return versions[version]


def _path(layout: Layout, version: int) -> Any:
    return layout.policy / f"policy-v{version}.yaml"


def _text(policy: Policy) -> bytes:
    data = policy.model_dump(mode="json", by_alias=True, exclude_none=True)
    return yamlfile.dump(data).encode("utf-8")


def write(layout: Layout, policy: Policy) -> None:
    write_atomic(_path(layout, policy.version), _text(policy))


def create(layout: Layout, policy: Policy) -> Policy:
    """Write a new version file, never over another one."""
    layout.policy.mkdir(parents=True, exist_ok=True)
    staging = layout.tct / "tmp"
    staging.mkdir(parents=True, exist_ok=True)
    while True:
        staged = staging / f"policy-v{policy.version}-{policy.digest[:12]}.tmp"
        write_atomic(staged, _text(policy))
        try:
            move_no_clobber(staged, _path(layout, policy.version))
            return policy
        except FileExistsError:
            policy = policy.model_copy(update={"version": policy.version + 1})


def taxonomy_digest(layout: Layout, version: int | None) -> str:
    """What a taxonomy version says about where documents go: its categories and their rules."""
    found = taxonomy.load_all(layout)[0].get(version) if version is not None else None
    if found is None:
        return ""
    data = found.model_dump(mode="json", include={"physical", "root", "categories"})
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def anchor(kb: KnowledgeBase) -> dict[str, Any]:
    """What a person approved on this machine: ``{version, digest, taxonomy, approved_at, by}``, or
    ``{}``."""
    try:
        data = json.loads((kb.local_dir / ANCHOR).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def set_anchor(kb: KnowledgeBase, data: dict[str, Any]) -> None:
    kb.local_dir.mkdir(parents=True, exist_ok=True)
    write_atomic(kb.local_dir / ANCHOR, json.dumps(data).encode("utf-8"))


def approved_policy(kb: KnowledgeBase) -> Policy | None:
    """The policy in force: approved on this machine, its file and its taxonomy unchanged since,
    and still approved. Anything else means no policy, so every plan waits for a person."""
    held = anchor(kb)
    if not held:
        return None
    versions, _ = load_all(kb.layout)
    policy = versions.get(held.get("version", 0))
    if policy is None or policy.status != "approved" or policy.digest != held.get("digest"):
        return None
    if taxonomy_digest(kb.layout, policy.taxonomy_version) != held.get("taxonomy"):
        return None
    return policy


DEFAULT_CONTROL_SAMPLE = 0.10


def default_body(taxonomy_version: int) -> PolicyBody:
    """The policy a taxonomy validation puts in force when none is (ADR-40): nothing goes to the
    trash, failed extractions are only marked, a placement runs from the field threshold (0.9), and
    one automatic operation in ten is listed to check by hand."""
    return PolicyBody(
        structure=Structure(taxonomy_version=taxonomy_version),
        quarantine_criteria=["failed_extraction"],
        control_sample=DEFAULT_CONTROL_SAMPLE,  # explicit: the field default stays 0.05
    )


def put_in_force(kb: KnowledgeBase, found: Policy, *, actor: str, via: str, at: str) -> Policy:
    """Approve ``found`` on this machine: any other approved version is superseded and the anchor
    holds its digest and its taxonomy's."""
    versions, _ = load_all(kb.layout)
    for other in versions.values():
        if other.version != found.version and other.status == "approved":
            write(kb.layout, other.model_copy(update={"status": "superseded"}))
    approved = found.model_copy(
        update={"status": "approved", "approved_by": actor, "approved_at": at}
    )
    write(kb.layout, approved)
    held = {
        "version": found.version,
        "digest": found.digest,
        "taxonomy": taxonomy_digest(kb.layout, found.taxonomy_version),
        "approved_at": at,
        "by": actor,
    }
    set_anchor(kb, held)
    kb.history.append(
        "policy.approved",
        actor=actor,
        summary=f"policy v{found.version} approved via {via}",
        data={"version": found.version, "digest": found.digest, "via": via},
    )
    return approved


def follow_taxonomy(
    kb: KnowledgeBase, version: int, *, actor: str, via: str, at: str
) -> Policy | None:
    """The person who validates taxonomy ``version`` also puts a policy in force for it, in the
    same gesture (ADR-40): the policy in force carried over to the new version, else the default
    one. ``None`` when the newest policy was revoked: an explicit revocation wins."""
    versions, _ = load_all(kb.layout)
    if versions and versions[max(versions)].status == "revoked":
        return None
    current = approved_policy(kb)
    if current is not None and current.taxonomy_version == version:
        return current
    if current is not None and current.structure is None:  # a naming convention approved alone
        kept = {"naming": current.naming, "thresholds": current.thresholds}
        body = default_body(version).model_copy(update=kept)
        why = f"The default policy and the naming of v{current.version}, for taxonomy v{version}."
    elif current is not None:
        body = current.body().model_copy(update={"structure": Structure(taxonomy_version=version)})
        why = f"Carried over from policy v{current.version} when taxonomy v{version} was validated."
    else:
        body = default_body(version)
        why = f"The default policy, put in force when taxonomy v{version} was validated."
    digest = digest_of(body)
    same = [p for p in versions.values() if p.digest == digest and p.status == "proposed"]
    found = (
        same[0]
        if same
        else create(
            kb.layout,
            Policy(
                **dict(body),
                version=max(versions, default=0) + 1,
                rationale=why,
                proposed_by=actor,
                proposed_at=at,
            ),
        )
    )
    return put_in_force(kb, found, actor=actor, via=via, at=at)


__all__ = ["TCT_DIR", "Policy", "PolicyBody", "approved_policy", "digest_of"]
