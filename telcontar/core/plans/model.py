"""The plan model: typed operations, the lifecycle and the file a plan lives in.

A plan is the only way a file changes (invariant 3). A model builds it with ``plan.create`` and
``plan.add_ops``, previews it with ``plan.preview`` and a person approves it; ``plan.apply``
(AG2) then runs it. One plan is one file, ``.tct/plans/<plan_id>.json``, written atomically.

Lifecycle: ``draft -> previewed -> approved -> applying -> applied | partially_applied | failed``,
then ``applied | partially_applied -> undone``. ``abandoned`` is in the model but no command
reaches it yet. ``add_ops`` bumps ``revision``, drops the preview and the approval and goes back
to ``draft``: what a person approved is always the exact revision they saw.

``confirm_token`` proves which preview a caller saw. It never approves a plan (D-03): only
``Plan.approve`` moves ``previewed`` to ``approved``.

Operations that name a document by ``doc`` follow the document; a ``path`` names the tree as the
earlier operations of the plan leave it.
"""

from __future__ import annotations

import json
import secrets
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.layout import Layout

PLAN_VERSION = 1
MAX_OPS_PER_CALL = 1_000
MAX_OPS_PER_PLAN = 10_000
ARCHIVE_DIR = "_archive"
"""Where archived documents go, under the folder they came from. Placement leaves it alone."""
MAX_FILE_BYTES = 1024 * 1024
NOTES_PREFIX = ".tct/notes/"

Collision = Literal["suffix", "skip", "fail"]


class PlanState(StrEnum):
    draft = "draft"
    previewed = "previewed"
    approved = "approved"
    applying = "applying"
    applied = "applied"
    partially_applied = "partially_applied"
    failed = "failed"
    undone = "undone"
    abandoned = "abandoned"


EDITABLE = frozenset({PlanState.draft, PlanState.previewed, PlanState.approved})


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Ref(_Op):
    """An operation on a document (``doc``: an id) or on a file or folder (``path``)."""

    doc: str | None = Field(default=None, max_length=64, description="A document id.")
    path: str | None = Field(
        default=None, max_length=1024, description="A base-relative path, / separated."
    )

    @model_validator(mode="after")
    def _one_reference(self) -> _Ref:
        if (self.doc is None) == (self.path is None):
            raise ValueError("give exactly one of `doc` and `path`")
        return self


class Move(_Ref):
    op: Literal["move"] = "move"
    dest_dir: str = Field(max_length=1024, description="The folder to move into.")
    on_collision: Collision = "suffix"


class Rename(_Ref):
    op: Literal["rename"] = "rename"
    new_name: str = Field(max_length=255, description="A bare file or folder name.")
    on_collision: Collision = "suffix"


class Mkdir(_Op):
    op: Literal["mkdir"] = "mkdir"
    path: str = Field(max_length=1024)


class Trash(_Ref):
    op: Literal["trash"] = "trash"
    reason: str = Field(default="", max_length=500)


class Quarantine(_Op):
    op: Literal["quarantine"] = "quarantine"
    doc: str = Field(max_length=64)
    reason: str = Field(max_length=500)


class Archive(_Ref):
    op: Literal["archive"] = "archive"
    dest: str = Field(max_length=1024, description="The archive folder to move into.")
    on_collision: Collision = "suffix"


class WriteFile(_Op):
    op: Literal["write_file"] = "write_file"
    path: str = Field(max_length=1024)
    content: str
    mode: Literal["create_only"] = "create_only"

    @field_validator("content")
    @classmethod
    def _small(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValueError("content is larger than 1 MiB")
        return value


class SetCategory(_Op):
    op: Literal["set_category"] = "set_category"
    doc: str = Field(max_length=64)
    category: str = Field(min_length=1, max_length=200)


Op = Annotated[
    Move | Rename | Mkdir | Trash | Quarantine | Archive | WriteFile | SetCategory,
    Field(discriminator="op"),
]
OPS = TypeAdapter(list[Op])


class Plan(BaseModel):
    """One plan, as stored."""

    model_config = ConfigDict(extra="forbid")

    v: int = PLAN_VERSION
    plan_id: str
    title: str
    state: PlanState = PlanState.draft
    revision: int = 1
    created_at: str
    created_by: str
    updated_at: str
    rationale: str = ""
    """What the plan does and why, in the words of its author; shown to the user in the approval form."""
    ops: list[Op] = Field(default_factory=list)
    confirm_token: str | None = None
    approval: dict[str, Any] | None = None
    apply: dict[str, Any] | None = None
    batch: str | None = None
    """Core only (never set through the tools): the trash batch folder, instead of the plan id.
    The 1.x ``_quarantine/`` migration plan uses the fixed batch ``migrated-1x``."""
    taxonomy_version: int | None = None
    """The taxonomy this plan files documents under; a full apply marks it ``applied``."""
    placement_run: str | None = None
    """The placement run this plan was built from: its confidences back the automatic approval."""
    rejection: dict[str, Any] | None = None
    """``{by, via, at, revision, note}``: the user said no to this revision. It stays pending."""

    @property
    def batch_name(self) -> str:
        return self.batch or self.plan_id

    def edit(self, ops: list[Any], *, at: str) -> None:
        """Add operations. The plan goes back to ``draft`` with a new revision."""
        if self.state not in EDITABLE:
            raise TctError(
                ErrorCode.plan_already_applied,
                f"plan {self.plan_id} is {self.state} and cannot change",
                "Create a new plan.",
                {"plan_id": self.plan_id, "state": self.state.value},
            )
        if len(self.ops) + len(ops) > MAX_OPS_PER_PLAN:
            raise TctError(
                ErrorCode.invalid_argument,
                f"a plan holds at most {MAX_OPS_PER_PLAN} operations",
                "Split the work into several plans.",
            )
        self.ops.extend(ops)
        self.revision += 1
        self.state = PlanState.draft
        self.confirm_token = None
        self.approval = None
        self.updated_at = at  # a rejection stays: only the user lifts it

    def amend(self, *, revision: int, remove: set[int], retarget: dict[int, str], at: str) -> None:
        """Drop operations and change where moves go, as the user asked in a view."""
        self._reviewing(revision)
        unknown = (remove | retarget.keys()) - set(range(len(self.ops)))
        if unknown:
            raise TctError(ErrorCode.invalid_argument, f"there is no operation {sorted(unknown)}")
        for seq, dest_dir in retarget.items():
            op = self.ops[seq]
            if not isinstance(op, Move):
                raise TctError(
                    ErrorCode.invalid_argument, f"operation {seq + 1} is not a move: remove it"
                )
            self.ops[seq] = op.model_copy(update={"dest_dir": dest_dir})
        self.ops = [op for seq, op in enumerate(self.ops) if seq not in remove]
        self.edit([], at=at)
        self.rejection = None

    def judge_again(self) -> None:
        """Forget an approval no person gave, so the policy in force now decides."""
        self.state = PlanState.previewed
        self.approval = None

    def reject(self, *, revision: int, by: str, via: str, at: str, note: str) -> None:
        self._reviewing(revision)
        self.rejection = {"by": by, "via": via, "at": at, "revision": revision, "note": note}
        if self.state is PlanState.approved:
            self.state = PlanState.previewed
            self.approval = None
        self.updated_at = at

    def _reviewing(self, revision: int) -> None:
        """An answer of the user applies to the revision they read, not to a later one."""
        if self.state not in EDITABLE:
            raise TctError(
                ErrorCode.plan_already_applied,
                f"plan {self.plan_id} is {self.state} and cannot change",
                "Create a new plan.",
                {"plan_id": self.plan_id, "state": self.state.value},
            )
        if revision != self.revision:
            raise TctError(
                ErrorCode.plan_not_approved,
                f"plan {self.plan_id} changed since it was shown",
                "Read it again.",
                {"plan_id": self.plan_id, "reason": "stale_preview"},
            )

    def mark_previewed(self, *, at: str) -> None:
        """Issue the token of this revision (once) and move ``draft`` to ``previewed``."""
        if self.state is PlanState.draft:
            self.state = PlanState.previewed
            self.updated_at = at
        if self.confirm_token is None and self.state in (PlanState.previewed, PlanState.approved):
            self.confirm_token = secrets.token_urlsafe(16)

    def approve(
        self,
        token: str | None,
        *,
        by: str,
        via: str,
        at: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """The one transition ``previewed -> approved``. ``token`` must be the current one."""
        if self.state is PlanState.approved and self.token_is(token):
            return  # idempotent
        if self.state is not PlanState.previewed or self.confirm_token is None:
            raise self._not_approved("not_previewed", "Preview the plan first.")
        if not self.token_is(token):
            raise self._not_approved("stale_preview", "The plan changed: preview it again.")
        self.state = PlanState.approved
        self.approval = {
            "by": by,
            "via": via,
            "at": at,
            "revision": self.revision,
            **(extra or {}),
        }
        self.rejection = None
        self.updated_at = at

    def token_is(self, token: str | None) -> bool:
        return (
            token is not None
            and self.confirm_token is not None
            and secrets.compare_digest(token, self.confirm_token)
        )

    def _not_approved(self, reason: str, hint: str) -> TctError:
        return TctError(
            ErrorCode.plan_not_approved,
            f"plan {self.plan_id} is not approved ({reason.replace('_', ' ')})",
            hint,
            {"plan_id": self.plan_id, "reason": reason},
        )


class PlanStore:
    """The plan files of one base."""

    def __init__(self, layout: Layout) -> None:
        self._dir = layout.tct / "plans"

    def path(self, plan_id: str) -> Path:
        if not is_ulid(plan_id.upper()):
            raise TctError(
                ErrorCode.plan_not_found,
                f"no plan has the id {plan_id!r}",
                "Pass the plan_id that plan_create returned.",
            )
        return self._dir / f"{plan_id.upper()}.json"

    def ids(self) -> list[str]:
        """Every plan id, newest first (a ULID sorts by time)."""
        try:
            names = [p.stem for p in self._dir.glob("*.json")]
        except OSError:
            return []
        return sorted((n for n in names if is_ulid(n)), reverse=True)

    def get(self, plan_id: str) -> Plan:
        path = self.path(plan_id)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raise TctError(
                ErrorCode.plan_not_found,
                f"no plan has the id {plan_id!r}",
                "Pass the plan_id that plan_create returned.",
            ) from None
        try:
            plan = Plan.model_validate_json(raw)
        except ValueError as exc:
            if _newer(raw):
                raise TctError(
                    ErrorCode.not_supported,
                    f"plan {plan_id} was written by a newer telcontar",
                    "Upgrade telcontar.",
                ) from None
            raise TctError(
                ErrorCode.kb_invalid, f"plan {plan_id} is not a valid plan file: {exc}"
            ) from None
        return plan

    def save(self, plan: Plan) -> None:
        write_atomic(self.path(plan.plan_id), (plan.model_dump_json(indent=1) + "\n").encode())


def _newer(raw: bytes) -> bool:
    try:
        return int(json.loads(raw).get("v", 0)) > PLAN_VERSION
    except (ValueError, TypeError, AttributeError):
        return False
