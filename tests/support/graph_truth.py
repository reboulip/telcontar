"""Fill a base's knowledge graph from the ground truth of a synthetic corpus (sirh).

This stands in for a model that read every document perfectly: it sends the world model and every
knowledge unit through the product's own commands (``graph.upsert``, ``ku.upsert``), so the records,
the projection and the graph engines are the real ones. What it does *not* do is guess: every
statement comes from ``ground_truth.json.gz``.

Not copied from the POC-1 spike: its synthetic fill (extra concepts, minor persons, random edges).
The graph here is the ground truth only, so it is smaller than the POC-1 graph (documented in the
benchmark report).
"""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from telcontar.core.client import InProcessClient

ACTOR = "mcp:truth"
PROV = {"source": "fulltext", "producer": "truth / graph_truth@1", "confidence": 0.9}
BATCH = 50  # ku.upsert takes at most 50 units per call (graph.upsert 500)


def load(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        data: dict[str, Any] = json.load(stream)
    return data


@dataclass
class Truth:
    gt: dict[str, Any]
    docs: dict[str, dict[str, Any]] = field(default_factory=dict)
    """``{path: doc.list item}``."""
    nodes: dict[str, str] = field(default_factory=dict)
    """``{ground-truth id: product id}`` of concepts, people and organisations."""
    kus: dict[str, str] = field(default_factory=dict)
    """``{ground-truth ku id: product ku id}``."""
    unmapped: list[str] = field(default_factory=list)
    """Fragments of the truth that did not exist in the product (must stay empty)."""

    def fragment(self, ref: str) -> str:
        """``<path>#<locator>`` of the truth as a product fragment id ``<content id>#<locator>``."""
        path, locator = ref.split("#", 1)
        return f"{self.docs[path]['content_id']}#{locator}"

    def doc_id(self, path: str) -> str:
        return str(self.docs[path]["doc_id"])


async def _call(client: InProcessClient, method: str, kb: str, **params: Any) -> dict[str, Any]:
    return dict(await client.engine.call(method, {"kb": kb, **params}, actor=ACTOR))


async def _batches(
    client: InProcessClient, method: str, kb: str, key: str, items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Send ``items`` in batches; return the per-item outcomes in input order."""
    out: list[dict[str, Any]] = []
    for start in range(0, len(items), BATCH):
        result = await _call(client, method, kb, **{key: items[start : start + BATCH]})
        out += result[key]
    return out


async def read_documents(client: InProcessClient, kb: str, paths: set[str], truth: Truth) -> None:
    """List the documents, then read each wanted one once so its fragments exist."""
    cursor = None
    while True:
        page = await client.call("doc.list", {"kb": kb, "cursor": cursor, "limit": 500})
        truth.docs.update({item["path"]: item for item in page["items"]})
        cursor = page.get("next_cursor")
        if cursor is None:
            break
    for path in sorted(paths):
        item = truth.docs.get(path)
        if item is None:
            truth.unmapped.append(path)
            continue
        await client.call("doc.text", {"kb": kb, "doc": item["doc_id"]})


def needed_paths(gt: dict[str, Any]) -> set[str]:
    refs = [ku["fragment"] for ku in gt["knowledge_units"]]
    for question in gt["questions"]:
        refs += question["sources"] + question["superseded_sources"]
    return {ref.split("#", 1)[0] for ref in refs}


def _nodes(gt: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    world = gt["world"]
    items: list[tuple[str, dict[str, Any]]] = []
    for c in world["concepts"]:
        aliases = [a for a in [c.get("label_en"), *c.get("alt_labels", [])] if a]
        items.append((c["id"], {"type": "concept", "label": c["label"], "aliases": aliases,
                                "definition": c.get("definition"), **PROV}))  # fmt: skip
    for wp in world["work_packages"]:
        items.append((wp["id"], {"type": "concept", "label": wp["label"], **PROV}))
    for p in world["people"]:
        aliases = [v for v in p["variants"] if v != p["name"]]
        items.append((p["id"], {"type": "person", "label": p["name"], "aliases": aliases, **PROV}))
    for o in world["organisations"]:
        aliases = [v for v in o["variants"] if v != o["name"]]
        items.append((o["id"], {"type": "organisation", "label": o["name"], "aliases": aliases,
                                **PROV}))  # fmt: skip
    return items


async def populate(
    client: InProcessClient, kb: str, gt: dict[str, Any], *, contradictions: bool = True
) -> Truth:
    """Write the whole truth into the graph. The base must be scanned. Without
    ``contradictions`` the planted clashes are left for a journey to find."""
    truth = Truth(gt)
    await read_documents(client, kb, needed_paths(gt), truth)
    world = gt["world"]

    nodes = _nodes(gt)
    outcomes = await _batches(client, "graph.upsert", kb, "nodes", [n for _, n in nodes])
    for (gt_id, _), outcome in zip(nodes, outcomes, strict=True):
        truth.nodes[gt_id] = outcome["id"]

    relations: list[dict[str, Any]] = []

    def relate(kind: str, src: str, dst: str, **extra: Any) -> None:
        relations.append({"type": kind, "from": src, "to": dst, **PROV, **extra})

    for c in world["concepts"]:
        if c.get("broader"):
            relate("BROADER", truth.nodes[c["id"]], truth.nodes[c["broader"]])
    for r in world["relations"]:
        if r["kind"] in ("MEMBER_OF", "LEADS", "SUPPLIES"):
            relate(r["kind"], truth.nodes[r["from"]], truth.nodes[r["to"]],
                   valid_from=r.get("valid_from"), valid_to=r.get("valid_to"))  # fmt: skip
    for wp in world["work_packages"]:
        relate("LEADS", truth.nodes[wp["lead"]], truth.nodes[wp["id"]])
        relate("SUPPLIES", truth.nodes[wp["supplier"]], truth.nodes[wp["id"]])
    for rel in gt["relations"]:  # document families: newer -> older
        if rel["kind"] in ("supersedes", "version_of") and rel["from"] in truth.docs:
            relate(rel["kind"].upper(), truth.doc_id(rel["from"]), truth.doc_id(rel["to"]))
    await _batches(client, "graph.upsert", kb, "relations", relations)

    units = []
    for ku in gt["knowledge_units"]:
        units.append({
            "type": ku["type"], "statement": ku["statement"], "date": ku["date"],
            "fragment": truth.fragment(ku["fragment"]), "source": "fulltext",
            "producer": PROV["producer"], "confidence": 0.9,
            "about": [truth.nodes[c] for c in ku["about"]],
        })  # fmt: skip
    made = await _batches(client, "ku.upsert", kb, "units", units)
    for ku, outcome in zip(gt["knowledge_units"], made, strict=True):
        truth.kus[ku["id"]] = outcome["id"]

    decided = [
        {"type": "DECIDED_BY", "from": truth.kus[ku["id"]], "to": truth.nodes[person], **PROV}
        for ku in gt["knowledge_units"]
        for person in ku["decided_by"]
    ]
    await _batches(client, "graph.upsert", kb, "relations", decided)

    replacements = [  # a unit that replaces another: the ``:new`` of a pair names the ``:old``
        {**units[i], "id": truth.kus[ku["id"]], "replaces": truth.kus[ku["id"][:-3] + "old"]}
        for i, ku in enumerate(gt["knowledge_units"])
        if ku["id"].startswith("ku:q") and ku["id"].endswith(":new")
        and ku["id"][:-3] + "old" in truth.kus
    ]  # fmt: skip
    await _batches(client, "ku.upsert", kb, "units", replacements)

    clashes = [
        {"ku_a": truth.kus[c["ku_a"]], "ku_b": truth.kus[c["ku_b"]], "why": "Scripted clash.",
         "confidence": 0.8, "producer": PROV["producer"]}
        for c in (gt["contradictions"] if contradictions else [])
    ]  # fmt: skip
    for start in range(0, len(clashes), 20):  # at most 20 contradictions per call
        await _call(client, "ku.upsert", kb, contradictions=clashes[start : start + 20])
    return truth
