"""``kb.check``: the health check of a base (UC-CHK). It reads the records and the state, proposes
nothing and writes nothing; each finding says which journey deals with it."""

from __future__ import annotations

import json
import os
import unicodedata
from collections.abc import Iterable
from posixpath import basename, splitext
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pathvalidate import ValidationError, validate_filename

from telcontar.core import placements, taxonomy
from telcontar.core.commands import command
from telcontar.core.commands.placement import documents
from telcontar.core.commands.plan import _kb
from telcontar.core.commands.status import StatusParams, kb_status
from telcontar.core.context import CallContext
from telcontar.core.duplicates import duplicate_groups
from telcontar.core.graph.current import superseded_by
from telcontar.core.naming import placeholders, render
from telcontar.core.plans.preview import MAX_ABSOLUTE, MAX_SHAREPOINT
from telcontar.core.policy import approved_policy
from telcontar.core.profiles.loader import load_profile
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line
from telcontar.core.safety.egress import text_withheld
from telcontar.core.state.knowledge import merged_field_rows

LOW_VALUE, LOW_DOCUMENTS = 0.5, 3
"""A folder is worth another look below this reliability, with at least that many documents."""

KINDS: dict[str, tuple[str | None, str | None, str | None]] = {
    # kind: (skill, prompt, command line)
    "duplicates": ("tct-check", "check", "tct duplicates"),
    "superseded_in_reference": ("tct-bundles", "bundles", None),
    "open_contradictions": ("tct-bundles", "bundles", "tct contradictions"),
    "outside_plan": ("tct-ventilate", "ventilate", "tct ventilate"),
    "long_paths": (None, None, None),
    "nonconforming_names": (None, None, None),
    "low_reliability": ("tct-analyse-document", None, "tct analyze"),
}


class CheckParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=50, ge=1, le=500, description="Items listed per finding.")


class Item(BaseModel):
    ref: str
    path: str = ""
    detail: str = ""
    expected: str = ""


class Finding(BaseModel):
    kind: str
    status: Literal["ok", "found", "not_checked"]
    count: int = 0
    reason: str = ""
    """Why it was not checked, or checked only in part."""
    journey: str | None = None
    prompt: str | None = None
    command: str | None = None
    items: list[Item] = Field(default_factory=list)
    truncated: bool = False


class CheckResult(BaseModel):
    v: int = 1
    last_scan: str | None
    findings: list[Finding]


def _archived(path: str) -> bool:
    """Whether a folder of the path is an archive: its old documents are where they belong."""
    return any(
        part.casefold() == "_archive" or part.casefold().startswith("archiv")
        for part in path.split("/")[:-1]
    )


def _finding(kind: str, items: Iterable[Item], limit: int, reason: str = "") -> Finding:
    found = list(items)
    skill, prompt, line = KINDS[kind]
    return Finding(
        kind=kind,
        status="found" if found else "not_checked" if reason else "ok",
        count=len(found),
        reason=reason,
        journey=skill,
        prompt=prompt,
        command=line,
        items=found[:limit],
        truncated=len(found) > limit,
    )


def _convention(kb: KnowledgeBase) -> tuple[str, int | None] | None:
    """The naming pattern the base follows: the approved policy's, else the plan's, else the
    profile's."""
    if (policy := approved_policy(kb)) is not None and policy.naming is not None:
        return policy.naming.pattern, policy.naming.max_length
    plan = taxonomy.target(kb.layout)
    if plan is not None and plan.conventions.naming:
        return plan.conventions.naming, None
    naming = load_profile(kb.settings.profile, root=kb.root).doc.naming
    return (naming.pattern, naming.max_length) if naming and naming.pattern else None


def _names(kb: KnowledgeBase, docs: list[Any]) -> tuple[list[Item], str]:
    convention = _convention(kb)
    fields = kb.state.field_rows()
    out = []
    for doc in docs:
        name = basename(doc.path)
        problem = expected = ""
        try:
            validate_filename(name, platform="universal")
        except ValidationError:
            problem = "not a valid name on every system"
        if name != name.rstrip(" .") or splitext(name)[0].endswith((" ", ".")):
            problem = "ends with a space or a dot"
        if not unicodedata.is_normalized("NFC", name):
            problem = "accents written as separate characters"
            expected = unicodedata.normalize("NFC", name)
        if not problem and convention is not None:
            merged = merged_field_rows(
                fields.get(("doc", doc.doc_id), {}), fields.get(("content", doc.content_id), {})
            )
            values = {
                key: str(json.loads(merged[key]["value_json"]))
                for key in placeholders(convention[0])
                if key in merged
            }
            wanted = render(convention[0], values, splitext(name)[1], convention[1])
            if wanted is not None and wanted != unicodedata.normalize("NFC", name):
                problem, expected = "does not follow the naming convention", wanted
        if problem:
            out.append(Item(ref=doc.doc_id, path=doc.path, detail=problem, expected=expected))
    return out, "" if convention else "no_naming_convention"


@command("kb.check", params=CheckParams, result=CheckResult, read_only=True)
def kb_check(ctx: CallContext, params: CheckParams) -> CheckResult:
    """The health of a base: duplicates, old versions among the references, open contradictions,
    documents outside the filing plan, long paths, names, folders to read again."""
    kb = _kb(ctx)
    limit = params.limit
    last = kb.history.last("scan")
    if last is None:
        return CheckResult(
            last_scan=None,
            findings=[_finding(kind, [], limit, "no_scan") for kind in KINDS],
        )
    docs = documents(kb)
    current = [d for d in docs if not _archived(d.path)]
    paths = placements.live_paths(kb)
    findings = []

    copies = [
        Item(ref=row["doc_id"], path=row["path"], expected=group[0]["path"])
        for group in duplicate_groups(kb)
        for row in group[1:]
    ]
    findings.append(_finding("duplicates", copies, limit))

    newer = superseded_by(kb.records)
    old = [
        Item(ref=d.doc_id, path=d.path, detail=paths.get(newer[d.doc_id], newer[d.doc_id]))
        for d in current
        if d.doc_id in newer
    ]
    findings.append(_finding("superseded_in_reference", old, limit))

    withheld = text_withheld(ctx, kb)
    clashes = [
        Item(
            ref=cid,
            detail=""
            if withheld
            else one_line(neutralise_markers(str(data.get("why") or "")), 200),
        )
        for cid, data in sorted(kb.records.live("contradiction"))
        if data.get("status") != "resolved"
    ]
    findings.append(_finding("open_contradictions", clashes, limit))

    plan = taxonomy.target(kb.layout)
    if plan is None:
        findings.append(_finding("outside_plan", [], limit, "no_taxonomy"))
    else:
        kept = {d.doc_id for d in current}
        gaps, _ = placements.gaps(kb, plan, len(paths))
        outside = [
            Item(ref=g.doc_id, path=g.path, detail=g.kind, expected=g.expected or "")
            for g in gaps
            if g.doc_id in kept
        ]
        findings.append(_finding("outside_plan", outside, limit))

    long = [
        Item(ref=d.doc_id, path=d.path, detail=f"{len(os.fspath(kb.root / d.path))} characters")
        for d in docs
        if len(os.fspath(kb.root / d.path)) > MAX_ABSOLUTE or len(d.path) > MAX_SHAREPOINT
    ]
    findings.append(_finding("long_paths", long, limit))

    names, reason = _names(kb, current)
    if withheld:  # a conventional name is built from the title and other fields of the document
        names = [n.model_copy(update={"expected": ""}) for n in names]
    findings.append(_finding("nonconforming_names", names, limit, reason))

    status = kb_status(ctx, StatusParams())
    weak = [
        Item(
            ref=b.key or "",
            path=b.key or "",
            detail=f"reliability {b.value}, {b.documents} documents",
        )
        for b in status.reliability.by_folder
        if b.value is not None and b.value < LOW_VALUE and b.documents >= LOW_DOCUMENTS
    ]
    findings.append(_finding("low_reliability", weak, limit))
    return CheckResult(last_scan=last.data.get("scan_id"), findings=findings)
