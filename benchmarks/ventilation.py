"""``uv run python -m benchmarks.run ventilation``: how well documents are filed, on a synthetic
corpus whose categories are known (ROADMAP AJ7, UC-VEN).

The scenario: a taxonomy (the corpus's categories, with folder rules read from a sample), 30 % of
the documents placed by the user, calibration, then the four stages on the other 70 %. The model
and, by default, the local classifier are **scripted from the ground truth with a fixed error
rate** (10 % and 30 %): the numbers measure the engine around them, not their quality.
``--tier0`` runs the real local classifier instead (``tct models pull`` first).

Limit, by design: the synthetic folders follow the categories closely (about 9 documents in 10
share the category of most of their folder), so rules and neighbours do better here than on a
real, older tree.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import random
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from glob import escape
from pathlib import Path
from posixpath import dirname
from typing import Any

from benchmarks.corpusgen.cache import copy_tree, ensure_corpus
from telcontar.core.analysis import stages
from telcontar.core.client import InProcessClient
from telcontar.core.extraction.fragments import content_fragments
from telcontar.core.home import TctHome
from telcontar.core.inference.routing import Route
from telcontar.core.userconfig import update_user_config

SEEDED = 0.3
CLASSIFIER_ERROR = 0.3
MODEL_ERROR = 0.1
RULE_SUPPORT = (3, 0.9)
"""A folder becomes a rule with at least 3 sampled documents, 90 % of one category."""
MODEL = "scripted-model"


def _id(category: str) -> str:
    return category.replace("/", "_").replace("-", "_")


def build_taxonomy(categories: Sequence[str], sample: dict[str, str]) -> dict[str, Any]:
    """The corpus's categories as a two-level taxonomy, plus the folder rules the sample shows."""
    folders: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for path, category in sample.items():
        if folder := dirname(path):
            folders[folder][category] += 1
    rules: defaultdict[str, list[str]] = defaultdict(list)
    for folder, found in sorted(folders.items()):
        category, count = found.most_common(1)[0]
        if found.total() >= RULE_SUPPORT[0] and count / found.total() >= RULE_SUPPORT[1]:
            rules[category].append(escape(folder))

    out: dict[str, dict[str, Any]] = {}
    for category in categories:
        parent, _, leaf = category.rpartition("/")
        if parent:
            out.setdefault(_id(parent), {"id": _id(parent), "name": parent})
        node: dict[str, Any] = {"id": _id(category), "name": leaf}
        if parent:
            node["parent"] = _id(parent)
        if category in rules:
            node["match"] = {"folders": rules[category]}
        out[_id(category)] = node
    return {"categories": list(out.values())}


def _rng(*parts: str) -> random.Random:
    return random.Random(hashlib.sha256("|".join(parts).encode()).hexdigest())


class ScriptedClassifier:
    """Stands for the tier-0 model: it knows the category of a text and is wrong 30 % of the time,
    on average less sure of itself then."""

    def __init__(self, by_text: dict[str, str], categories: Sequence[str]) -> None:
        self.by_text, self.categories = by_text, list(categories)

    def classify(self, text: str, task: str, labels: list[str], budget: int = 512) -> list[float]:
        rng = _rng("classifier", text)
        truth = self.by_text.get(text) or rng.choice(self.categories)
        if rng.random() < CLASSIFIER_ERROR:
            said, sure = rng.choice([c for c in self.categories if c != truth]), rng.uniform(1, 4)
        else:
            said, sure = truth, rng.uniform(3, 8)
        parts = said.split("/")
        return [sure if label in parts else 0.0 for label in labels]


@contextmanager
def scripted_classifier(by_text: dict[str, str], categories: Sequence[str]) -> Iterator[None]:
    before = stages.route, stages.CLASSIFIER_FACTORY

    def route(task: str, config: Any, home: Any) -> Route:
        if task == "classify":
            return Route(task="classify", where="local", model="gliner25-multi-int4")
        return before[0](task, config, home)  # type: ignore[arg-type]

    stages.route = route  # type: ignore[assignment]
    stages.CLASSIFIER_FACTORY = lambda home, key: ScriptedClassifier(by_text, categories)
    try:
        yield
    finally:
        stages.route, stages.CLASSIFIER_FACTORY = before


def ami(truth: Sequence[str], found: Sequence[str]) -> float:
    """Adjusted mutual information (arithmetic mean of the entropies), standard library only."""
    n = len(truth)
    a, b, joint = Counter(truth), Counter(found), Counter(zip(truth, found, strict=True))
    mi = sum(c / n * math.log(n * c / (a[u] * b[v])) for (u, v), c in joint.items())
    fact = math.lgamma
    expected = 0.0
    for x in a.values():
        for y in b.values():
            for k in range(max(1, x + y - n), min(x, y) + 1):
                log_p = (
                    fact(x + 1) + fact(y + 1) + fact(n - x + 1) + fact(n - y + 1) - fact(n + 1)
                ) - (fact(k + 1) + fact(x - k + 1) + fact(y - k + 1) + fact(n - x - y + k + 1))
                expected += k / n * math.log(n * k / (x * y)) * math.exp(log_p)
    entropy = [-sum(c / n * math.log(c / n) for c in side.values()) for side in (a, b)]
    top = sum(entropy) / 2 - expected
    return 1.0 if abs(top) < 1e-12 else (mi - expected) / top


async def _job(client: InProcessClient, method: str, params: dict[str, Any]) -> dict[str, Any]:
    started = await client.call(method, params)
    status = await client.job_wait(started["job_id"], 1800)
    if status["state"] != "succeeded":
        raise RuntimeError(f"{method}: {status['error']}")
    return dict(status["result"])


async def _listed(client: InProcessClient, kb: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor = None
    while True:
        page = await client.call("doc.list", {"kb": kb, "cursor": cursor, "limit": 500})
        items += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return items


async def _rows(client: InProcessClient, kb: str, run_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    while True:
        wire = {"kb": kb, "run_id": run_id, "offset": len(rows), "limit": 5000}
        page = await client.call("placement.page", wire)
        rows += page["rows"]
        if len(rows) >= page["total"] or not page["rows"]:
            return rows


async def scenario(
    client: InProcessClient, kb: str, truth: dict[str, Any], *, tier0: bool = False
) -> dict[str, Any]:
    """File a scanned base of a corpus and compare with the truth. Returns the report, with the
    ``run_id`` of the placement run and its final ``rows``."""
    docs = {d["path"]: d for d in await _listed(client, kb)}
    known = {d["path"]: d for d in truth["documents"] if d["path"] in docs}
    paths = sorted(known)
    sample = random.Random(42).sample(paths, round(len(paths) * SEEDED))
    categories = truth["world"]["taxonomy"]

    body = build_taxonomy(categories, {p: known[p]["category"] for p in sample})
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    placed = [{"doc": docs[p]["doc_id"], "category": _id(known[p]["category"])} for p in sample]
    for start in range(0, len(placed), 200):
        batch = placed[start : start + 200]
        await client.call("placement.set", {"kb": kb, "placements": batch, "source": "human"})

    by_text: dict[str, str] = {}
    base = client.engine.resolve_kb(kb)
    for path, doc in known.items():
        fragmented = content_fragments(base, docs[path]["content_id"], nullcontext())
        if fragmented is not None:
            by_text[fragmented.text] = doc["category"]

    with nullcontext() if tier0 else scripted_classifier(by_text, categories):
        thresholds = (await _job(client, "placement.calibrate", {"kb": kb}))["calibration"]
        run = await _job(client, "placement.suggest", {"kb": kb})
        run_id = run["run_id"]

        by_id = {docs[p]["doc_id"]: p for p in paths}
        answers = []
        for row in await _rows(client, kb, run_id):
            path = by_id.get(row["doc_id"])
            if path is None or row["decided"] or not known[path]["has_text"]:
                continue
            rng = _rng("model", path)
            category = known[path]["category"]
            if rng.random() < MODEL_ERROR:
                category = rng.choice([c for c in categories if c != category])
            answers.append({"doc": row["doc_id"], "category": _id(category), "confidence": 0.8})
        for start in range(0, len(answers), 200):
            wire = {"kb": kb, "run_id": run_id, "model": MODEL}
            await client.call("placement.set", {**wire, "placements": answers[start : start + 200]})

    rows = await _rows(client, kb, run_id)
    final = {row["doc_id"]: row for row in rows}
    held = [p for p in paths if p not in set(sample)]
    wanted = [_id(known[p]["category"]) for p in held]
    got = [final.get(docs[p]["doc_id"], {}) for p in held]
    decided = [(w, r) for w, r in zip(wanted, got, strict=True) if r.get("decided")]
    stages_of = Counter(r["stage"] for _, r in decided)
    early = sum(stages_of[s] for s in ("rules", "neighbours", "classifier"))
    by_stage = {
        stage: round(sum(w == r["category"] for w, r in decided if r["stage"] == stage) / n, 3)
        for stage, n in stages_of.items()
    }
    return {
        "documents": len(paths),
        "held_out": len(held),
        "ami": round(ami(wanted, [r.get("category") or "?" for r in got]), 3),
        "accuracy": round(sum(w == r["category"] for w, r in decided) / max(1, len(decided)), 3),
        "coverage": round(len(decided) / max(1, len(held)), 3),
        "decided_by_stages_1_to_3": round(early / max(1, len(held)), 3),
        "stages": dict(stages_of),
        "accuracy_by_stage": by_stage,
        "thresholds": thresholds["thresholds"],
        "classifier": "tier0" if tier0 else f"scripted, {CLASSIFIER_ERROR:.0%} error",
        "model": f"scripted, {MODEL_ERROR:.0%} error",
        "run_id": run_id,
        "rows": rows,
    }


async def _run(corpus: str, size: str, tier0: bool) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="tct-ventilation-") as tmp:
        root = Path(tmp) / "base"
        truth = copy_tree(ensure_corpus(corpus, size), root)
        home = TctHome(Path(tmp) / "home")
        if tier0:
            update_user_config(home, {"routing": {"classify": "local"}})
        async with InProcessClient(home) as client:
            kb = (await client.call("kb.init", {"path": str(root)}))["kb_id"]
            await client.open_kb(root)
            await _job(client, "kb.scan", {"kb": kb})
            report = await scenario(client, kb, truth, tier0=tier0)
    del report["rows"], report["run_id"]
    return {"corpus": f"{corpus}-{size}", **report}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run ventilation", description=__doc__)
    parser.add_argument("--corpus", default="sirh", choices=["sirh", "household", "labo"])
    parser.add_argument("--size", default="S", choices=["S", "M"])
    parser.add_argument("--tier0", action="store_true", help="the real local classifier")
    args = parser.parse_args(argv)
    print(json.dumps(asyncio.run(_run(args.corpus, args.size, args.tier0)), indent=2))
    return 0
