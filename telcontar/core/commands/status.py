"""``kb.status``: the state of a base at a glance (what ``tct status --json`` prints).

This result model is the one schema shared by ``tct status --json`` and the future MCP
``kb_status`` (``v`` is its version). Everything is derived on each call from the projection,
the history and the profile, so it is identical after a ``rebuild``; ``jobs`` is the only part that
comes from the running engine and it is empty when nothing is pending.

The filters keep the documents that match **all** of ``path`` / ``state`` / ``type``; several
``state`` values match if **any** of them does. ``path`` is a folder (the folder itself or anything
below it). Every figure below is computed on the filtered documents: ``files`` over all of them,
the knowledge levels, markers and reliability over the live ones (neither missing nor ignored).
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import JobState
from telcontar.core.profiles import load_profile
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.knowledge import (
    Reliability,
    doc_level,
    merged_field_rows,
    reliability,
    stale_reasons,
)
from telcontar.core.sheet import README_NOTES, readme_state
from telcontar.core.state.status import FILE_STATES, LEVELS, is_live, level

MARKERS = ("stale", "failed", "excluded", "quarantined", "trashed")
STATES = (*FILE_STATES, "duplicate", *LEVELS, *MARKERS)
"""The values ``state`` accepts: a file state, ``duplicate``, a level, or a marker."""

MAX_SUGGESTIONS = 3
PENDING_JOBS = {JobState.queued, JobState.running, JobState.interrupted}


class StatusParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str | None = None
    state: list[str] = Field(default_factory=list)
    type: str | None = None


class KbInfo(BaseModel):
    id: str
    name: str
    profile: str


class Filters(BaseModel):
    path: str | None
    state: list[str]
    type: str | None


class LastScan(BaseModel):
    scan_id: str
    at: str
    counts: dict[str, int]


class JobProgress(BaseModel):
    done: int
    total: int | None = None


class JobInfo(BaseModel):
    job_id: str
    kind: str
    state: str
    progress: JobProgress | None = None


class Documents(BaseModel):
    tracked: int
    live: int


class Knowledge(BaseModel):
    levels: dict[str, int]
    markers: dict[str, int]


class Suggestion(BaseModel):
    """What to do next. ``command`` is a command that exists, or ``None`` when none does yet."""

    text: str
    command: str | None


class KbStatus(BaseModel):
    v: Literal[1] = 1
    kb: KbInfo
    filters: Filters
    last_scan: LastScan | None
    jobs: list[JobInfo]
    documents: Documents
    files: dict[str, int]
    knowledge: Knowledge
    reliability: Reliability
    suggestions: list[Suggestion]
    readme: str = "none"
    """The root README the base maintains: none, current, edited, no_markers, damaged, missing,
    unreadable."""
    readme_hint: str | None = None
    """Why tct leaves the README alone and what the user can do about it."""


def _folder(value: str | None) -> str | None:
    """The ``path`` filter as a clean base-relative folder, or ``None`` for no filter."""
    if value is None:
        return None
    folder = value.strip("/")
    if value.startswith("/") or ".." in folder.split("/"):
        raise TctError(
            ErrorCode.invalid_argument,
            f"path {value!r} is not a folder of the base",
            "Give a folder relative to the base, with / separators.",
        )
    return folder or None


@command("kb.status", params=StatusParams, result=KbStatus, read_only=True)
def kb_status(ctx: CallContext, params: StatusParams) -> KbStatus:
    """Summarise a base: file states, knowledge levels, markers, reliability and what to do next."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    unknown = [value for value in params.state if value not in STATES]
    if unknown:
        raise TctError(
            ErrorCode.invalid_argument,
            f"unknown state filter {unknown[0]!r}",
            f"Use one of: {', '.join(STATES)}.",
        )
    folder = _folder(params.path)
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
    contents = {row["content_id"]: row for row in kb.state.query("SELECT * FROM contents")}
    stored = kb.state.field_rows()
    profile = load_profile(kb.settings.profile, root=kb.root)
    required = profile.required_fields()

    tracked: list[dict[str, Any]] = []
    merged_by_doc: dict[str, dict[str, Any]] = {}
    for row in rows:
        if (
            folder is not None
            and row["path"] != folder
            and not row["path"].startswith(folder + "/")
        ):
            continue
        merged = merged_field_rows(
            stored.get(("doc", row["doc_id"]), {}), stored.get(("content", row["content_id"]), {})
        )
        if params.type is not None and _type_of(merged) != params.type:
            continue
        content = contents.get(row["content_id"])
        row["level"] = doc_level(
            level(
                doc_producer=row["prequal_producer"],
                content_producer=content["prequal_producer"] if content else None,
            ),
            required,
            merged,
        )
        row["stale"] = any(
            stale_reasons(profile, name, value, row["content_id"]) for name, value in merged.items()
        )
        row["failed"] = bool(content and content["failed_reason"])
        if params.state and not any(_matches(row, wanted) for wanted in params.state):
            continue
        tracked.append(row)
        merged_by_doc[row["doc_id"]] = merged

    live = [row for row in tracked if is_live(row)]
    by_state = Counter(row["state"] for row in tracked)
    files: dict[str, int] = {state: by_state.get(state, 0) for state in FILE_STATES}
    files["duplicate"] = sum(1 for row in tracked if row["duplicate"])
    levels = Counter(row["level"] for row in live)
    # a file stays "new" until the next scan, even once analysed; one that has no text never will be
    to_analyse = sum(
        1
        for row in tracked
        if row["state"] == "new" and row["level"] in ("L0", "L1") and not row["failed"]
    )
    markers = {
        "stale": sum(1 for row in live if row["stale"]),
        "failed": sum(1 for row in live if row["failed"]),
        "excluded": sum(1 for row in live if row["excluded"]),
        "quarantined": sum(1 for row in live if row["quarantined"]),
        "trashed": sum(1 for row in tracked if row["trashed"]),  # a trashed file is gone, not live
    }
    jobs = [
        JobInfo(
            job_id=j["job_id"],
            kind=j["kind"],
            state=str(j["state"]),
            progress=JobProgress(**j["progress"]),
        )
        for j in ctx.jobs.jobs(kb.settings.kb_id)
        if j["state"] in PENDING_JOBS
    ]
    return KbStatus(
        kb=KbInfo(id=kb.settings.kb_id, name=kb.settings.name, profile=kb.settings.profile),
        filters=Filters(path=folder, state=params.state, type=params.type),
        last_scan=_last_scan(last),
        jobs=jobs,
        documents=Documents(tracked=len(tracked), live=len(live)),
        files=files,
        knowledge=Knowledge(levels={name: levels.get(name, 0) for name in LEVELS}, markers=markers),
        reliability=reliability(
            profile,
            ((r["path"], merged_by_doc[r["doc_id"]]) for r in live),
            _units_by_path(kb, live),
        ),
        suggestions=_suggestions(files, to_analyse, markers["stale"], jobs),
        readme=(readme := readme_state(kb)),
        readme_hint=README_NOTES.get(readme),
    )


def _units_by_path(kb: KnowledgeBase, live: list[dict[str, Any]]) -> Counter[str]:
    """How many knowledge units each live document gives. Two copies of a content each count its
    units: both folders hold them."""
    per_content: Counter[str] = Counter()
    for _, data in kb.records.live("ku"):
        source = (data.get("provenance") or {}).get("fragment")
        if data.get("status") != "rejected" and isinstance(source, str):
            per_content[source.split("#", 1)[0]] += 1
    return Counter({row["path"]: per_content[row["content_id"]] for row in live})


def _type_of(merged: dict[str, Any]) -> str | None:
    row = merged.get("type")
    value = None if row is None else json.loads(row["value_json"])
    return value if isinstance(value, str) else None


def _matches(row: dict[str, Any], wanted: str) -> bool:
    if wanted in FILE_STATES:
        return bool(row["state"] == wanted)
    if wanted == "duplicate":
        return bool(row["duplicate"])
    if wanted in LEVELS:
        return bool(row["level"] == wanted)
    return bool(row[wanted])  # stale, failed, excluded, quarantined, trashed


def _last_scan(event: Any) -> LastScan | None:
    if event is None:
        return None
    counts = event.data.get("counts")
    return LastScan(
        scan_id=str(event.data.get("scan_id", "")),
        at=event.at,
        counts=counts if isinstance(counts, dict) else {},
    )


def _suggestions(
    files: dict[str, int], to_analyse: int, stale: int, jobs: list[JobInfo]
) -> list[Suggestion]:
    """At most three, in order of expected value. A command is named only if it exists."""
    found = []
    if any(job.state == JobState.interrupted and job.kind == "scan" for job in jobs):
        found.append(Suggestion(text="resume the interrupted scan", command="tct scan"))
    if to_analyse:
        found.append(
            Suggestion(text=f"analyse the {to_analyse} new documents", command="tct analyze")
        )
    if stale:
        found.append(
            Suggestion(text=f"reproduce the {stale} out-of-date documents", command="tct analyze")
        )
    if files["duplicate"]:
        found.append(
            Suggestion(
                text=f"review the {files['duplicate']} duplicates",
                command="tct duplicates",
            )
        )
    return found[:MAX_SUGGESTIONS]
