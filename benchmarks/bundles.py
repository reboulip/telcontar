"""``uv run python -m benchmarks.run bundles``: are the copies and versions of a synthetic corpus
found and related (ROADMAP AK6, UC-BUN)?

The candidates are the product's (``bundle.candidates``). The model is **scripted from the ground
truth with a 10 % error rate**: it only relates two documents the candidates put together, misses
one true relation in ten and invents as many between unrelated candidates. Relations are compared
pair by pair: ``duplicate`` (exact and near copies) and ``version`` (newer, older), through whole
chains. ``complements``, ``contradicts`` and reused fragments are left out.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import tempfile
from collections.abc import Iterable
from itertools import combinations
from pathlib import Path
from typing import Any

from benchmarks.corpusgen.cache import copy_tree, ensure_corpus
from telcontar.core.client import InProcessClient
from telcontar.core.home import TctHome

ACTOR = "mcp:model"
MODEL_ERROR = 0.1
Pair = tuple[str, str, str]  # (kind, a, b): copies unordered, versions newer then older


def _copy(a: str, b: str) -> Pair:
    return ("duplicate", *sorted((a, b)))  # type: ignore[return-value]


def pairs_of(relations: Iterable[tuple[str, str, str]]) -> set[Pair]:
    """``(relation type, from, to)`` as comparable pairs, version chains closed."""
    out: set[Pair] = set()
    older: dict[str, set[str]] = {}
    for kind, a, b in relations:
        if kind in ("duplicate_of", "near_duplicate_of"):
            out.add(_copy(a, b))
        elif kind in ("supersedes", "version_of"):
            older.setdefault(a, set()).add(b)
    for newer in older:
        seen, waiting = set(), list(older[newer])
        while waiting:
            doc = waiting.pop()
            if doc not in seen and doc != newer:
                seen.add(doc)
                waiting += older.get(doc, ())
        out |= {("version", newer, doc) for doc in seen}
    return out


def measure(found: set[Pair], truth: set[Pair]) -> dict[str, float]:
    right = len(found & truth)
    precision, recall = right / max(1, len(found)), right / max(1, len(truth))
    f1 = 2 * precision * recall / (precision + recall) if right else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}


async def candidates(client: InProcessClient, kb: str) -> list[dict[str, Any]]:
    started = await client.call("bundle.candidates", {"kb": kb})
    status = await client.job_wait(started["job_id"], 1800)
    if status["state"] != "succeeded":
        raise RuntimeError(f"bundle.candidates: {status['error']}")
    run_id = status["result"]["run_id"]
    groups: list[dict[str, Any]] = []
    while True:
        wire = {"kb": kb, "run_id": run_id, "offset": len(groups), "limit": 500}
        page = await client.call("bundle.page", wire)
        groups += page["groups"]
        if len(groups) >= page["total"] or not page["groups"]:
            return groups


def _components(links: Iterable[tuple[str, str]]) -> list[list[str]]:
    near: dict[str, set[str]] = {}
    for a, b in links:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    out, seen = [], set()
    for start in sorted(near):
        if start in seen:
            continue
        group, waiting = [], [start]
        seen.add(start)
        while waiting:
            node = waiting.pop()
            group.append(node)
            for other in near[node] - seen:
                seen.add(other)
                waiting.append(other)
        out.append(sorted(group))
    return out


async def scenario(
    client: InProcessClient,
    kb: str,
    truth: dict[str, Any],
    kus: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Bundle a scanned base of a corpus and compare the relations with the truth. ``kus`` maps
    the truth's unit ids to the base's: the planted contradictions are then declared when the
    candidates put the two units side by side."""
    relations = [(r["kind"], r["from"], r["to"]) for r in truth["relations"]]
    wanted = [r for r in relations if r[0] in ("duplicate_of", "near_duplicate_of", "supersedes")]
    groups = await candidates(client, kb)
    doc_ids: dict[str, str] = {}
    shown: set[tuple[str, str]] = set()
    exact: set[tuple[str, str]] = set()
    compared: set[frozenset[str]] = set()
    for group in groups:
        paths = {d["doc_id"]: d["path"] for d in group["docs"]}
        doc_ids.update({path: doc_id for doc_id, path in paths.items()})
        shown |= set(combinations(sorted(paths.values()), 2))
        for pair in group["pairs"]:
            if pair["exact"]:
                exact.add(tuple(sorted((paths[pair["a"]], paths[pair["b"]]))))  # type: ignore[arg-type]
            compared |= {frozenset(units) for units in pair["kus"]}

    def together(a: str, b: str) -> bool:
        return tuple(sorted((a, b))) in shown

    said = []
    for kind, a, b in wanted:
        if together(a, b) and random.Random(f"bundles|{a}|{b}").random() >= MODEL_ERROR:
            said.append((kind, a, b))
    related = {tuple(sorted((a, b))) for _, a, b in relations}
    unrelated = sorted(shown - related)
    invented = random.Random("bundles|invented").sample(
        unrelated, min(len(unrelated), round(len(wanted) * MODEL_ERROR))
    )
    said += [("near_duplicate_of", a, b) for a, b in invented]

    types = {
        "duplicate_of": "DUPLICATE_OF",
        "near_duplicate_of": "DUPLICATE_OF",
        "supersedes": "SUPERSEDES",
    }
    for members in _components((a, b) for _, a, b in said):
        links = [(kind, a, b) for kind, a, b in said if a in members]
        older = {b for kind, _, b in links if kind == "supersedes"}
        copies = {a for kind, a, _ in links if kind != "supersedes"}
        lead = next(
            (p for p in members if p not in older and p not in copies),
            next(p for p in members if p not in older),
        )
        roles = {
            path: "canonical" if path == lead
            else "superseded" if path in older
            else "duplicate" if path in copies
            else "complementary"
            for path in members
        }  # fmt: skip
        wire = {
            "kb": kb,
            "subject": Path(lead).stem[:300],
            "members": [{"doc": doc_ids[p], "role": roles[p]} for p in members[:100]],
            "relations": [
                {"type": types[kind], "from": doc_ids[a], "to": doc_ids[b]}
                for kind, a, b in links
                if not (kind == "supersedes" and b == lead)
            ],
            "producer": "scripted / bundles@1",
        }
        await client.engine.call("bundle.upsert", wire, actor=ACTOR)

    clashes: list[dict[str, Any]] = []
    if kus:
        clashes = [
            {"ku_a": kus[c["ku_a"]], "ku_b": kus[c["ku_b"]], "why": "Scripted clash.",
             "confidence": 0.8, "producer": "scripted / bundles@1"}
            for c in truth["contradictions"]
            if frozenset((kus[c["ku_a"]], kus[c["ku_b"]])) in compared
        ]  # fmt: skip
        for start in range(0, len(clashes), 20):  # ku.upsert takes 20 at a time
            wire = {"kb": kb, "contradictions": clashes[start : start + 20]}
            await client.engine.call("ku.upsert", wire, actor=ACTOR)

    path_of = {doc_id: path for path, doc_id in doc_ids.items()}
    records = client.engine.resolve_kb(kb).records
    found = pairs_of(
        (d["type"].lower(), path_of[d["from"]], path_of[d["to"]])
        for _, d in records.live("relation")
        if d["producer"].startswith("scripted / bundles")
    )
    true_exact = {tuple(sorted((a, b))) for kind, a, b in relations if kind == "duplicate_of"}
    return {
        "groups": len(groups),
        "exact_duplicates": len(true_exact),
        "exact_found": len(true_exact & exact),
        "contradictions": len(truth["contradictions"]) if kus else 0,
        "contradictions_shown": len(clashes),
        **measure(found, pairs_of(relations)),
        "model": f"scripted, {MODEL_ERROR:.0%} error",
    }


async def _run(corpus: str, size: str) -> dict[str, Any]:
    from tests.support.graph_truth import populate  # stands for a model that read everything

    with tempfile.TemporaryDirectory(prefix="tct-bundles-") as tmp:
        root = Path(tmp) / "base"
        truth = copy_tree(ensure_corpus(corpus, size), root)
        async with InProcessClient(TctHome(Path(tmp) / "home")) as client:
            made = {"path": str(root), "profile": truth["profile"]}
            kb = (await client.call("kb.init", made))["kb_id"]
            await client.open_kb(root)
            started = await client.call("kb.scan", {"kb": kb})
            await client.job_wait(started["job_id"], 1800)
            read = await populate(client, kb, truth, contradictions=False)
            report = await scenario(client, kb, truth, read.kus)
    return {"corpus": f"{corpus}-{size}", **report}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run bundles", description=__doc__)
    parser.add_argument("--corpus", default="sirh", choices=["sirh", "household"])
    parser.add_argument("--size", default="M", choices=["S", "M"])
    args = parser.parse_args(argv)
    print(json.dumps(asyncio.run(_run(args.corpus, args.size)), indent=2))
    return 0
