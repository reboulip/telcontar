"""Does a plan stay inside the approved policy? One label per operation.

``conforms``, ``below_threshold``, or ``deviation:<why>``. A plan runs without a person only when
every operation conforms and its simulation has no error. Everything not listed here deviates.
"""

from __future__ import annotations

import fnmatch
import hashlib
import math
from collections.abc import Mapping
from posixpath import basename, splitext
from typing import Any

from pydantic import BaseModel, Field

from telcontar.core import calibration, placements, taxonomy
from telcontar.core.duplicates import duplicate_groups
from telcontar.core.errors import TctError
from telcontar.core.naming import field_values, placeholders, render
from telcontar.core.plans.apply import content_id_of
from telcontar.core.plans.model import NOTES_PREFIX, Plan
from telcontar.core.plans.preview import Change, Simulation
from telcontar.core.policy import Naming, Policy, approved_policy
from telcontar.core.profiles.loader import type_labels
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.collisions import collision_key
from telcontar.core.state.knowledge import merged_field_rows

CONFORMS = "conforms"
BELOW = "below_threshold"
SYSTEM_FILES = frozenset({"thumbs.db", "ehthumbs.db", "desktop.ini", ".ds_store"})
TEMP_OFFICE = ("~$*", "~wrl*.tmp")
MIN_SAMPLE = 3
VERIFIABLE_SOURCES = frozenset({"human", "embedded", "filename", "path"})
"""Field sources that are not a model's reading of the document: all that counts for a convention
approved before ADR-44."""


class Conformance(BaseModel):
    version: int
    conforming: bool
    labels: dict[int, str] = Field(default_factory=dict)
    below_threshold: int = 0
    deviations: int = 0
    sample: list[int] = Field(default_factory=list)
    """Operations to check by hand after the apply."""


class _Check:
    def __init__(self, kb: KnowledgeBase, plan: Plan, policy: Policy) -> None:
        self.kb, self.plan, self.policy = kb, plan, policy
        version = policy.taxonomy_version  # None: a naming convention alone, nothing is filed
        found = None if version is None else taxonomy.get(kb.layout, version)
        self.physical = found is not None and found.physical
        self.folders = {} if found is None else placements.folder_keys(found)
        self.types = type_labels(kb, policy.naming.lang if policy.naming else None)
        self.parents = {
            "/".join(parts[:n])
            for parts in (key.split("/") for key in self.folders)
            for n in range(1, len(parts) + 1)
        }
        self._canonical: set[str] | None = None
        self.gone = {
            c.upper()
            for c in (getattr(op, "doc", None) for op in plan.ops if op.op != "set_category")
            if c
        }

    def label(self, op: Any, change: Change) -> str:
        if change.outcome == "failed":
            return "deviation:invalid"
        if change.outcome == "skipped":
            return CONFORMS
        version = self.policy.taxonomy_version
        same = version is not None and self.plan.taxonomy_version in (None, version)
        if op.op == "move":
            if change.doc_id is None:
                return "deviation:folder_op"
            category = self.folders.get(collision_key(op.dest_dir.strip("/")))
            if category is None or not self.physical or not same:
                return "deviation:structure"
            return self.placement(change.doc_id, category)
        if op.op == "set_category":
            if not same:
                return "deviation:structure"
            return self.placement(op.doc.upper(), op.category)
        if op.op == "mkdir":
            known = collision_key(str(change.to)) in self.parents and self.physical
            return CONFORMS if known else "deviation:structure"
        if op.op == "rename":
            return self.rename(op, change)
        if op.op == "trash":
            return self.trash(op, change)
        if op.op == "quarantine":
            return self.quarantine(op)
        if op.op == "write_file" and str(change.to).startswith(NOTES_PREFIX):
            return CONFORMS
        return "deviation:op_not_covered"

    def placement(self, doc_id: str, category: str) -> str:
        return placement_label(self.kb, self.policy, self.plan.placement_run, doc_id, category)

    def _fields(self, doc_id: str) -> dict[str, Any]:
        rows = self.kb.state.query("SELECT content_id FROM documents WHERE doc_id = ?", (doc_id,))
        owners = {"doc": doc_id, "content": rows[0]["content_id"] if rows else ""}
        found: dict[str, dict[str, Any]] = {"doc": {}, "content": {}}
        for kind, owner in owners.items():
            for row in self.kb.state.query(
                "SELECT * FROM fields WHERE owner_kind = ? AND owner_id = ?", (kind, owner)
            ):
                found[kind][row["name"]] = dict(row)
        return dict(merged_field_rows(found["doc"], found["content"]))

    def rename(self, op: Any, change: Change) -> str:
        naming = self.policy.naming
        if change.doc_id is None:
            return "deviation:folder_op"
        if naming is None:
            return "deviation:naming"
        fields = self._fields(change.doc_id)
        values = field_values(naming.pattern, fields, self.types)
        extension = splitext(str(change.from_))[1]
        if op.new_name != render(naming.pattern, values, extension, naming.max_length):
            return "deviation:naming"
        sure = name_sure(naming, fields, self.policy.thresholds.rename_min_confidence)
        return CONFORMS if sure else BELOW

    def trash(self, op: Any, change: Change) -> str:
        if change.doc_id is None:
            return "deviation:folder_op"
        if op.reason not in self.policy.trash_criteria:
            return "deviation:criterion"
        name = basename(str(change.from_)).casefold()
        if op.reason == "exact_duplicate_non_canonical":
            if self._canonical is None:  # the copy kept of each group, if the plan leaves it alone
                self._canonical = set()
                for group in duplicate_groups(self.kb):
                    kept = group[0]
                    if kept["doc_id"] not in self.gone and self._holds(kept):
                        self._canonical |= {row["doc_id"] for row in group[1:]}
            ok = change.doc_id in self._canonical
        elif op.reason == "empty_file":
            path = self.kb.root / str(change.from_)
            ok = path.is_file() and path.stat().st_size == 0
        elif op.reason == "temp_office_file":
            ok = any(fnmatch.fnmatchcase(name, pattern) for pattern in TEMP_OFFICE)
        else:
            ok = name in SYSTEM_FILES
        return CONFORMS if ok else "deviation:criterion"

    def _holds(self, row: dict[str, Any]) -> bool:
        """The file still has, on disk now, the content the last scan saw."""
        try:
            return content_id_of(self.kb.root / row["path"]) == row["content_id"]
        except OSError:
            return False

    def quarantine(self, op: Any) -> str:
        if op.reason not in self.policy.quarantine_criteria:
            return "deviation:criterion"
        if op.reason != "failed_extraction":
            return "deviation:unverified"
        rows = self.kb.state.query(
            "SELECT content_id FROM documents WHERE doc_id = ?", (op.doc.upper(),)
        )
        record = self.kb.records.get("content", rows[0]["content_id"]) if rows else None
        failed = bool(record and (record.get("markers") or {}).get("failed"))
        return CONFORMS if failed else "deviation:criterion"


def name_sure(naming: Naming, fields: Mapping[str, Mapping[str, Any]], floor: float) -> bool:
    """Whether the fields of a conventional name, all present, are sure enough to rename."""
    # ADR-44: the person who approves the convention also accepts what a model read, from the
    # threshold. An approval given before says nothing of it.
    read = naming.lang is not None
    return all(
        (read or fields[n]["source"] in VERIFIABLE_SOURCES) and fields[n]["confidence"] >= floor
        for n in placeholders(naming.pattern)
    )


def placement_label(
    kb: KnowledgeBase, policy: Policy, run_id: str | None, doc_id: str, category: str
) -> str:
    """Filing ``doc_id`` into ``category``: the user's validated choice or a person's placement
    conforms; a stage's placement conforms from the policy threshold, or from the stage's measured
    floor when higher. A stage measured and found imprecise never does."""
    record = kb.records.get("placement", doc_id) or {}
    if record.get("status") == "validated":
        return CONFORMS if record.get("category") == category else "deviation:no_placement"
    evidence: dict[str, Any] = record
    if run_id:
        rows = kb.state.query(
            "SELECT category, stage, confidence FROM placement_item WHERE run_id = ? AND doc_id = ?",
            (run_id, doc_id),
        )
        evidence = dict(rows[0]) if rows else {}
    stage = evidence.get("stage")
    if evidence.get("category") != category or stage is None:
        return "deviation:no_placement"
    if stage == "human":
        return CONFORMS
    version = policy.taxonomy_version
    if version is None:
        return "deviation:structure"
    measured = calibration.floor(kb, version, str(stage))
    if measured is None:  # not trusted here: no default, or measured and found imprecise
        return BELOW
    floor = max(policy.thresholds.placement_min_confidence, measured)
    return CONFORMS if float(evidence.get("confidence") or 0) >= floor else BELOW


def _sample(plan: Plan, seqs: list[int], ratio: float) -> list[int]:
    if not ratio or not seqs:
        return []
    size = min(len(seqs), max(MIN_SAMPLE, math.ceil(ratio * len(seqs))))
    ranked = sorted(
        seqs,
        key=lambda s: hashlib.sha256(f"{plan.plan_id}:{plan.revision}:{s}".encode()).hexdigest(),
    )
    return sorted(ranked[:size])


def check_plan(
    kb: KnowledgeBase, plan: Plan, policy: Policy, simulation: Simulation
) -> Conformance:
    try:
        check = _Check(kb, plan, policy)
    except TctError:  # the taxonomy of the policy is gone: nothing conforms
        labels = dict.fromkeys(range(len(plan.ops)), "deviation:structure")
        return Conformance(
            version=policy.version, conforming=False, labels=labels, deviations=len(labels)
        )
    changes = {change.seq: change for change in simulation.changes}
    labels = {
        seq: check.label(op, changes[seq]) if seq in changes else "deviation:invalid"
        for seq, op in enumerate(plan.ops)
    }
    below = sum(label == BELOW for label in labels.values())
    good = [seq for seq, label in labels.items() if label == CONFORMS]
    conforming = simulation.ok and len(good) == len(labels)
    return Conformance(
        version=policy.version,
        conforming=conforming,
        labels=labels,
        below_threshold=below,
        deviations=len(labels) - len(good) - below,
        sample=_sample(plan, good, policy.control_sample),
    )


def assess(kb: KnowledgeBase, plan: Plan, simulation: Simulation) -> Conformance | None:
    """The check of ``plan`` against the policy in force, or ``None`` when there is none."""
    policy = approved_policy(kb)
    return None if policy is None else check_plan(kb, plan, policy, simulation)
