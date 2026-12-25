"""``kb.analyze`` and ``worklist.next``: prepare the model pass of an analysis, then serve it.

``kb.analyze`` is a job. It selects documents, runs the local stages (tier 0, per ``[routing]``),
leaves out what the egress policy would refuse the runtime, adds up the cost, checks the per-run
cap, and stores a *worklist* (``worklist`` and ``worklist_item`` tables). It never calls a language
model. The runtime then loops on ``worklist.next``: each batch names fragments to read with
``doc.text`` and fields to write with ``doc.set_metadata``. See ``telcontar.core.analysis.worklist``
for the rules (current at a depth, the read-once basis).

Choices: one job does the local stages too (it resumes at a document boundary: the checkpoint
holds the selected ids and the next position); an ``analyze`` job is exclusive per base and refuses
to start while a ``scan`` or ``plan_apply`` job runs; ``worklist.next`` re-checks every item against
the live base, so a scan that ran meanwhile cannot make it serve a changed document.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import budget
from telcontar.core.analysis import stages, worklist
from telcontar.core.analysis.worklist import DEFAULT_BATCH_TOKENS, Depth, Selection
from telcontar.core.clock import now_iso
from telcontar.core.commands import command
from telcontar.core.commands.job import RESUMABLE
from telcontar.core.context import EMBEDDED_JOB_CLIENT, CallContext
from telcontar.core.documents import ContentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction import scans
from telcontar.core.extraction.fragments import content_fragments
from telcontar.core.jobs import JobContext, JobHandler, JobState
from telcontar.core.profiles import load_profile
from telcontar.core.provenance import Basis, FieldSource, FieldValue
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety import egress
from telcontar.core.state.knowledge import SOURCE_LEVEL
from telcontar.core.state.status import LEVELS, is_live

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

KIND = "analyze"
BUSY = (JobState.queued, JobState.running)
SCHEMA_REF = "tct://kb/profile"
TAXONOMY_REF = "tct://kb/taxonomy"


class AnalyzeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    depth: Depth = Field(
        default="L2", description="L2: an excerpt of each document. L3: all of it."
    )
    selection: Selection = Field(default_factory=Selection)
    batch_tokens: int = Field(default=DEFAULT_BATCH_TOKENS, ge=1000, le=200_000)
    model: str | None = Field(
        default=None,
        description="The model id of the runtime: prices the estimate, names the producer",
    )
    embedded: bool = Field(
        default=False,
        description="The embedded runtime will serve it: the egress policy is asked for that "
        "runtime, and the estimate says what it will spend.",
    )


class AnalyzeStarted(BaseModel):
    """The preparation runs as a job: follow it with ``job.status``; its result is an AnalyzeResult."""

    job_id: str


class AnalyzeResult(BaseModel):
    worklist_id: str
    depth: str
    estimate: dict[str, Any]
    batches: int
    items: int
    counts: dict[str, int]
    """``current`` (nothing to do), ``blocked`` (the egress policy refuses the runtime), ``skipped``
    (every fragment was read twice already), ``failed`` (no text could be read), ``duplicate``
    (same content as an item of this worklist, whose fields it shares; absent when there is none,
    and never when placing: each copy gets its own category)."""
    local_cpu_minutes: float
    warnings: list[str]
    schema_ref: str = SCHEMA_REF


class WorkFragment(BaseModel):
    fragment_id: str
    locator: str
    tokens: int


class WorkItem(BaseModel):
    doc_id: str
    path: str
    content_id: str
    fragments: list[WorkFragment]
    fields: list[str]
    previous: dict[str, Any]
    """The values now stored for these fields (a stale or weaker one): improve on them."""


class WorklistBatch(BaseModel):
    worklist_id: str
    depth: str
    source: str
    """The ``source`` to give each written value: ``excerpt`` (L2) or ``fulltext`` (L3)."""
    producer: str
    """The ``producer`` to give each written value (the skill's name and version)."""
    schema_ref: str = SCHEMA_REF
    items: list[WorkItem]
    tokens: int
    remaining: int
    """Items not yet looked at. Call again until ``items`` is empty."""
    graph_step: str | None = None
    """At ``L3`` only: what to record in the graph after the fields of each item. The fields alone
    make a document ``L3``, and an ``L3`` document is not served again (G3 R-06)."""


GRAPH_STEP = (
    "After the fields of each item, record its knowledge (skill step 6.5): graph_query first, then "
    "graph_upsert for concepts, people, organisations, events and their relations, and ku_upsert "
    "for decisions, requirements, figures and other statements worth keeping; each with the "
    "fragment and an exact quote. Do it now: this document will not be served at L3 again."
)


class AnalyzeReply(BaseModel):
    """What the MCP tool ``analyze`` answers: a job to follow, or the next batch of a worklist."""

    job_id: str | None = None
    batch: WorklistBatch | None = None


class WorklistParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worklist_id: str


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


def _select(kb: KnowledgeBase, profile: Any, sel: Selection, latest: str | None) -> list[str]:
    wanted_docs = set(sel.docs or ())
    states = set(sel.state or ())
    undecided = _undecided(kb, sel.placement_run)
    chosen = []
    for row in kb.state.documents_with_state(latest):
        if not is_live(row) or row["trashed"]:
            continue
        if wanted_docs and row["doc_id"] not in wanted_docs and row["path"] not in wanted_docs:
            continue
        if states and row["state"] not in states:
            continue
        if sel.placement_run is not None and row["doc_id"] not in undecided:
            continue
        if sel.path_prefix is not None and not row["path"].startswith(sel.path_prefix):
            continue
        if sel.reproduce_by is not None or sel.stale:
            merged = worklist.rows_of(kb, row["doc_id"], row["content_id"])
            if sel.reproduce_by is not None and not worklist.reproduced_fields(
                merged, sel.reproduce_by
            ):
                continue
            if sel.stale and not worklist.has_stale(profile, merged, row["content_id"]):
                continue
        chosen.append(row["doc_id"])
    return chosen


def _undecided(kb: KnowledgeBase, run_id: str | None) -> set[str]:
    """The documents of a placement run that still have no sure category."""
    if run_id is None:
        return set()
    return {
        row["doc_id"]
        for row in kb.state.query(
            "SELECT doc_id FROM placement_item WHERE run_id = ? AND decided = 0", (run_id,)
        )
    }


def analyze_handler(engine: Engine) -> JobHandler:
    def handler(ctx: JobContext) -> dict[str, Any]:
        kb = engine.resolve_kb(ctx.kb)
        if not isinstance(kb, KnowledgeBase):
            raise TctError(ErrorCode.internal, "an open base has an unexpected type")
        if kb.read_only:
            raise TctError(
                ErrorCode.kb_read_only,
                f"the base at {kb.root} is open read-only",
                "Another process may hold it, or its files come from a newer version.",
            )
        params = AnalyzeParams.model_validate(ctx.params.get("analyze", {}))
        actor = str(ctx.params.get("actor", "mcp"))
        reader = f"mcp:{EMBEDDED_JOB_CLIENT}" if params.embedded else actor  # who gets the text
        profile = load_profile(kb.settings.profile, root=kb.root)
        local = stages.LocalStages(engine.home, engine.config)
        ocr_model = scans.model_files(engine.home, engine.config)
        worklist_id = f"wl-{ctx.job_id}"
        state: dict[str, Any] | None = ctx.resume_state
        if state is None:
            last = kb.history.last("scan")
            latest = last.data.get("scan_id") if last is not None else None
            docs = _select(
                kb, profile, params.selection, latest if isinstance(latest, str) else None
            )
            state = {
                "docs": docs,
                "i": 0,
                "seq": 0,
                "tokens": 0,
                "cpu_tokens": 0,
                "counts": dict.fromkeys(("current", "blocked", "skipped", "failed"), 0),
            }
            with ctx.write_lock():
                kb.history.append(
                    "analysis.started",
                    actor=actor,
                    summary=f"analysis {worklist_id}: {len(docs)} documents at {params.depth}",
                    data={
                        "worklist_id": worklist_id,
                        "depth": params.depth,
                        "documents": len(docs),
                    },
                )
            ctx.checkpoint(state, 0, len(docs))
        docs = state["docs"]
        for i in range(state["i"], len(docs)):
            ctx.raise_if_cancelled()
            _prepare(
                engine,
                kb,
                ctx,
                profile,
                local,
                ocr_model,
                params,
                reader,
                worklist_id,
                docs[i],
                state,
            )
            state["i"] = i + 1
            ctx.checkpoint(state, i + 1, len(docs))
        return _finish(engine, kb, ctx, local, params, worklist_id, state)

    return handler


def _prepare(
    engine: Engine,
    kb: KnowledgeBase,
    ctx: JobContext,
    profile: Any,
    local: stages.LocalStages,
    ocr_model: list[str] | None,
    params: AnalyzeParams,
    actor: str,
    worklist_id: str,
    doc_id: str,
    state: dict[str, Any],
) -> None:
    found_rows = kb.state.query("SELECT * FROM documents WHERE doc_id = ?", (doc_id,))
    if not found_rows or not is_live(dict(found_rows[0])) or found_rows[0]["trashed"]:
        return
    row, counts, sel = found_rows[0], state["counts"], params.selection
    content_id = row["content_id"]
    if sel.placement_run is None and kb.state.query(
        "SELECT 1 FROM worklist_item WHERE worklist_id = ? AND content_id = ?",
        (worklist_id, content_id),
    ):  # fields are shared by identical files: a second item would only overwrite the first
        # (a category is not: each copy is placed on its own)
        counts["duplicate"] = counts.get("duplicate", 0) + 1
        return
    scans.read_scans(
        kb,
        content_id,
        ctx.write_lock(),
        ocr_model,
        check=ctx.raise_if_cancelled,
        retry=sel.retry_failed,
    )
    fragmented = content_fragments(kb, content_id, ctx.write_lock(), retry=sel.retry_failed)
    if fragmented is None:
        counts["failed"] += 1
        return
    entries = []
    placing = sel.placement_run is not None
    if local.person_spans(kb, content_id, fragmented.text):
        tokens = sum(f.tokens for f in fragmented.fragments)
        state["cpu_tokens"] += tokens
        entries.append(
            budget.LedgerEntry(
                operation="analyze.entities", doc_id=doc_id, content_id=content_id,
                producer=local.producer(local.entities_route), model=local.entities_route.model,
                tokens=tokens,
            )
        )  # fmt: skip
    merged = worklist.rows_of(kb, doc_id, content_id)
    if (
        not placing
        and "type" in profile.doc.fields
        and local.runs_classifier
        and not _has_level(merged, "type", "L2")
    ):
        found = local.document_type(fragmented.text, profile.document_type_ids())
        if found is not None:
            _write_type(engine, kb, ctx, local, profile, content_id, found)
            tokens = sum(f.tokens for f in fragmented.fragments)
            state["cpu_tokens"] += tokens
            entries.append(
                budget.LedgerEntry(
                    operation="analyze.classify", doc_id=doc_id, content_id=content_id,
                    producer=local.producer(local.classify_route), model=local.classify_route.model,
                    tokens=tokens,
                )
            )  # fmt: skip
            merged = worklist.rows_of(kb, doc_id, content_id)
    budget.record(kb, ctx.write_lock(), entries)
    depth = _depth_key(params.depth, sel)
    if placing:
        wanted = ["category"]
    elif sel.reproduce_by is not None:
        wanted = worklist.reproduced_fields(merged, sel.reproduce_by)
    else:
        wanted = worklist.wanted_fields(profile, params.depth, merged, content_id)
    if not wanted:
        counts["current"] += 1
        return
    fragments = fragmented.fragments
    if params.depth == "L2":
        fragments = worklist.excerpt(fragments)
    if sel.reproduce_by is None:
        seen = worklist.offer_counts(kb, doc_id, depth, [f.text_hash for f in fragments])
        fragments = [f for f in fragments if seen.get(f.text_hash, 0) < worklist.MAX_OFFERS]
    if not fragments:
        counts["skipped"] += 1
        return
    _, decision, _ = egress.decide(actor, engine.config, kb, row, fragmented, fragments)
    if decision == "blocked":
        counts["blocked"] += 1
        return
    tokens = sum(f.tokens for f in fragments)
    pieces = [
        {"id": f.fragment_id, "locator": f.locator, "tokens": f.tokens, "hash": f.text_hash}
        for f in fragments
    ]
    with ctx.write_lock(), kb.state.transaction() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO worklist_item(worklist_id, seq, doc_id, content_id, "
            "fragments_json, tokens, fields_json, offers, status) VALUES (?, ?, ?, ?, ?, ?, ?, 0, "
            "'pending')",
            (worklist_id, state["seq"], doc_id, content_id, worklist.json_dumps(pieces), tokens,
             worklist.json_dumps(wanted)),
        )  # fmt: skip
    state["seq"] += 1
    state["tokens"] += tokens


def _depth_key(depth: str, sel: Selection) -> str:
    return depth.replace("L", "P") if sel.placement_run is not None else depth


def _has_level(merged: dict[str, Any], name: str, level: str) -> bool:
    row = merged.get(name)
    return row is not None and LEVELS.index(
        SOURCE_LEVEL[FieldSource(row["source"])]
    ) >= LEVELS.index(level)


def _write_type(
    engine: Engine,
    kb: KnowledgeBase,
    ctx: JobContext,
    local: stages.LocalStages,
    profile: Any,
    content_id: str,
    found: tuple[str, float],
) -> None:
    label, probability = found
    value = FieldValue(
        value=label,
        source=FieldSource.local_classifier,
        confidence=round(probability, 4),
        basis=Basis(content_id=content_id, profile_version=profile.field_version("type")),
        producer=local.producer(local.classify_route),
        at=now_iso(engine.clock),
    )
    with ctx.write_lock():
        ContentRepository(kb.records, clock=engine.clock).set_field(content_id, "type", value)
        kb.records.flush()
        kb.state.catch_up()


def _finish(
    engine: Engine,
    kb: KnowledgeBase,
    ctx: JobContext,
    local: stages.LocalStages,
    params: AnalyzeParams,
    worklist_id: str,
    state: dict[str, Any],
) -> dict[str, Any]:
    items = state["seq"]
    docs_per_s = _docs_per_s(local)
    cpu_minutes = round(state["cpu_tokens"] / 1000 / docs_per_s / 60, 2) if docs_per_s else 0.0
    cost = budget.estimate([state["tokens"]], items, params.model)
    estimate = {**cost.model_dump(), "local_cpu_minutes": cpu_minutes}
    if params.embedded:
        from telcontar.core.commands.runtime import (
            user_price,
        )  # it loads the engine: not for the MCP server

        depth, known = _depth_key(params.depth, params.selection), 0
        if items:
            from telcontar.agent import driver
            from telcontar.agent.client import EngineClient

            client, run_id = EngineClient(engine, driver.JOB_ACTOR), params.selection.placement_run
            sent = asyncio.run(driver.reference(client, kb.settings.kb_id, depth, run_id))
            known = len(sent) // 4
        tokens, price = budget.runtime_tokens(cost, depth, known), user_price(engine.config)
        out = cost.output_tokens
        estimate["runtime_tokens"] = tokens
        estimate["runtime_price_usd"] = (
            None if price is None else round(budget.cost(price, tokens - out, out), 4)
        )
    warnings = list(local.warnings)
    if local.runs_classifier:
        warnings.append(
            f"the type was classified by tier 0 ({local.classify_route.model}, opt-in); its accuracy "
            "is measured by `python -m benchmarks.run tier0`"
        )
    if budget.check_cap(kb, cost):
        warnings.append("this run is near the token cap of the base")
    result = AnalyzeResult(
        worklist_id=worklist_id,
        depth=params.depth,
        estimate=estimate,
        batches=math.ceil(state["tokens"] / params.batch_tokens) if items else 0,
        items=items,
        counts=state["counts"],
        local_cpu_minutes=cpu_minutes,
        warnings=warnings,
        schema_ref=SCHEMA_REF if params.selection.placement_run is None else TAXONOMY_REF,
    )
    with ctx.write_lock(), kb.state.transaction() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO worklist(worklist_id, created_at, depth, batch_tokens, model, "
            "selection_json, estimate_json, counts_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (worklist_id, now_iso(kb.clock), _depth_key(params.depth, params.selection), params.batch_tokens, params.model,
             params.selection.model_dump_json(), json.dumps(estimate), json.dumps(state["counts"])),
        )  # fmt: skip
        kb.history.append(
            "analysis.done",
            actor="tct",
            summary=f"analysis {worklist_id}: {items} items, {state['tokens']} tokens",
            data={"worklist_id": worklist_id, "items": items, "counts": state["counts"]},
        )
    return result.model_dump()


def _docs_per_s(local: stages.LocalStages) -> float:
    from telcontar.core.inference.manifest import load_manifest

    rates = [
        load_manifest()[r.model].docs_per_s
        for r in (local.entities_route, local.classify_route)
        if r.where == "local" and r.model
    ]
    return min(rates) if rates else 0.0


# Builds the handler of the ``analyze`` job kind. Tests replace it to inject a crash.
HANDLER_FACTORY: Callable[[Engine], JobHandler] = analyze_handler
RESUMABLE[KIND] = lambda engine: HANDLER_FACTORY(engine)


@command(
    "kb.analyze", params=AnalyzeParams, result=AnalyzeStarted, read_only=False, task_capable=True
)
def kb_analyze(ctx: CallContext, params: AnalyzeParams) -> AnalyzeStarted:
    """Prepare an analysis: local stages, cost estimate and cap check, then a worklist. Returns a job id."""
    kb = _kb(ctx)
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    ctx.jobs.register(KIND, HANDLER_FACTORY(ctx.engine))
    jobs = ctx.jobs.jobs(kb.kb_id)
    for other in jobs:
        if other["state"] in BUSY and other["kind"] in (
            KIND,
            "scan",
            "plan_apply",
            "runtime_serve",
        ):
            raise TctError(
                ErrorCode.job_running,
                f"a {other['kind']} job is running (job {other['job_id']})",
                "Wait for it, or cancel it.",
                {"job_id": other["job_id"]},
            )
    interrupted = sorted(
        j["job_id"] for j in jobs if j["kind"] == KIND and j["state"] == JobState.interrupted
    )
    asked = params.model_dump(mode="json")
    for job_id in interrupted:  # resume the one with the same settings; the others are replaced
        if ctx.jobs.get(job_id).params.get("analyze") == asked:
            return AnalyzeStarted(job_id=ctx.jobs.resume(job_id).job_id)
        ctx.jobs.fail(
            job_id,
            ErrorCode.invalid_argument,
            "replaced by an analysis with other settings",
            "Start the analysis again with the settings of the interrupted one to resume it.",
        )
    job = ctx.jobs.start(KIND, kb=kb.kb_id, params={"actor": ctx.actor, "analyze": asked})
    return AnalyzeStarted(job_id=job.job_id)


@command("worklist.next", params=WorklistParams, result=WorklistBatch, read_only=False)
def worklist_next(ctx: CallContext, params: WorklistParams) -> WorklistBatch:
    """The next batch of a worklist: fragments to read and fields to write. Empty items: all served."""
    kb = _kb(ctx)
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    profile = load_profile(kb.settings.profile, root=kb.root)
    with ctx.write_lock():
        found = kb.state.query(
            "SELECT * FROM worklist WHERE worklist_id = ?", (params.worklist_id,)
        )
        if not found:
            raise TctError(
                ErrorCode.invalid_argument,
                f"no worklist {params.worklist_id!r}",
                "Start one with analyze (without worklist_id) and use the worklist_id of its result.",
            )
        wl = found[0]
        sel = Selection.model_validate_json(wl["selection_json"])
        queue = kb.state.query(
            "SELECT * FROM worklist_item WHERE worklist_id = ? AND status IN "
            "('pending', 'offered', 'read') ORDER BY seq",
            (params.worklist_id,),
        )
        batch: list[tuple[Any, WorkItem]] = []
        marks: dict[int, str] = {}
        consumed: list[
            Any
        ] = []  # items whose fields were written: their fragments are read for good
        used = looked = 0
        undecided = _undecided(kb, sel.placement_run)
        for item in queue:
            doc = kb.state.query("SELECT * FROM documents WHERE doc_id = ?", (item["doc_id"],))
            if (
                not doc
                or not is_live(dict(doc[0]))
                or doc[0]["trashed"]
                or doc[0]["content_id"] != item["content_id"]
            ):
                marks[item["seq"]] = "gone"
                looked += 1
                continue
            merged = worklist.rows_of(kb, item["doc_id"], item["content_id"])
            fields = json.loads(item["fields_json"])
            if sel.placement_run is not None:
                wanted = fields if item["doc_id"] in undecided else []
            elif sel.reproduce_by is not None:
                wanted = [
                    n for n in fields if n not in merged or merged[n]["at"] <= wl["created_at"]
                ]
            else:
                wanted = worklist.wanted_fields(profile, wl["depth"], merged, item["content_id"])
            if not wanted:
                marks[item["seq"]] = "done"
                looked += 1
                consumed.append(item)
                continue
            if item["offers"] >= worklist.MAX_OFFERS:
                marks[item["seq"]] = "skipped"
                looked += 1
                continue
            if batch and used + item["tokens"] > wl["batch_tokens"]:
                break
            used += item["tokens"]
            looked += 1
            pieces = json.loads(item["fragments_json"])
            batch.append(
                (
                    item,
                    WorkItem(
                        doc_id=item["doc_id"],
                        path=doc[0]["path"],
                        content_id=item["content_id"],
                        fragments=[
                            WorkFragment(
                                fragment_id=p["id"], locator=p["locator"], tokens=p["tokens"]
                            )
                            for p in pieces
                        ],
                        fields=wanted,
                        previous={
                            n: json.loads(merged[n]["value_json"]) for n in wanted if n in merged
                        },
                    ),
                )
            )
        at = now_iso(ctx.engine.clock)
        with kb.state.transaction() as conn:
            conn.executemany(
                "UPDATE worklist_item SET status = ? WHERE worklist_id = ? AND seq = ?",
                [(status, params.worklist_id, seq) for seq, status in marks.items()],
            )
            for item in consumed:
                if not item["offers"]:
                    continue  # written elsewhere, never served here
                conn.executemany(
                    "INSERT INTO offer(doc_id, depth, text_hash, count, at) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(doc_id, depth, text_hash) DO UPDATE SET count = excluded.count",
                    [
                        (item["doc_id"], wl["depth"], p["hash"], worklist.MAX_OFFERS, at)
                        for p in json.loads(item["fragments_json"])
                    ],
                )
            for item, _ in batch:
                conn.execute(
                    "UPDATE worklist_item SET offers = offers + 1, status = 'offered' "
                    "WHERE worklist_id = ? AND seq = ?",
                    (params.worklist_id, item["seq"]),
                )
    if sel.placement_run is not None:  # what the model is given to place, for the ledger
        budget.record(
            kb,
            ctx.write_lock(),
            [
                budget.LedgerEntry(
                    operation="ventilate.llm",
                    doc_id=item["doc_id"],
                    content_id=item["content_id"],
                    producer=worklist.producer_hint(wl["model"]),
                    model=wl["model"],
                    tokens=item["tokens"],
                )
                for item, _ in batch
            ],
        )
    return WorklistBatch(
        worklist_id=params.worklist_id,
        depth=wl["depth"],
        source=worklist.SOURCE_OF_DEPTH[wl["depth"]],
        producer=worklist.producer_hint(wl["model"]),
        items=[work for _, work in batch],
        tokens=used,
        remaining=len(queue) - looked,
        graph_step=GRAPH_STEP if wl["depth"] == "L3" and batch else None,
        schema_ref=SCHEMA_REF if sel.placement_run is None else TAXONOMY_REF,
    )
