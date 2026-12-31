"""``graph.subgraph``: the part of the graph an answer used, for the subgraph view (AL4), and
``graph.names``: where a person can start to browse it (BL56, proof of concept).

The seed names the nodes an answer cited; the view shows them and their direct neighbours. The
seed travels in a view link and a token, so it is short: base64url JSON of at most 50 ids. An id may
be the ``file://`` address of a document of the base, as ``doc.text`` gives it.
"""

from __future__ import annotations

import base64
import binascii
import json
from pathlib import Path
from urllib.request import url2pathname

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import NoParams, command
from telcontar.core.commands.graph import (
    QUERY_TIMEOUT,
    GraphNode,
    GraphRelation,
    _Collector,
    _kb,
)
from telcontar.core.commands.doc import find_row
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.cypher import check, refuse
from telcontar.core.graph.lifecycle import effective_aliases, merged_into_root
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line
from telcontar.core.safety.egress import text_withheld

MAX_IDS, MAX_ID, MAX_SEED, LIMIT = 50, 2000, 8192, 200
# Both engines read these two shapes. The second keeps a cited node that has no relation.
AROUND = "MATCH (a)-[r]-(b) WHERE a.id IN $ids RETURN a, r, b"
ALONE = "MATCH (a) WHERE a.id IN $ids RETURN a"


def _bad(message: str) -> TctError:
    return TctError(
        ErrorCode.invalid_argument, message, f"Show at most {MAX_IDS} ids of graph nodes."
    )


def seed_of(ids: list[str]) -> str:
    """The seed of these node ids (duplicates dropped, order kept)."""
    kept = list(dict.fromkeys(ids))
    if not kept or len(kept) > MAX_IDS or any(not i or len(i) > MAX_ID for i in kept):
        raise _bad(f"a subgraph shows 1 to {MAX_IDS} ids of at most {MAX_ID} characters")
    seed = base64.urlsafe_b64encode(json.dumps(kept, separators=(",", ":")).encode()).decode()
    if len(seed) > MAX_SEED:
        raise _bad("these ids are too long to show together")
    return seed.rstrip("=")


def ids_of(seed: str) -> list[str]:
    try:
        found = json.loads(base64.urlsafe_b64decode(seed + "=" * (-len(seed) % 4)))
    except (binascii.Error, ValueError) as exc:
        raise _bad("this subgraph seed is damaged") from exc
    if not isinstance(found, list) or not all(isinstance(i, str) for i in found):
        raise _bad("this subgraph seed is damaged")
    seed_of(found)  # the same limits as when it was made
    return found


def _doc_id(kb: KnowledgeBase, address: str) -> str:
    """The document at a ``file://`` address, looked up in the records of the base only."""
    path = Path(url2pathname(address.removeprefix("file:")))
    rel = path.relative_to(kb.root).as_posix() if path.is_relative_to(kb.root) else address
    return str(find_row(kb, rel)[0]["doc_id"])


class SubgraphParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: str = Field(min_length=1, max_length=MAX_SEED)


class SubgraphResult(BaseModel):
    seed: str
    engine: str
    seeds: list[str]
    """The ids the answer cited."""
    nodes: list[GraphNode]
    relations: list[GraphRelation]
    truncated: bool


@command("graph.subgraph", params=SubgraphParams, result=SubgraphResult, read_only=True)
def graph_subgraph(ctx: CallContext, params: SubgraphParams) -> SubgraphResult:
    """The cited nodes and their direct neighbours, read-only."""
    kb = _kb(ctx)
    ids = [_doc_id(kb, i) if i.startswith("file://") else i for i in ids_of(params.seed)]
    store = kb.graph
    collector = _Collector(text_withheld(ctx, kb))
    truncated = False
    for cypher, limit in ((AROUND, LIMIT), (ALONE, MAX_IDS)):
        checked = check(cypher, limit=limit)
        try:
            _, rows = store.run(checked.text, {"ids": ids}, limit=limit + 1, timeout=QUERY_TIMEOUT)
        except Exception as exc:
            message = " ".join(str(exc).split())[:300]
            raise refuse("timeout", f"the engine stopped the subgraph: {message}", "") from exc
        truncated |= len(rows) > limit
        for row in rows[:limit]:
            for cell in row:
                collector.cell(cell)
    return SubgraphResult(
        seed=params.seed,
        engine=store.engine,
        seeds=ids,
        nodes=list(collector.nodes.values()),
        relations=list(collector.relations.values()),
        truncated=truncated,
    )


NAMED = {"person": "Person", "organisation": "Organisation"}
MAX_NAMES = 5000


class GraphName(BaseModel):
    seed: str
    """What opens it in ``graph.subgraph``."""
    label: str
    name: str
    aliases: list[str]


class GraphNames(BaseModel):
    names: list[GraphName]
    truncated: bool


@command("graph.names", params=NoParams, result=GraphNames, read_only=True)
def graph_names(ctx: CallContext, params: NoParams) -> GraphNames:
    """The concepts, people and organisations of the graph, proposed ones too, in the order of names."""
    records = _kb(ctx).records
    found = []
    for kind in ("concept", "entity"):
        children = merged_into_root(records, kind)
        for record_id, data in records.live(kind):
            label = "Concept" if kind == "concept" else NAMED.get(str(data.get("kind")))
            name = data.get("pref_label" if kind == "concept" else "name")
            if data.get("merged_into") or data.get("status") == "rejected" or not (label and name):
                continue
            aliases = effective_aliases(records, kind, record_id, children)[:20]
            found.append(
                GraphName(
                    seed=seed_of([record_id]),
                    label=label,
                    name=_shown(name),
                    aliases=[_shown(alias) for alias in aliases],
                )
            )
    found.sort(key=lambda n: (n.name.casefold(), n.seed))
    return GraphNames(names=found[:MAX_NAMES], truncated=len(found) > MAX_NAMES)


def _shown(name: object) -> str:
    return one_line(neutralise_markers(str(name)), 200)
