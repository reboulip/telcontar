"""``placement.suggest`` (a job), ``placement.page`` and ``placement.plan``: propose a category for
each document, show the proposals, and turn the sure ones into a plan."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Container, Iterator, Mapping
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import budget, calibration, placement, placements, taxonomy
from telcontar.core.analysis import stages
from telcontar.core.approval import effective_mode
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.job import RESUMABLE
from telcontar.core.commands.plan import PlanInfo, _info, _kb
from telcontar.core.conformance import CONFORMS, placement_label
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction.fragments import content_fragments
from telcontar.core.jobs import JobContext, JobHandler, JobState
from telcontar.core.plans.model import (
    MAX_OPS_PER_PLAN,
    Mkdir,
    Move,
    Op,
    Plan,
    PlanStore,
    Rename,
    SetCategory,
)
from telcontar.core.policy import approved_policy
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.knowledge import merged_field_rows

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

KIND = "placement"
CALIBRATION_SAMPLE = 200
FORM_LIMIT = 20
"""The most choices of the user one form shows, so the most it confirms."""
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
    calibrate: bool = Field(
        default=False,
        description="Instead of a run, measure from which confidence each stage can be trusted.",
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


class SetItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str
    category: str
    confidence: float = Field(default=0.5, ge=0, le=1, description="How sure you are.")
    evidence: list[placements.Evidence] = Field(default_factory=list, max_length=5)


class SetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    placements: list[SetItem] = Field(min_length=1, max_length=200)
    source: Literal["model", "human"] = "model"
    run_id: str | None = Field(default=None, description="The placement run being completed.")
    model: str | None = Field(default=None, description="The id of the model that placed them.")
    via: Literal["elicitation", "view"] | None = Field(
        default=None, description="Set by the MCP facade or a view. It is not a tool argument."
    )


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


def live_rows(kb: KnowledgeBase) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """The state row and the field rows of each live document that is not set aside."""
    last = kb.history.last("scan")
    latest = last.data.get("scan_id") if last is not None else None
    fields = kb.state.field_rows()
    for row in kb.state.documents_with_state(latest if isinstance(latest, str) else None):
        if row["missing_since"] or row["ignored"] or row["excluded"] or row["quarantined"]:
            continue
        if placements.archived(row["path"]):  # archived: nothing left to file or value
            continue
        yield (
            row,
            merged_field_rows(
                fields.get(("doc", row["doc_id"]), {}),
                fields.get(("content", row["content_id"]), {}),
            ),
        )


def documents(kb: KnowledgeBase) -> list[placement.Doc]:
    """The live documents the engine places: not the ones set aside."""
    out = []
    for row, merged in live_rows(kb):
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
    records = dict(kb.records.live("placement"))
    confirmed = {
        doc_id: data
        for doc_id, data in records.items()
        if placements.status_of(data) in placements.CONFIRMED and data.get("category") in known
    }
    floors = calibration.decides_from(kb, tax.version)
    seeds = {i: d["category"] for i, d in confirmed.items()}
    computed = {p.doc_id: p for p in placement.place(docs, tax, seeds, floors)}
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
            proposal = computed[doc.doc_id]
            record = records.get(doc.doc_id) or {}
            # What a model or the classifier said before is not asked again.
            if (
                not proposal.decided
                and record.get("category") in known
                and record.get("stage") in ("classifier", "llm")
            ):
                sure = float(record.get("confidence") or 0.0)
                proposal = placement.Proposal(
                    doc.doc_id,
                    record["category"],
                    sure,
                    record["stage"],
                    str(record.get("producer") or ""),
                    [(record["category"], sure)],
                    floor=floors[record["stage"]],
                )
            out.append(proposal)
    return out


def _tree(tax: taxonomy.Taxonomy) -> list[tuple[str, str, str | None]]:
    return [(c.id, c.name, c.parent) for c in tax.categories]


def _text(kb: KnowledgeBase, ctx: JobContext, content_id: str) -> tuple[str, int]:
    """The text of a content and its size in tokens (empty when it cannot be read)."""
    fragmented = content_fragments(kb, content_id, ctx.write_lock())
    if fragmented is None:
        return "", 0
    return fragmented.text, sum(f.tokens for f in fragmented.fragments)


def classify(
    engine: Engine,
    kb: KnowledgeBase,
    ctx: JobContext,
    tax: taxonomy.Taxonomy,
    local: stages.LocalStages,
    proposals: list[placement.Proposal],
) -> list[budget.LedgerEntry]:
    """Stage 3: the local classifier, for what rules and neighbours left undecided. Replaces the
    proposals it is surer of, and returns what it read, for the ledger."""
    if not local.runs_classifier:
        return []
    contents = {d.doc_id: d.content_id for d in documents(kb)}
    decides_from = calibration.decides_from(kb, tax.version)["classifier"]
    entries = []
    for i, proposal in enumerate(proposals):
        ctx.checkpoint(None, i, len(proposals))
        if proposal.decided:
            continue
        content_id = contents[proposal.doc_id]
        text, size = _text(kb, ctx, content_id)
        if not text:
            continue
        found = local.category_path(text, _tree(tax))
        entries.append(
            budget.LedgerEntry(
                operation="ventilate.classify",
                doc_id=proposal.doc_id,
                content_id=content_id,
                producer=local.producer(local.classify_route),
                model=local.classify_route.model,
                tokens=min(size, stages.CATEGORY_BUDGET),
            )
        )
        if found is None:
            continue
        category, sure = found[0], round(found[1], 4)
        guess = placement.Proposal(
            proposal.doc_id,
            category,
            sure,
            "classifier",
            local.producer(local.classify_route),
            [(category, sure), *(c for c in proposal.candidates if c[0] != category)],
            floor=decides_from,
        )
        if guess.decided or guess.confidence > proposal.confidence:
            proposals[i] = guess
    return entries


def calibrate(
    engine: Engine,
    kb: KnowledgeBase,
    ctx: JobContext,
    tax: taxonomy.Taxonomy,
    local: stages.LocalStages,
) -> dict[str, Any]:
    """Compare what each stage says with the placements the user validated."""
    known = {c.id for c in tax.categories}
    docs = documents(kb)
    records = dict(kb.records.live("placement"))
    confirmed = {
        i: r["category"]
        for i, r in records.items()
        if placements.status_of(r) in placements.CONFIRMED and r.get("category") in known
    }
    truth = {  # chosen by the user, before or after a plan filed it
        i: c
        for i, c in confirmed.items()
        if records[i].get("status") == "validated" or records[i].get("stage") == "human"
    }
    samples: dict[str, list[tuple[float, bool]]] = {stage: [] for stage in calibration.STAGES}
    classified = 0
    for i, doc in enumerate(docs):
        ctx.checkpoint(None, i, len(docs))
        if doc.doc_id not in truth:
            continue
        guesses = [("rules", placement.match_rules(doc, tax))]
        if len(samples["neighbours"]) < CALIBRATION_SAMPLE:  # leave-one-out rebuilds the index
            others = {k: v for k, v in confirmed.items() if k != doc.doc_id}
            guesses.append(("neighbours", placement.Neighbours(docs, others).propose(doc)))
        for stage, found in guesses:
            if found is not None and found.category:
                samples[stage].append((found.confidence, found.category == truth[doc.doc_id]))
        if local.runs_classifier and classified < CALIBRATION_SAMPLE:
            text, _ = _text(kb, ctx, doc.content_id)
            guess = local.category_path(text, _tree(tax)) if text else None
            classified += 1
            if guess is not None:
                samples["classifier"].append((round(guess[1], 4), guess[0] == truth[doc.doc_id]))
    said = {  # the last answer of the model about each document, from the runs of this version
        row["doc_id"]: (row["category"], row["confidence"])
        for row in kb.state.query(
            "SELECT i.doc_id, i.category, i.confidence FROM placement_item i "
            "JOIN placement_run r ON r.run_id = i.run_id "
            "WHERE i.stage = 'llm' AND r.taxonomy_version = ? ORDER BY r.created_at, r.run_id",
            (tax.version,),
        )
    }
    samples["llm"] = [
        (sure, category == truth[doc_id])
        for doc_id, (category, sure) in said.items()
        if doc_id in truth
    ]
    result = {
        "thresholds": {s: calibration.threshold(v) for s, v in samples.items()},
        "decisions": {s: len(v) for s, v in samples.items()},
        "validated": len(truth),
    }
    with ctx.write_lock():
        at = to_iso(engine.clock())
        calibration.save(kb, tax.version, {**result, "at": at})
        kb.history.append(
            "placement.calibrated",
            actor=str(ctx.params.get("actor", "mcp")),
            summary=f"calibration of taxonomy v{tax.version} on {len(truth)} validated documents",
            data={"taxonomy_version": tax.version, **result},
        )
    return result


def suggest_handler(engine: Engine) -> JobHandler:
    def handler(ctx: JobContext) -> dict[str, Any]:
        kb = engine.resolve_kb(ctx.kb)
        if not isinstance(kb, KnowledgeBase):
            raise TctError(ErrorCode.internal, "an open base has an unexpected type")
        if kb.read_only:
            raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
        params = SuggestParams.model_validate(ctx.params.get("placement", {}))
        tax = _taxonomy(kb, params.taxonomy_version)
        local = stages.LocalStages(engine.home, engine.config)
        if params.calibrate:
            found = calibrate(engine, kb, ctx, tax, local)
            return {"taxonomy_version": tax.version, "calibration": found}
        # shortcut: a resumed job starts over, the classifier too; keep its progress if a run
        # of the local model on a large base gets interrupted often
        ctx.raise_if_cancelled()
        proposals = propose(kb, tax, params.selection)
        entries = classify(engine, kb, ctx, tax, local, proposals)
        budget.record(kb, ctx.write_lock(), entries)
        counts = Counter((p.stage or "none") if p.decided else "undecided" for p in proposals)
        counts.update(documents=len(proposals), decided=sum(p.decided for p in proposals))
        if entries:
            counts["classify_tokens"] = sum(e.tokens for e in entries)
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


@command("placement.calibrate", params=SuggestParams, result=SuggestStarted, read_only=False)
def placement_calibrate(ctx: CallContext, params: SuggestParams) -> SuggestStarted:
    """Measure, on the validated placements, from which confidence each stage can be trusted."""
    return placement_suggest(ctx, params.model_copy(update={"calibrate": True}))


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
    paths = placements.filed_paths(kb)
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


def sure_filing(
    ctx: CallContext, kb: KnowledgeBase, version: int, run_id: str
) -> Callable[[str, str], bool] | None:
    """Whether a filing runs without a person (ADR-40: the unsure ones wait for the user, not in
    the plan). ``None``: no filing rules in force, the stages of the run decide."""
    in_force = approved_policy(kb) if effective_mode(ctx.config, kb) == "policy" else None
    if in_force is None or in_force.taxonomy_version != version:
        return None
    return lambda doc_id, category: (
        placement_label(kb, in_force, run_id, doc_id, category) == CONFORMS
    )


def plan_ops(
    kb: KnowledgeBase,
    tax: taxonomy.Taxonomy,
    items: list[dict[str, Any]],
    sure: Callable[[str, str], bool] | None = None,
    names: Mapping[str, str] | None = None,
    arrived: Container[str] = (),
) -> tuple[list[Op], int, int]:
    """Folders to create, then a move and a category per decided document. A document already in
    its folder is not moved, and one already applied to its category is left alone. When ``names``
    has a new name for it, a document takes it if it is filed here, is not filed yet, or is in
    ``arrived`` (``tct rename`` does the others).

    A plan holds at most ``MAX_OPS_PER_PLAN`` operations: the documents that do not fit are
    counted, and the next plan, after this one is applied, takes them. With ``sure``, a document
    whose filing it rejects is left out and counted as unsure."""
    paths = placements.filed_paths(kb)
    folders = placements.folders_on_disk(kb, tax)
    by_key = placements.folder_keys(tax)
    records = dict(kb.records.live("placement"))
    ops: list[Op] = []
    used: set[str] = set()
    remaining = unsure = 0
    for item in sorted(items, key=lambda i: paths.get(i["doc_id"], "")):
        doc_id, category, decided = item["doc_id"], item["category"], item["decided"]
        record = records.get(doc_id) or {}
        if record.get("status") == "validated":  # the user's answer beats the run's guess
            category, decided = record.get("category"), True
        if doc_id not in paths:
            continue
        applied = bool(record) and placements.status_of(record) == "applied"
        mine: list[Op] = []
        dest: str | None = None  # its new folder, when it moves
        if decided and category in folders:
            if tax.physical and placements.location_of(paths[doc_id], by_key) != category:
                dest = folders[category]
                mine.append(Move(doc=doc_id, dest_dir=dest))
            if record.get("category") != category or not applied:
                mine.append(SetCategory(doc=doc_id, category=category))
            if mine and sure is not None and not sure(doc_id, category):
                unsure += 1
                mine, dest = [], None
        if names and doc_id in names and (mine or not applied or doc_id in arrived):
            mine.append(Rename(doc=doc_id, new_name=names[doc_id]))
        if not mine:  # already filed there: nothing to run, nothing to ask
            continue
        folder_ops = len(used if dest is None else used | {dest})  # at most one mkdir each
        if len(ops) + len(mine) + folder_ops > MAX_OPS_PER_PLAN:
            remaining += 1
            continue
        ops += mine
        if dest is not None:
            used.add(dest)
    new = sorted(folder for folder in used if not (kb.root / folder).is_dir())
    return [*(Mkdir(path=folder) for folder in new), *ops], remaining, unsure


class PlacementPlan(PlanInfo):
    remaining: int = 0
    """Documents left for the next plan, made after this one is applied."""
    unsure: int = 0
    """Decided documents left out because their placement is below the policy threshold (``policy``
    mode, a policy in force): a person files them (placement.page, the review view)."""


@command("placement.plan", params=PlanParams, result=PlacementPlan, read_only=False)
def placement_plan(ctx: CallContext, params: PlanParams) -> PlacementPlan:
    """Draft the plan of a placement run: the decided documents only. Preview it to simulate."""
    kb = _kb(ctx)
    run = _run_row(kb, params.run_id)
    tax = taxonomy.get(kb.layout, run["taxonomy_version"])
    sure = sure_filing(ctx, kb, tax.version, run["run_id"])
    names: dict[str, str] = {}
    arrived: set[str] = set()
    in_force = approved_policy(kb)
    if in_force is not None and in_force.naming is not None:
        from telcontar.core.commands.naming import survey  # it imports this module

        found = survey(kb, in_force)
        names = {doc: new.name for doc, new in zip(found.doc_ids, found.names, strict=True)}
        since = in_force.approved_at or ""
        rows = kb.state.query("SELECT doc_id FROM documents WHERE first_seen_at > ?", (since,))
        arrived = {row["doc_id"] for row in rows}
    ops, remaining, unsure = plan_ops(kb, tax, _items(kb, run["run_id"]), sure, names, arrived)
    if not ops:
        if unsure:
            raise TctError(
                ErrorCode.invalid_argument,
                f"nothing is sure enough to run: {unsure} decided documents are below the policy"
                " threshold",
                "Let the user file them (placement_review, or Reviews in the app), then plan again.",
                {"reason": "nothing_to_do", "unsure": unsure},
            )
        raise TctError(
            ErrorCode.invalid_argument,
            "nothing to do: every decided document is already in its place",
            "Look at the undecided documents (placement.page).",
            {"reason": "nothing_to_do"},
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
    return PlacementPlan(**_info(plan).model_dump(), remaining=remaining, unsure=unsure)


@command("placement.set", params=SetParams, result=placements.Saved, read_only=False)
def placement_set(ctx: CallContext, params: SetParams) -> placements.Saved:
    """Record placements: a model's proposals (never over a confirmed one), or the user's own
    choices (a person, a form, a view, or the chat relayed by the model), which count as
    validated."""
    kb = _kb(ctx)
    human = params.source == "human"
    if params.via == "elicitation" and len(params.placements) > FORM_LIMIT:
        raise TctError(
            ErrorCode.invalid_argument,
            f"a form confirms at most {FORM_LIMIT} placements",
            "Send fewer, or let the user decide in the review view.",
        )
    who = ctx.person_or_chat("placement", params.via) if human else None
    run = _run_row(kb, params.run_id) if params.run_id else None
    tax = _taxonomy(kb, run["taxonomy_version"] if run else None)
    producer = (
        ("chat" if who == "chat" else "human")
        if human
        else f"{params.model or 'runtime'} / tct-ventilate@1"
    )
    items = [
        placements.Placement(
            doc=item.doc,
            category=item.category,
            confidence=1.0 if human else item.confidence,
            stage="human" if human else "llm",
            producer=producer,
            status="validated" if human else "proposed",
            evidence=item.evidence,
        )
        for item in params.placements
    ]
    saved = placements.save_placements(
        kb, tax, items, by=ctx.actor, at=to_iso(ctx.now()), person=human
    )
    if run and not human:  # the run keeps what the model said: the calibration measures it
        dropped = {d.doc.upper() for d in saved.dropped}
        decides_from = calibration.decides_from(kb, tax.version)["llm"]
        with kb.state.transaction() as conn:
            conn.executemany(
                "UPDATE placement_item SET category = ?, confidence = ?, stage = 'llm', "
                "decided = ?, producer = ?, candidates_json = ? WHERE run_id = ? AND doc_id = ?",
                [
                    (
                        item.category,
                        item.confidence,
                        int(item.confidence >= decides_from),
                        producer,
                        json.dumps([[item.category, item.confidence]]),
                        run["run_id"],
                        item.doc.upper(),
                    )
                    for item in items
                    if item.doc.upper() not in dropped
                ],
            )
    return saved
