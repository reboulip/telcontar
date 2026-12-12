"""``placement.suggest`` (a job), ``placement.page`` and ``placement.plan``: propose a category for
each document, show the proposals, and turn the sure ones into a plan."""

from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import placement, placements, taxonomy
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.job import RESUMABLE
from telcontar.core.commands.plan import PlanInfo, _info, _kb
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import JobContext, JobHandler, JobState
from telcontar.core.plans.model import (
    MAX_OPS_PER_PLAN,
    Mkdir,
    Move,
    Op,
    Plan,
    PlanStore,
    SetCategory,
)
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.knowledge import merged_field_rows

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

KIND = "placement"
BUSY = (JobState.queued, JobState.running)


class PlacementSelection(BaseModel):
    """Which documents to place. No field set: every live document."""

    model_config = ConfigDict(extra="forbid")

    docs: list[str] | None = Field(default=None, description="Document ids or paths")
    path_prefix: str | None = None


class SuggestParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selection: PlacementSelection = Field(default_factory=PlacementSelection)
    taxonomy_version: int | None = Field(
        default=None, ge=1, description="Default: the applied or validated one, else the newest."
    )


class SuggestStarted(BaseModel):
    job_id: str


class PageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str | None = Field(default=None, description="Default: the newest run.")
    undecided_only: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=5000)


class Candidate(BaseModel):
    category: str
    confidence: float


class Row(BaseModel):
    doc_id: str
    path: str
    category: str | None
    confidence: float
    stage: str | None
    decided: bool
    candidates: list[Candidate]


class PageResult(BaseModel):
    run_id: str
    taxonomy_version: int
    counts: dict[str, int]
    total: int
    rows: list[Row]


class PlacementReply(BaseModel):
    """What the MCP tool ``placement_suggest`` answers: a job to follow, or a page of a run."""

    job_id: str | None = None
    page: PageResult | None = None


class PlanParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str | None = None
    rationale: str = Field(min_length=1, max_length=500, description="Why these moves.")


def _taxonomy(kb: KnowledgeBase, version: int | None) -> taxonomy.Taxonomy:
    if version is not None:
        return taxonomy.get(kb.layout, version)
    if found := taxonomy.target(kb.layout):
        return found
    versions, _ = taxonomy.load_all(kb.layout)
    if not versions:
        raise TctError(
            ErrorCode.invalid_argument,
            "this base has no taxonomy yet",
            "Build one first (taxonomy_save, or the taxonomy prompt).",
        )
    return versions[max(versions)]


def documents(kb: KnowledgeBase) -> list[placement.Doc]:
    """The live documents the engine places: not the ones set aside."""
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    fields = kb.state.field_rows()
    out = []
    for row in kb.state.documents_with_state(latest if isinstance(latest, str) else None):
        if row["missing_since"] or row["ignored"] or row["excluded"] or row["quarantined"]:
            continue
        merged = merged_field_rows(
            fields.get(("doc", row["doc_id"]), {}), fields.get(("content", row["content_id"]), {})
        )
        kind = json.loads(merged["type"]["value_json"]) if "type" in merged else ""
        out.append(placement.Doc(row["doc_id"], row["path"], row["content_id"], str(kind or "")))
    return sorted(out, key=lambda d: d.path)


def propose(
    kb: KnowledgeBase, tax: taxonomy.Taxonomy, selection: PlacementSelection
) -> list[placement.Proposal]:
    """One proposal per selected document. A confirmed placement is carried with what backed it:
    ``human`` only when a person validated the placement itself, so an applied guess is still
    judged as a guess by the approval policy."""
    docs = documents(kb)
    known = {c.id for c in tax.categories}
    confirmed = {
        doc_id: data
        for doc_id, data in kb.records.live("placement")
        if placements.status_of(data) in placements.CONFIRMED and data.get("category") in known
    }
    computed = {
        p.doc_id: p
        for p in placement.place(docs, tax, {i: d["category"] for i, d in confirmed.items()})
    }
    wanted = set(selection.docs or ())
    out = []
    for doc in docs:
        if wanted and doc.doc_id not in wanted and doc.path not in wanted:
            continue
        if selection.path_prefix is not None and not doc.path.startswith(selection.path_prefix):
            continue
        if record := confirmed.get(doc.doc_id):
            validated = record.get("status") == "validated"
            sure = float(record.get("confidence") or (1.0 if validated else 0.0))
            out.append(
                placement.Proposal(
                    doc.doc_id,
                    record["category"],
                    max(sure, placement.DECIDE),  # it was confirmed: keep it decided
                    "human" if validated else record.get("stage"),
                    str(record.get("producer") or ""),
                    [(record["category"], sure)],
                )
            )
        else:
            out.append(computed[doc.doc_id])
    return out


def suggest_handler(engine: Engine) -> JobHandler:
    def handler(ctx: JobContext) -> dict[str, Any]:
        kb = engine.resolve_kb(ctx.kb)
        if not isinstance(kb, KnowledgeBase):
            raise TctError(ErrorCode.internal, "an open base has an unexpected type")
        if kb.read_only:
            raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
        params = SuggestParams.model_validate(ctx.params.get("placement", {}))
        tax = _taxonomy(kb, params.taxonomy_version)
        # Stages 1 and 2 are quick and repeatable: a resumed job starts over.
        ctx.raise_if_cancelled()
        proposals = propose(kb, tax, params.selection)
        counts = Counter(
            (p.stage or "none") if p.decided else "undecided" for p in proposals
        ) + Counter(documents=len(proposals), decided=sum(p.decided for p in proposals))
        run_id = f"pr-{ctx.job_id}"
        at = to_iso(engine.clock())
        with ctx.write_lock(), kb.state.transaction() as conn:
            conn.execute("DELETE FROM placement_item WHERE run_id = ?", (run_id,))
            conn.execute(
                "INSERT OR REPLACE INTO placement_run VALUES (?, ?, ?, ?, ?)",
                (run_id, at, tax.version, params.selection.model_dump_json(), json.dumps(counts)),
            )
            conn.executemany(
                "INSERT INTO placement_item (run_id, doc_id, category, confidence, stage, decided,"
                " producer, candidates_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        run_id,
                        p.doc_id,
                        p.category,
                        p.confidence,
                        p.stage,
                        int(p.decided),
                        p.producer,
                        json.dumps(p.candidates),
                    )
                    for p in proposals
                ],
            )
        kb.history.append(
            "placement.suggested",
            actor=str(ctx.params.get("actor", "mcp")),
            summary=f"placement {run_id}: {counts['decided']} of {len(proposals)} documents decided",
            data={"run_id": run_id, "taxonomy_version": tax.version, "counts": dict(counts)},
        )
        return {"run_id": run_id, "taxonomy_version": tax.version, "counts": dict(counts)}

    return handler


RESUMABLE[KIND] = suggest_handler


@command(
    "placement.suggest",
    params=SuggestParams,
    result=SuggestStarted,
    read_only=False,
    task_capable=True,
)
def placement_suggest(ctx: CallContext, params: SuggestParams) -> SuggestStarted:
    """Propose a category for each document (rules, then neighbours). Returns a job id."""
    kb = _kb(ctx)
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    _taxonomy(kb, params.taxonomy_version)
    ctx.jobs.register(KIND, suggest_handler(ctx.engine))
    for other in ctx.jobs.jobs(kb.kb_id):
        if other["state"] in BUSY and other["kind"] in (KIND, "scan", "plan_apply"):
            raise TctError(
                ErrorCode.job_running,
                f"a {other['kind']} job is running (job {other['job_id']})",
                "Wait for it, or cancel it.",
                {"job_id": other["job_id"]},
            )
    wire = params.model_dump(mode="json")
    job = ctx.jobs.start(KIND, kb=kb.kb_id, params={"actor": ctx.actor, "placement": wire})
    return SuggestStarted(job_id=job.job_id)


def _run_row(kb: KnowledgeBase, run_id: str | None) -> dict[str, Any]:
    rows = kb.state.query(
        "SELECT * FROM placement_run WHERE ? IS NULL OR run_id = ? "
        "ORDER BY created_at DESC, run_id DESC LIMIT 1",
        (run_id, run_id),
    )
    if not rows:
        raise TctError(
            ErrorCode.invalid_argument,
            "there is no such placement run",
            "Run placement.suggest first.",
        )
    return dict(rows[0])


def _items(kb: KnowledgeBase, run_id: str) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in kb.state.query("SELECT * FROM placement_item WHERE run_id = ?", (run_id,))
    ]


@command("placement.page", params=PageParams, result=PageResult, read_only=True)
def placement_page(ctx: CallContext, params: PageParams) -> PageResult:
    """The proposals of a placement run, a page at a time."""
    kb = _kb(ctx)
    run = _run_row(kb, params.run_id)
    paths = placements.live_paths(kb)
    items = sorted(
        (
            item
            for item in _items(kb, run["run_id"])
            if item["doc_id"] in paths and not (params.undecided_only and item["decided"])
        ),
        key=lambda item: paths[item["doc_id"]],
    )
    rows = [
        Row(
            doc_id=item["doc_id"],
            path=paths[item["doc_id"]],
            category=item["category"],
            confidence=item["confidence"],
            stage=item["stage"],
            decided=bool(item["decided"]),
            candidates=[
                Candidate(category=c, confidence=s) for c, s in json.loads(item["candidates_json"])
            ],
        )
        for item in items[params.offset : params.offset + params.limit]
    ]
    return PageResult(
        run_id=run["run_id"],
        taxonomy_version=run["taxonomy_version"],
        counts=json.loads(run["counts_json"]),
        total=len(items),
        rows=rows,
    )


def plan_ops(kb: KnowledgeBase, tax: taxonomy.Taxonomy, items: list[dict[str, Any]]) -> list[Op]:
    """Folders to create, then a move and a category per decided document. A document already in
    its folder is not moved, and one already applied to its category is left alone."""
    paths = placements.live_paths(kb)
    folders = tax.paths()
    by_key = placements.folder_keys(tax)
    records = dict(kb.records.live("placement"))
    ops: list[Op] = []
    used: set[str] = set()
    for item in sorted(items, key=lambda i: paths.get(i["doc_id"], "")):
        doc_id, category = item["doc_id"], item["category"]
        if not item["decided"] or category not in folders or doc_id not in paths:
            continue
        if tax.physical and placements.location_of(paths[doc_id], by_key) != category:
            ops.append(Move(doc=doc_id, dest_dir=folders[category]))
            used.add(folders[category])
        record = records.get(doc_id) or {}
        if record.get("category") != category or placements.status_of(record) != "applied":
            ops.append(SetCategory(doc=doc_id, category=category))
    new = sorted(folder for folder in used if not (kb.root / folder).is_dir())
    return [*(Mkdir(path=folder) for folder in new), *ops]


@command("placement.plan", params=PlanParams, result=PlanInfo, read_only=False)
def placement_plan(ctx: CallContext, params: PlanParams) -> PlanInfo:
    """Draft the plan of a placement run: the decided documents only. Preview it to simulate."""
    kb = _kb(ctx)
    run = _run_row(kb, params.run_id)
    tax = taxonomy.get(kb.layout, run["taxonomy_version"])
    ops = plan_ops(kb, tax, _items(kb, run["run_id"]))
    if not ops:
        raise TctError(
            ErrorCode.invalid_argument,
            "nothing to do: every decided document is already in its place",
            "Look at the undecided documents (placement.page).",
        )
    if len(ops) > MAX_OPS_PER_PLAN:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{len(ops)} operations are too many for one plan (maximum {MAX_OPS_PER_PLAN})",
            "Place a part of the base: give a path_prefix to placement.suggest.",
        )
    now = to_iso(ctx.now())
    plan = Plan(
        plan_id=kb.new_id(),
        title=f"Place documents in the taxonomy, version {tax.version}",
        rationale=params.rationale,
        taxonomy_version=tax.version,
        placement_run=run["run_id"],
        created_at=now,
        created_by=ctx.actor,
        updated_at=now,
        ops=ops,
    )
    PlanStore(kb.layout).save(plan)
    return _info(plan)
