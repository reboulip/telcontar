"""Plans made only of decisions the user already took (ADR-40). They run without another approval
in every mode except ``always``.

Nothing on a plan says where it came from: a skill builds a bundle plan with ``plan_add_ops``, and
plan files travel with the folder. So each operation is checked again against the records, at
preview and at apply. An operation is decided when it is:

- a trash of a ``duplicate`` member of a bundle a person validated, or of a document a person
  judged of no value (``no_value``) that holds no decision in force;
- an archive, to exactly ``_archive/<its folder>``, of a ``superseded`` member of such a bundle, or
  of a document a person judged only ``contextual``.

- a rename, in a plan of renames only, that conforms to a naming convention approved since ADR-44.

A bundle counts only with a live canonical member the plan leaves alone, and for a member only while
its text and the canonical's are those the person validated. A document that a bundle still keeps
(canonical or complementary) is never decided away.
"""

from __future__ import annotations

from posixpath import dirname
from typing import Any

from telcontar.core import machinepolicy
from telcontar.core.conformance import assess
from telcontar.core.plans.model import ARCHIVE_DIR, Archive, Plan, Trash
from telcontar.core.plans.preview import Simulation
from telcontar.core.policy import approved_policy
from telcontar.core.repository.base import KnowledgeBase

PERSON = ("user", "elicitation", "view")
"""Who may have validated a bundle that drives a plan: never ``chat`` (a model's word alone sends
nothing to the trash or the archive)."""
KEPT = ("canonical", "complementary")


def archive_dest(path: str) -> str:
    """Where a document is archived: ``_archive/`` and the folder it was in."""
    parent = dirname(path)
    return f"{ARCHIVE_DIR}/{parent}" if parent else ARCHIVE_DIR


def decided(mode: str, kb: KnowledgeBase, plan: Plan, simulation: Simulation) -> bool:
    """The plan carries out decisions the user already took, and ``mode`` lets such a plan run."""
    if mode == "destructive_only" and _renames_decided(kb, plan, simulation):
        return True  # in ``policy`` mode, conforming is enough and gives a sample to check
    return mode in ("policy", "destructive_only") and wholly_decided(kb, plan, simulation)


def _renames_decided(kb: KnowledgeBase, plan: Plan, simulation: Simulation) -> bool:
    if not plan.ops or any(op.op != "rename" for op in plan.ops):
        return False
    if machinepolicy.load().rules.get("approval.mode") in ("always", "destructive_only"):
        return False  # the administrator asked for a person before each rename
    policy = approved_policy(kb)
    if policy is None or policy.naming is None or policy.naming.lang is None:
        return False
    found = assess(kb, plan, simulation)
    return found is not None and found.conforming


def wholly_decided(kb: KnowledgeBase, plan: Plan, simulation: Simulation) -> bool:
    """True when the plan is valid and every operation carries out a decision of the user."""
    acts = [op for op in plan.ops if isinstance(op, Trash | Archive)]
    if not plan.ops or len(acts) != len(plan.ops) or not simulation.ok:
        return False  # any other kind of operation waits for a person
    # Imported here: the plan commands import this module, and capitalise imports them.
    from telcontar.core.commands.capitalise import KIND, _current, _units
    from telcontar.core.commands.placement import documents

    docs = {doc.doc_id: doc for doc in documents(kb)}
    by_path = {doc.path: doc for doc in docs.values()}
    targets = [
        docs.get(op.doc) if op.doc is not None else by_path.get(op.path or "") for op in acts
    ]
    touched = {doc.doc_id for doc in targets if doc is not None}

    def seen(member: dict[str, Any]) -> bool:
        """The person validated this text (a bundle saved before RV6 has none: it fails closed)."""
        doc = docs.get(str(member.get("doc")))
        return doc is not None and member.get("content_id") == doc.content_id

    roles: dict[str, set[str]] = {}  # doc -> its roles in the bundles a person validated
    kept: set[str] = set()  # the documents a bundle that is not rejected still keeps
    for _, data in kb.records.live("bundle"):
        members = [m for m in data.get("members") or [] if isinstance(m, dict)]
        if data.get("status") != "rejected":
            kept |= {str(m.get("doc")) for m in members if m.get("role") in KEPT}
        canonical = [m for m in members if m.get("role") == "canonical"]
        sound = bool(canonical) and all(
            seen(c) and str(c.get("doc")) not in touched for c in canonical
        )
        if sound and data.get("status") == "validated" and data.get("status_by") in PERSON:
            for m in filter(seen, members):
                roles.setdefault(str(m.get("doc")), set()).add(str(m.get("role")))
    choices: dict[str, Any] = dict(kb.records.live(KIND))
    _, holders = _units(kb)
    for op, doc in zip(acts, targets, strict=True):
        if doc is None or doc.doc_id in kept:
            return False
        choice = _current(choices, doc) or {}
        chose = choice.get("disposition") if choice.get("status") == "validated" else None
        role = roles.get(doc.doc_id, set())
        if isinstance(op, Trash):
            if not ("duplicate" in role or (chose == "no_value" and not holders[doc.content_id])):
                return False
        elif op.dest.rstrip("/") != archive_dest(doc.path) or not (
            "superseded" in role or chose == "contextual"
        ):
            return False
    return True
