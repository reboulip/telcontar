"""``graph.query`` and ``graph.upsert``: read the knowledge graph with bounded Cypher, and write
concepts, people, organisations, events and relations into it.

A write goes to the records first (``.tct/records/graph/``), then the open graph follows it
(``GraphStore.apply``). A read is checked by the allow-list parser (``core/graph/cypher.py``) and,
on an engine that can classify, by ``EXPLAIN``. Nothing here imports a graph engine.

Trust: a model may propose. Writing a value as ``human``, or setting ``validated`` or ``rejected``,
raises trust: the user does it, or the MCP facade after the user answered a form, or a model
relaying what the user just said in the chat (``chat``, Gate G4, AL10;
``CallContext.person_or_chat``). A node a person validated is not changed by a model alone.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.cypher import check, refuse
from telcontar.core.graph.fold import fold
from telcontar.core.graph.lifecycle import (
    merge_needs_person,
    unmerge_needs_person,
)
from telcontar.core.graph.ontology import REL_TYPES, allowed
from telcontar.core.graph.projection import Lookup
from telcontar.core.graph.render import to_mermaid, to_path_list
from telcontar.core.graph.resolution import candidates
from telcontar.core.ids import new_ulid
from telcontar.core.profiles import load_profile
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers
from telcontar.core.safety.egress import text_withheld

Via = Literal["elicitation"]
STRING_CUT = 1000
QUERY_TIMEOUT = 2.0
MAX_ITEMS = 500
REJECTED_BY_PERSON = ("user", "elicitation", "view", "chat")
"""Who may have rejected a relation for it to stay rejected against a model's upsert."""
_PARAM_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_DATE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")

# Properties that hold text taken from documents: a runtime that may not read documents does not
# get them in a node or relation object. (A query that returns one as a plain value is not caught:
# a documented known limit.)
_FREE_TEXT = {
    "Document": {"name"},
    "KnowledgeUnit": {"name", "detail"},
    "Concept": {"detail"},
    "Event": {"name"},  # a migrated 1.x event takes its name from a sentence of the document
    "Bundle": {"name", "detail"},
}


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


# -- graph.query -----------------------------------------------------------------------------------


class GraphQueryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cypher: str = Field(
        min_length=1,
        max_length=4000,
        description="One read-only Cypher statement (MATCH, OPTIONAL MATCH, WITH, UNWIND, RETURN). "
        "Every variable-length pattern needs an upper bound of at most 4.",
    )
    params: dict[str, JsonValue] = Field(
        default_factory=dict, max_length=50, description="Values for $name in the statement."
    )
    limit: int = Field(default=200, ge=1, le=200, description="Rows to return (at most 200).")
    view: Literal["paths", "mermaid"] | None = Field(
        default=None,
        description="Also return the subgraph as text: `paths` (one line per path) or `mermaid`.",
    )


class GraphNode(BaseModel):
    id: str
    label: str
    properties: dict[str, JsonValue]


class GraphRelation(BaseModel):
    id: str
    type: str
    src: str
    dst: str
    properties: dict[str, JsonValue]


class GraphPath(BaseModel):
    nodes: list[str]
    relations: list[str]


class Subgraph(BaseModel):
    nodes: list[GraphNode]
    relations: list[GraphRelation]


class GraphQueryResult(BaseModel):
    engine: str
    columns: list[str]
    rows: list[list[JsonValue]]
    truncated: bool
    subgraph: Subgraph
    paths: list[GraphPath]
    view_text: str | None = None
    """The subgraph as plain text when `view` was asked. Names come from documents: data."""


def _clean(value: Any) -> JsonValue:
    """A property or cell value that is safe to hand to a model: strings lose forged document
    delimiters and are cut; anything that is not plain JSON becomes text."""
    if isinstance(value, str):
        text = neutralise_markers(value)
        return text if len(text) <= STRING_CUT else text[: STRING_CUT - 1] + "…"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _clean(item) for key, item in value.items()}
    return _clean(str(value))


class _Collector:
    """Turns the engine's plain values into JSON cells and gathers the traversed subgraph."""

    def __init__(self, withheld: bool) -> None:
        self.withheld = withheld
        self.nodes: dict[str, GraphNode] = {}
        self.relations: dict[str, GraphRelation] = {}
        self.paths: list[GraphPath] = []

    def node(self, raw: dict[str, Any]) -> GraphNode:
        label = str(raw["label"])
        hidden = _FREE_TEXT.get(label, set()) if self.withheld else set()
        props = {
            key: _clean(value)
            for key, value in raw["properties"].items()
            if value is not None and key not in hidden
        }
        found = GraphNode(id=str(props.get("id", "")), label=label, properties=props)
        self.nodes.setdefault(f"{label}:{found.id}", found)
        return found

    def relation(self, raw: dict[str, Any]) -> GraphRelation:
        props = {
            key: _clean(value)
            for key, value in raw["properties"].items()
            if value is not None and not (self.withheld and key == "evidence")
        }
        found = GraphRelation(
            id=str(props.get("id", "")),
            type=str(raw["label"]),
            src=str(props.get("src", "")),
            dst=str(props.get("dst", "")),
            properties=props,
        )
        self.relations.setdefault(found.id, found)
        return found

    def cell(self, value: Any) -> JsonValue:
        if isinstance(value, dict):
            kind = value.get("_type")
            if kind == "node":
                return self.node(value).model_dump(mode="json")
            if kind == "relationship":
                return self.relation(value).model_dump(mode="json")
            if kind == "path":
                nodes = [self.node(n) for n in value["nodes"]]
                relations = [self.relation(r) for r in value["relationships"]]
                path = GraphPath(nodes=[n.id for n in nodes], relations=[r.id for r in relations])
                self.paths.append(path)
                return path.model_dump(mode="json")
            return {str(k): self.cell(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.cell(item) for item in value]
        return _clean(value)


def _check_params(params: dict[str, JsonValue]) -> None:
    bad = [name for name in params if not _PARAM_NAME.match(name)]
    if bad:
        raise TctError(
            ErrorCode.invalid_argument,
            f"parameter names must be plain words, not {bad[0]!r}",
            "Use $name in the statement and {name: value} in params.",
        )


@command("graph.query", params=GraphQueryParams, result=GraphQueryResult, read_only=True)
def graph_query(ctx: CallContext, params: GraphQueryParams) -> GraphQueryResult:
    """Run one read-only Cypher statement on the knowledge graph. Rows, the traversed subgraph and paths."""
    kb = _kb(ctx)
    _check_params(params.params)
    checked = check(params.cypher, limit=params.limit)
    store = kb.graph  # kb_read_only on a read-only base: the graph belongs to the writer
    try:
        kind = store.explain(
            checked.text
        )  # None: the engine cannot classify, the parser stands alone
        if kind is not None and kind != "r":
            raise refuse(
                "not_read_only",
                "the engine says this statement is not a plain read",
                "Rewrite it as a read.",
            )
        columns, rows = store.run(
            checked.text, dict(params.params), limit=params.limit + 1, timeout=QUERY_TIMEOUT
        )
    except TctError:
        raise
    except Exception as exc:
        message = " ".join(str(exc).split())[:300]
        timed_out = "timeout" in message.lower() or "interrupt" in message.lower()
        raise refuse(
            "timeout" if timed_out else "syntax",
            f"the engine stopped the statement: {message}",
            "Narrow the match: a statement may run for 2 seconds."
            if timed_out
            else "Fix the statement.",
        ) from exc
    collector = _Collector(text_withheld(ctx, kb))
    shown = [[collector.cell(cell) for cell in row] for row in rows[: params.limit]]
    view_text = _view(params.view, collector) if params.view else None
    return GraphQueryResult(
        engine=store.engine,
        columns=columns,
        rows=shown,
        truncated=len(rows) > params.limit,
        subgraph=Subgraph(
            nodes=list(collector.nodes.values()), relations=list(collector.relations.values())
        ),
        paths=collector.paths,
        view_text=view_text,
    )


def _view(view: str, collector: _Collector) -> str:
    nodes = [(n.id, n.label, str(n.properties.get("name") or "")) for n in collector.nodes.values()]
    relations = [(r.src, r.type, r.dst) for r in collector.relations.values()]
    if view == "mermaid":
        return to_mermaid(nodes, relations)
    kind = {r.id: r.type for r in collector.relations.values()}
    paths = [(p.nodes, [kind.get(rid, "") for rid in p.relations]) for p in collector.paths]
    return to_path_list(nodes, relations, paths)


# -- graph.upsert ----------------------------------------------------------------------------------

NodeType = Literal["concept", "person", "organisation", "event"]
Status = Literal["proposed", "validated", "rejected"]
Source = Literal["excerpt", "fulltext", "local_classifier", "local_llm", "human"]
_KIND = {"concept": "concept", "person": "entity", "organisation": "entity", "event": "event"}
_LABEL = {
    "concept": "Concept",
    "person": "Person",
    "organisation": "Organisation",
    "event": "Event",
}


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fragment: str = Field(max_length=200, description="A fragment you read: `sha256:...#page=1`.")
    quote: str = Field(max_length=1000, description="The words that back it.")


class _Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status = Field(
        default="proposed", description="`validated` and `rejected` are for the user."
    )
    source: Source = Field(description="How you know it. `human` is for the user.")
    producer: str | None = Field(default=None, max_length=200, description="The model and skill.")
    confidence: float | None = Field(default=None, ge=0, le=1, description="0 to 1; 0.6 if absent.")
    evidence: list[EvidenceItem] = Field(default_factory=list, max_length=10)


class NodeItem(_Provenance):
    type: NodeType
    id: str | None = Field(
        default=None,
        max_length=200,
        description="Update this node. Without it, a node with the "
        "same folded label is updated, or a new one is made.",
    )
    label: str | None = Field(
        default=None,
        min_length=1,
        max_length=300,
        description="The concept's preferred label, the person's or organisation's name, the event's label.",
    )
    aliases: list[str] = Field(default_factory=list, max_length=20)
    definition: str | None = Field(default=None, max_length=2000, description="Concepts only.")
    concept_type: str | None = Field(default=None, max_length=100, description="Concepts only.")
    org_kind: str | None = Field(default=None, max_length=100, description="Organisations only.")
    event_kind: str | None = Field(default=None, max_length=100, description="Events only.")
    date: str | None = Field(default=None, description="Events only: YYYY, YYYY-MM or YYYY-MM-DD.")
    merge_into: str | None = Field(
        default=None,
        max_length=200,
        description="Merge this node (give its id) into another node of the same type: its names "
        "become aliases of the other. A merge below confidence 0.8, or over a node the user "
        "validated, is for the user.",
    )
    merge_confidence: float | None = Field(
        default=None, ge=0, le=1, description="How sure you are of the merge; 0.6 if absent."
    )
    unmerge: bool = Field(
        default=False, description="Undo the merge of this node (give its id). It becomes proposed."
    )


class RelationItem(_Provenance):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: str = Field(max_length=40, description="One of: " + ", ".join(REL_TYPES))
    from_: str = Field(
        alias="from", max_length=200, description="Id of the source node or document."
    )
    to: str = Field(max_length=200, description="Id of the target node or document.")
    role: str | None = Field(default=None, max_length=100)
    valid_from: str | None = Field(default=None, description="YYYY, YYYY-MM or YYYY-MM-DD.")
    valid_to: str | None = Field(
        default=None, description="Set it to end the relation; it is never deleted."
    )


class GraphUpsertParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[NodeItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    relations: list[RelationItem] = Field(default_factory=list, max_length=MAX_ITEMS)
    reason: str = Field(default="", max_length=500, description="Why, kept in the history.")
    via: Via | None = Field(
        default=None, description="Set by the MCP facade, not by a tool caller."
    )


class Similar(BaseModel):
    id: str
    name: str
    score: int
    rule: str


class NodeOutcome(BaseModel):
    id: str
    type: str
    created: bool
    changed: bool
    similar: list[Similar] = Field(default_factory=list)
    """Known people or organisations this one may be (names only; you decide, then merge)."""


class RelationOutcome(BaseModel):
    id: str
    created: bool
    changed: bool


class GraphUpsertResult(BaseModel):
    nodes: list[NodeOutcome]
    relations: list[RelationOutcome]


def raises_trust(item: _Provenance) -> bool:
    return item.source == "human" or item.status in ("validated", "rejected")


def _needs_person(kb: KnowledgeBase, item: NodeItem | RelationItem) -> bool:
    """Trust is raised by the item's own words, or by a merge or unmerge that only a person may do."""
    if raises_trust(item):
        return True
    if not isinstance(item, NodeItem) or not item.id:
        return False
    loser = kb.records.get(_KIND[item.type], item.id) or {}
    if item.unmerge:
        return unmerge_needs_person(loser)
    if item.merge_into:
        target = kb.records.get(_KIND[item.type], item.merge_into) or {}
        return merge_needs_person(loser, target, _merge_confidence(item))
    return False


def _merge_confidence(item: NodeItem) -> float:
    return item.merge_confidence if item.merge_confidence is not None else 0.6


class _Index:
    """Live node records by folded label, built once per call (a scan; fine below ~10^5 nodes)."""

    def __init__(self, kb: KnowledgeBase) -> None:
        self._kb = kb
        self._by_key: dict[tuple[str, str, str], str] | None = None

    @staticmethod
    def key(node_type: str, label: str, date: str | None) -> tuple[str, str, str]:
        return (node_type, fold(label), (date or "") if node_type == "event" else "")

    def remember(self, node_type: str, label: str, date: str | None, record_id: str) -> None:
        if self._by_key is not None:
            self._by_key.setdefault(self.key(node_type, label, date), record_id)

    def find(self, node_type: str, label: str, date: str | None) -> str | None:
        if self._by_key is None:
            self._by_key = {}
            for kind, name_key in (
                ("concept", "pref_label"),
                ("entity", "name"),
                ("event", "label"),
            ):
                for record_id, data in self._kb.records.live(kind):
                    if data.get("status") == "merged":
                        continue
                    text = data.get(name_key) or data.get("sentence") or ""
                    found = (
                        "concept"
                        if kind == "concept"
                        else (str(data.get("kind")) if kind == "entity" else "event")
                    )
                    self._by_key.setdefault(self.key(found, str(text), data.get("date")), record_id)
        return self._by_key.get(self.key(node_type, label, date))


def _node_record(
    item: NodeItem, existing: dict[str, Any] | None, *, keep_label: bool
) -> dict[str, Any]:
    """The record this item writes: the existing data with the fields the item set laid over it.
    A node found by its label keeps the spelling it has (the new one only differs in case)."""
    data = dict(existing or {})
    alias_key: str | None = None
    if item.type == "concept":
        fields = {
            "pref_label": item.label,
            "definition": item.definition,
            "concept_type": item.concept_type,
        }
        alias_key = "alt_labels"
    elif item.type == "event":
        fields = {"label": item.label, "kind": item.event_kind, "date": item.date}
    else:
        fields = {"name": item.label, "org_kind": item.org_kind}
        alias_key = "aliases"
        data["kind"] = item.type
    for key, value in fields.items():
        if value is not None and not (keep_label and key in ("pref_label", "name", "label")):
            data[key] = value
    if alias_key and ("aliases" in item.model_fields_set or existing is None):
        data[alias_key] = list(item.aliases)
    return data


def _problems_node(
    kb: KnowledgeBase, item: NodeItem, where: str, concept_types: list[str]
) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []

    def bad(message: str) -> None:
        problems.append({"item": where, "message": message})

    if item.concept_type and item.concept_type not in concept_types:
        allowed_types = ", ".join(concept_types) or "none (the profile defines no concept types)"
        bad(f"unknown concept_type {item.concept_type!r}; the profile allows: {allowed_types}")
    if item.merge_into or item.unmerge:
        problems += _problems_merge(kb, item, where)

    if item.type != "concept" and (item.definition or item.concept_type):
        bad("definition and concept_type are for concepts only")
    if item.type != "organisation" and item.org_kind:
        bad("org_kind is for organisations only")
    if item.type != "event" and (item.event_kind or item.date):
        bad("event_kind and date are for events only")
    if item.date and not _DATE.match(item.date):
        bad("date must be YYYY, YYYY-MM or YYYY-MM-DD")
    if item.id is None and not item.label:
        bad("a new node needs a label")
    if item.id is not None:
        found = kb.records.get(_KIND[item.type], item.id)
        if found is None or (
            item.type in ("person", "organisation") and found.get("kind") != item.type
        ):
            bad(f"no {item.type} has the id {item.id}")
    for evidence in item.evidence:
        if kb.records.get("fragment", evidence.fragment) is None:
            bad(f"unknown fragment {evidence.fragment}: read it with doc_text first")
    return problems


def _problems_merge(kb: KnowledgeBase, item: NodeItem, where: str) -> list[dict[str, str]]:
    def bad(message: str) -> list[dict[str, str]]:
        return [{"item": where, "message": message}]

    kind = _KIND[item.type]
    if item.type == "event":
        return bad("events cannot be merged")
    if item.merge_into and item.unmerge:
        return bad("merge_into and unmerge cannot go together")
    loser = kb.records.get(kind, item.id) if item.id else None
    if loser is None:
        return bad("a merge or unmerge needs the id of an existing node")
    if item.unmerge:
        return [] if loser.get("merged_into") else bad(f"{item.id} is not merged")
    target = kb.records.get(kind, str(item.merge_into))
    if target is None or (item.type != "concept" and target.get("kind") != item.type):
        return bad(f"no {item.type} has the id {item.merge_into}")
    if item.merge_into == item.id:
        return bad("a node cannot be merged into itself")
    if loser.get("merged_into") == item.merge_into:
        return []  # the same merge again: nothing changes
    if loser.get("merged_into"):
        return bad(f"{item.id} is already merged into {loser['merged_into']}: unmerge it first")
    if target.get("merged_into"):
        return bad(f"{item.merge_into} is itself merged into {target['merged_into']}: use that id")
    return []


def _problems_relation(
    kb: KnowledgeBase, lookup: Lookup, item: RelationItem, where: str
) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []

    def bad(message: str) -> None:
        problems.append({"item": where, "message": message})

    if item.type not in REL_TYPES:
        bad(f"unknown relation type {item.type!r}; use one of {', '.join(REL_TYPES)}")
        return problems
    labels = []
    for end in (item.from_, item.to):
        label = None if end.startswith("sha256:") and "#" not in end else lookup.label(end)
        if label is None or label in ("Folder", "Bundle"):  # a bundle has its own write
            bad(
                f"{end} is not a node, document or fragment of this base (use a document id, not a content id)"
            )
        labels.append(label)
    if None not in labels and not allowed(item.type, str(labels[0]), str(labels[1])):
        bad(f"{item.type} cannot join {labels[0]} to {labels[1]}")
    for stamp in (item.valid_from, item.valid_to):
        if stamp and not _DATE.match(stamp):
            bad("valid_from and valid_to must be YYYY, YYYY-MM or YYYY-MM-DD")
    for evidence in item.evidence:
        if kb.records.get("fragment", evidence.fragment) is None:
            bad(f"unknown fragment {evidence.fragment}: read it with doc_text first")
    return problems


def write_relation(
    kb: KnowledgeBase,
    ctx: CallContext,
    relation: RelationItem,
    via: str,
    now: str,
    changes: list[tuple[str, str]],
) -> RelationOutcome:
    """Write one checked relation; what a person validated or rejected is only changed by a
    person."""
    record_id = f"{relation.type}|{relation.role or ''}|{relation.from_}|{relation.to}"
    existing = kb.records.get("relation", record_id)
    data = dict(existing or {})
    data.update({"type": relation.type, "from": relation.from_, "to": relation.to})
    for key, value in (("role", relation.role), ("valid_from", relation.valid_from),
                       ("valid_to", relation.valid_to)):  # fmt: skip
        if value is not None:
            data[key] = value
    _stamp(data, relation, ctx, via, existing)
    protected = (
        existing is not None
        and (
            existing.get("status") == "validated"
            or (
                existing.get("status") == "rejected"
                and existing.get("status_by") in REJECTED_BY_PERSON
            )
        )
        and not (
            ctx.human
            or via in ("elicitation", "view")
            or (via == "chat" and raises_trust(relation))
        )
    )
    changed = False
    if not protected:
        data["at"] = now
        changed = _without_at(data) != _without_at(existing)
        if changed:
            kb.records.upsert("relation", record_id, data)
            changes.append(("relation", record_id))
    return RelationOutcome(id=record_id, created=existing is None, changed=changed)


def _stamp(
    data: dict[str, Any],
    item: _Provenance,
    ctx: CallContext,
    via: str,
    existing: dict[str, Any] | None,
) -> None:
    """Provenance and trust fields, written over the record."""
    given = item.model_fields_set
    human = item.source == "human"
    data["source"] = item.source
    data["producer"] = item.producer or ctx.actor
    data["confidence"] = (
        item.confidence
        if item.confidence is not None
        else 1.0
        if human
        else (existing or {}).get("confidence", 0.6)
    )
    if item.evidence:
        data["evidence"] = [e.model_dump() for e in item.evidence]
    if "status" in given or existing is None:
        data["status"] = item.status
        data["status_by"] = via if item.status != "proposed" or human else ctx.actor


def _merge_fields(data: dict[str, Any], node: NodeItem, who: str) -> None:
    """A merge keeps the loser's own record and points it at the target; relations are never
    rewritten (the graph follows `merged_into`). An unmerge gives back a proposed node."""
    if node.unmerge:
        for key in ("merged_into", "merge_confidence", "merged_by"):
            data.pop(key, None)
        data.update(status="proposed", status_by=who)
    else:
        data.update(
            merged_into=node.merge_into,
            merge_confidence=_merge_confidence(node),
            merged_by=who,
            status="merged",
            status_by=who,
        )


def _similar(kb: KnowledgeBase, node_type: str, own_id: str, label: str) -> list[Similar]:
    pool = [
        (record_id, str(data.get("name") or ""), list(data.get("aliases") or []))
        for record_id, data in kb.records.live("entity")
        if data.get("kind") == node_type and not data.get("merged_into") and record_id != own_id
    ]
    return [
        Similar(id=c.id, name=c.name, score=c.score, rule=c.rule) for c in candidates(label, pool)
    ]


def _without_at(data: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if data is None else {k: v for k, v in data.items() if k != "at"}


@command("graph.upsert", params=GraphUpsertParams, result=GraphUpsertResult, read_only=False)
def graph_upsert(ctx: CallContext, params: GraphUpsertParams) -> GraphUpsertResult:
    """Write concepts, people, organisations, events and relations, with their source, confidence and evidence."""
    kb = _kb(ctx)
    if not params.nodes and not params.relations:
        raise TctError(ErrorCode.invalid_argument, "send at least one node or relation",
                       "Fill nodes or relations.")  # fmt: skip
    if len(params.nodes) + len(params.relations) > MAX_ITEMS:
        raise TctError(ErrorCode.invalid_argument, f"send at most {MAX_ITEMS} items per call",
                       "Split the call.")  # fmt: skip
    lookup = Lookup(kb.records)
    concept_types = load_profile(kb.settings.profile, root=kb.root).doc.domain_concept_types
    errors: list[dict[str, str]] = []
    for number, node in enumerate(params.nodes):
        errors += _problems_node(kb, node, f"nodes[{number}]", concept_types)
    for number, relation in enumerate(params.relations):
        errors += _problems_relation(kb, lookup, relation, f"relations[{number}]")
    if errors:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{len(errors)} problem(s) found; nothing was written",
            "Fix the items listed in data.errors and send them again.",
            {"errors": errors[:20]},
        )
    items: list[NodeItem | RelationItem] = [*params.nodes, *params.relations]
    via = "user"
    # Items that need a person; a chat relay may change a protected node only for these.
    needs_person = {id(item) for item in items if _needs_person(kb, item)}
    person = bool(needs_person)
    if person:
        via = ctx.person_or_chat(
            "writing a validated, rejected or human value, or a merge only a person may do",
            params.via,
        )
    who = via if person else ("user" if ctx.human else ctx.actor)  # status_by / merged_by
    now = to_iso(ctx.now())
    index = _Index(kb)
    nodes_out: list[NodeOutcome] = []
    relations_out: list[RelationOutcome] = []
    changes: list[tuple[str, str]] = []
    merges: list[dict[str, Any]] = []
    with ctx.write_lock():
        with kb.records.batch():
            for node in params.nodes:
                kind = _KIND[node.type]
                record_id = node.id or (
                    index.find(node.type, node.label or "", node.date) or new_ulid()
                )
                existing = kb.records.get(kind, record_id)
                data = _node_record(
                    node, existing, keep_label=node.id is None and existing is not None
                )
                if existing is None:
                    index.find(node.type, node.label or "", node.date)  # builds the index once
                    index.remember(node.type, node.label or "", node.date, record_id)
                if node.merge_into or node.unmerge:
                    _merge_fields(data, node, who)
                    merges.append(
                        {
                            "kind": kind,
                            "id": record_id,
                            "into": None if node.unmerge else node.merge_into,
                            "confidence": None if node.unmerge else _merge_confidence(node),
                            "via": who,
                        }
                    )
                else:
                    _stamp(data, node, ctx, via, existing)
                protected = (
                    existing is not None
                    and existing.get("status") == "validated"
                    and not (
                        ctx.human
                        or via == "elicitation"
                        or (via == "chat" and id(node) in needs_person)
                    )
                )
                if protected:
                    changed = False
                else:
                    data["at"] = now
                    changed = _without_at(data) != _without_at(existing)
                    if changed:
                        kb.records.upsert(kind, record_id, data)
                        changes.append((kind, record_id))
                nodes_out.append(
                    NodeOutcome(
                        id=record_id, type=node.type, created=existing is None, changed=changed
                    )
                )
            for relation in params.relations:
                relations_out.append(write_relation(kb, ctx, relation, via, now, changes))
        for outcome, node in zip(nodes_out, params.nodes, strict=True):
            if (
                node.type in ("person", "organisation")
                and node.label
                and not (node.merge_into or node.unmerge)
            ):
                outcome.similar = _similar(kb, node.type, outcome.id, node.label)
        if changes:
            kb.records.flush()
            kb.graph.apply(changes)  # never opens or rebuilds the graph: the next read does
            if any(m["into"] is None for m in merges):
                kb.graph.invalidate()  # an unmerge is not seen by the in-place apply
            kb.history.append(
                "graph.upsert",
                actor=ctx.actor,
                summary=f"{sum(o.changed for o in nodes_out)} node(s) and "
                f"{sum(o.changed for o in relations_out)} relation(s) written",
                data={
                    "nodes": [o.id for o in nodes_out if o.changed],
                    "relations": [o.id for o in relations_out if o.changed],
                    "reason": params.reason,
                    "via": via if person else None,  # who answered, when trust was raised
                },
            )
            for merge in merges:
                kb.history.append(
                    "graph.merge",
                    actor=ctx.actor,
                    summary=f"{merge['id']} {'merged into ' + merge['into'] if merge['into'] else 'unmerged'}",
                    data={**merge, "reason": params.reason},
                )
    return GraphUpsertResult(nodes=nodes_out, relations=relations_out)
