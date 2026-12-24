"""``bundle.candidates`` (a job) and ``bundle.page``: the documents that may belong together."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import bundling
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.placement import PlacementSelection, documents
from telcontar.core.commands.plan import _kb
from telcontar.core.context import CallContext
from telcontar.core.duplicates import duplicate_groups
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction.fragments import content_fragments
from telcontar.core.jobs import JobContext, JobHandler, JobState
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.safety.delimiter import neutralise_markers
from telcontar.core.safety.egress import text_withheld
from telcontar.core.state.knowledge import merged_field_rows

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

KIND = "bundle_candidates"
BUSY = (JobState.queued, JobState.running)
FOLDER = "bundles"
_RUN_ID = re.compile(r"bc-[A-Za-z0-9_-]+")


class CandidateParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selection: PlacementSelection = Field(default_factory=PlacementSelection)


class CandidatesStarted(BaseModel):
    job_id: str


class CandidateDoc(BaseModel):
    doc_id: str
    path: str
    content_id: str
    title: str | None = None
    date: str | None = None
    version: str = ""


class CandidatePair(BaseModel):
    a: str
    b: str
    exact: bool = False
    jaccard: float | None = None
    name: float | None = None
    shared_fragments: int = 0
    kus: list[list[str]] = Field(default_factory=list)


class CandidateGroup(BaseModel):
    seq: int
    score: float
    signals: list[str]
    docs: list[CandidateDoc]
    pairs: list[CandidatePair]
    bundles: list[str] = Field(default_factory=list, description="Bundles that already hold one.")


class CandidatePage(BaseModel):
    run_id: str
    counts: dict[str, int]
    warnings: list[str]
    total: int
    groups: list[CandidateGroup]


class CandidateReply(BaseModel):
    """What the MCP tool ``bundle_candidates`` answers: a job to follow, or a page of a run."""

    job_id: str | None = None
    page: CandidatePage | None = None


class CandidatePageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str | None = Field(default=None, description="Default: the newest run.")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=500)


def _value(fields: dict[str, Any], name: str) -> str:
    return str(json.loads(fields[name]["value_json"])) if name in fields else ""


def find(kb: KnowledgeBase, ctx: JobContext, selection: PlacementSelection) -> dict[str, Any]:
    """One run: the groups, what each document is, and what could not be compared."""
    wanted = set(selection.docs or ())
    fields = kb.state.field_rows()
    docs = []
    for item in documents(kb):
        if wanted and item.doc_id not in wanted and item.path not in wanted:
            continue
        if selection.path_prefix is not None and not item.path.startswith(selection.path_prefix):
            continue
        merged = merged_field_rows(
            fields.get(("doc", item.doc_id), {}), fields.get(("content", item.content_id), {})
        )
        docs.append(
            bundling.Doc(
                item.doc_id,
                item.path,
                item.content_id,
                _value(merged, "title"),
                _value(merged, "date"),
            )
        )
    by_id = {doc.doc_id: doc for doc in docs}
    by_content: dict[str, str] = {}
    for doc in docs:
        by_content.setdefault(doc.content_id, doc.doc_id)

    warnings: list[str] = []
    pairs: dict[tuple[str, str], bundling.Pair] = {}

    def pair(a: str, b: str) -> bundling.Pair:
        key = (a, b) if a < b else (b, a)
        return pairs.setdefault(key, bundling.Pair(*key))

    for rows in duplicate_groups(kb):
        members = [row["doc_id"] for row in rows if row["doc_id"] in by_id]
        if len(members) > 1:  # a star from the copy to keep: enough to join them all
            by_content[by_id[members[0]].content_id] = members[0]
            for copy in members[1:]:
                pair(members[0], copy).exact = True

    signatures: dict[str, Any] = {}
    hashes: dict[str, set[str]] = {}
    for done, content_id in enumerate(sorted(by_content)):
        ctx.raise_if_cancelled()
        ctx.progress(done, len(by_content))
        found = content_fragments(kb, content_id, ctx.write_lock())
        if found is None:
            continue
        hashes[content_id] = {f.text_hash for f in found.fragments}
        if (made := bundling.signature(found.text)) is not None:
            signatures[content_id] = made
    if missing := len(by_content) - len(signatures):
        warnings.append(f"{missing} contents have no text: only their names were compared")

    for (a, b), found_near in bundling.near_pairs(signatures, warnings).items():
        pair(by_content[a], by_content[b]).jaccard = found_near
    for (a, b), ratio in bundling.name_pairs(docs).items():
        pair(a, b).name = ratio
    for (a, b), kus in bundling.ku_pairs(kb.records, docs, warnings).items():
        pair(a, b).kus = kus
    edges = bundling.graph_edges(kb.records, docs)
    if not edges:
        warnings.append(
            "no knowledge units about these documents: analyse them at depth L3 to find "
            "documents that share a subject"
        )
    found_groups = bundling.groups(pairs, bundling.communities(edges))

    for group in found_groups:
        for p in group.pairs:
            left, right = by_id[p.a].content_id, by_id[p.b].content_id
            if left in signatures and right in signatures:
                if p.name is not None and p.jaccard is None:
                    p.jaccard = bundling.estimate(signatures[left], signatures[right])
            if left != right:
                p.shared_fragments = len(hashes.get(left, set()) & hashes.get(right, set()))

    held: dict[str, set[str]] = {}
    for bundle_id, data in kb.records.live("bundle"):
        for member in data.get("members") or []:
            held.setdefault(str(member.get("doc")), set()).add(bundle_id)
    # groups that only give units to compare are many: they come after every group of documents
    found_groups.sort(
        key=lambda g: (
            not set(g.signals) - {"ku_pairs"},
            -g.score,
            min(by_id[d].path for d in g.docs),
        )
    )
    out = [
        {
            **bundling.as_json(group),
            "seq": seq,
            "bundles": sorted(set().union(*(held.get(d, set()) for d in group.docs))),
        }
        for seq, group in enumerate(found_groups)
    ]
    signals = Counter(signal for group in found_groups for signal in group.signals)
    used = {d for group in found_groups for d in group.docs}
    return {
        "counts": {
            "documents": len(docs),
            "texts": len(signatures),
            "no_text": len(by_content) - len(signatures),
            "groups": len(out),
            "pairs": sum(len(group.pairs) for group in found_groups),
            **{s: signals[s] for s in ("exact", "near", "name", "community", "ku_pairs")},
        },
        "warnings": warnings,
        "groups": out,
        "docs": {
            d: {
                "path": by_id[d].path,
                "content_id": by_id[d].content_id,
                "title": by_id[d].title,
                "date": by_id[d].date,
                "version": bundling.version_hint(by_id[d].path),
            }
            for d in sorted(used)
        },
    }


def candidates_handler(engine: Engine) -> JobHandler:
    def handler(ctx: JobContext) -> dict[str, Any]:
        kb = engine.resolve_kb(ctx.kb)
        if not isinstance(kb, KnowledgeBase):
            raise TctError(ErrorCode.internal, "an open base has an unexpected type")
        if kb.read_only:
            raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
        params = CandidateParams.model_validate(ctx.params.get("bundles", {}))
        run = find(kb, ctx, params.selection)
        run_id = f"bc-{ctx.job_id}"
        # shortcut: old runs stay in the local cache (core never deletes); prune them when a base
        # that is compared every day shows the folder growing
        write_atomic(
            kb.local_dir / FOLDER / f"{run_id}.json",
            bundling.dump({"run_id": run_id, "at": to_iso(engine.clock()), **run}),
        )
        return {"run_id": run_id, "counts": run["counts"], "warnings": run["warnings"]}

    return handler


@command(
    "bundle.candidates",
    params=CandidateParams,
    result=CandidatesStarted,
    read_only=False,
    task_capable=True,
)
def bundle_candidates(ctx: CallContext, params: CandidateParams) -> CandidatesStarted:
    """Find the documents that may belong together (copies, versions, shared subjects).
    Returns a job id."""
    kb = _kb(ctx)
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    ctx.jobs.register(KIND, candidates_handler(ctx.engine))
    for other in ctx.jobs.jobs(kb.kb_id):
        if other["state"] in BUSY and other["kind"] in (KIND, "scan", "plan_apply"):
            raise TctError(
                ErrorCode.job_running,
                f"a {other['kind']} job is running (job {other['job_id']})",
                "Wait for it, or cancel it.",
                {"job_id": other["job_id"]},
            )
    wire = params.model_dump(mode="json")
    job = ctx.jobs.start(KIND, kb=kb.kb_id, params={"actor": ctx.actor, "bundles": wire})
    return CandidatesStarted(job_id=job.job_id)


def _run(kb: KnowledgeBase, run_id: str | None) -> dict[str, Any]:
    folder = kb.local_dir / FOLDER
    if run_id is None:
        runs = sorted(folder.glob("bc-*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))
        path = runs[-1] if runs else None
    else:
        path = folder / f"{run_id}.json" if _RUN_ID.fullmatch(run_id) else None
    if path is None or not path.is_file():
        raise TctError(
            ErrorCode.invalid_argument,
            "there is no such candidate run",
            "Run bundle.candidates first.",
        )
    return dict(json.loads(path.read_text(encoding="utf-8")))


@command("bundle.page", params=CandidatePageParams, result=CandidatePage, read_only=True)
def bundle_page(ctx: CallContext, params: CandidatePageParams) -> CandidatePage:
    """The groups of a candidate run, the surest first, a page at a time."""
    kb = _kb(ctx)
    run = _run(kb, params.run_id)
    withheld = text_withheld(ctx, kb)

    def shown(doc_id: str) -> CandidateDoc:
        doc = run["docs"][doc_id]
        return CandidateDoc(
            doc_id=doc_id,
            path=doc["path"],
            content_id=doc["content_id"],
            title=None if withheld or not doc["title"] else neutralise_markers(doc["title"])[:200],
            date=doc["date"][:40] or None,
            version=doc["version"],
        )

    return CandidatePage(
        run_id=run["run_id"],
        counts=run["counts"],
        warnings=run["warnings"],
        total=len(run["groups"]),
        groups=[
            CandidateGroup(
                seq=group["seq"],
                score=group["score"],
                signals=group["signals"],
                docs=[shown(d) for d in group["docs"]],
                pairs=[CandidatePair(**p) for p in group["pairs"]],
                bundles=group["bundles"],
            )
            for group in run["groups"][params.offset : params.offset + params.limit]
        ],
    )
