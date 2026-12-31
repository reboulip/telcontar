"""``uv run python -m benchmarks.run capitalisation``: do the proposals match what each document
is worth, on a synthetic corpus whose value classes are known (ROADMAP AK6, UC-CAP)?

The model is **scripted from the ground truth with a 10 % error rate**: the numbers measure the
engine around it (thresholds, guard, plan), not its judgement. ``--base <path>`` scores the
proposals already recorded in a base made from that corpus, for example after a real client ran
the journey there; it writes nothing.

``--claude <model>`` asks a real model through Claude Code (BL7): the same documents each time, as
many of each class, with the skill and the tool description as they are in this copy of telcontar.
Each batch is one session on the plan of the person who runs it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.corpusgen.cache import copy_tree, ensure_corpus, load_ground_truth
from benchmarks.headless import run
from telcontar.core.client import InProcessClient
from telcontar.core.home import TctHome

MODEL = "scripted-model"
MODEL_ERROR = 0.1
VALUE_OF = {"reference": 0.9, "useful": 0.6, "contextual": 0.35, "no_value": 0.05}
"""The values the skill and the tool description name: each inside its default band."""
BATCH = 15
TASK = """Use the skill telcontar:tct-capitalise. Say what these documents are worth, and only these:
{docs}
Their knowledge units are already recorded: skip step 3. Judge each document on its own text.
Record every one with capitalise_set, then stop: no capitalise_review and no plan."""


def truth_classes(truth: dict[str, Any]) -> dict[str, str]:
    return {d["path"]: d["value_class"] for d in truth["documents"]}


async def rows_of(client: InProcessClient, kb: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    while True:
        page = await client.call("capitalise.page", {"kb": kb, "offset": len(rows), "limit": 500})
        rows += page["rows"]
        if len(rows) >= page["total"] or not page["rows"]:
            return rows


def score(rows: list[dict[str, Any]], classes: dict[str, str]) -> dict[str, Any]:
    """Compare the recorded proposals with the truth."""
    scored = [(classes[r["path"]], r) for r in rows if r["proposal"] and r["path"] in classes]
    confusion = Counter(f"{want} -> {r['proposal']['disposition']}" for want, r in scored)
    right = sum(want == r["proposal"]["disposition"] for want, r in scored)
    return {
        "documents": len(scored),
        "agreement": round(right / max(1, len(scored)), 3),
        "confusion": dict(sorted(confusion.items())),
        "guarded": sum(r["proposal"]["guard"] is not None for _, r in scored),
        "holders_proposed_for_trash": sum(
            r["features"]["in_force_decisions"] > 0 and r["proposal"]["disposition"] == "no_value"
            for _, r in scored
        ),
    }


async def scenario(client: InProcessClient, kb: str, truth: dict[str, Any]) -> dict[str, Any]:
    """Propose on a scanned base of a corpus, then let a scripted user decide as the truth says.
    Returns the report and the ``plan_id`` of the drafted plan."""
    classes = truth_classes(truth)
    items = []
    for row in await rows_of(client, kb):
        said = classes.get(row["path"])
        if said is None:
            continue
        rng = random.Random(f"capitalisation|{row['path']}")
        if rng.random() < MODEL_ERROR:
            said = rng.choice([c for c in VALUE_OF if c != said])
        item = {"doc": row["doc_id"], "value": VALUE_OF[said], "justification": "Scripted."}
        items.append(item)
    for start in range(0, len(items), 200):
        wire = {"kb": kb, "items": items[start : start + 200], "model": MODEL}
        await client.engine.call("capitalise.set", wire, actor="mcp:model")

    rows = await rows_of(client, kb)
    report = score(rows, classes)
    decisions = [
        {"doc_id": r["doc_id"], "action": "change", "value": classes[r["path"]]}
        for r in rows
        if r["proposal"] and r["path"] in classes
    ]
    for start in range(0, len(decisions), 2000):
        wire = {"kb": kb, "decisions": decisions[start : start + 2000]}
        await client.call("capitalise.decide", wire)
    made = await client.call("capitalise.plan", {"kb": kb, "rationale": "act on the choices"})
    return {
        **report,
        "model": f"scripted, {MODEL_ERROR:.0%} error",
        "plan_guarded": made["guarded"],
        "plan_id": made["plan_id"],
    }


def sample(classes: dict[str, str], docs: int) -> list[str]:
    """The same paths each time, as many of each class: the rare classes are the ones confused."""
    rng = random.Random("BL7")
    chosen = []
    for name in VALUE_OF:
        paths = sorted(p for p, value in classes.items() if value == name)
        chosen += rng.sample(paths, min(docs // len(VALUE_OF), len(paths)))
    rng.shuffle(chosen)
    return chosen


async def ask_claude(
    client: InProcessClient, kb: str, root: Path, home: Path, truth: dict[str, Any], **asked: Any
) -> dict[str, Any]:
    """Sessions of Claude Code on a seeded base. Closes ``client``: the daemon takes the base."""
    ids = {row["path"]: row["doc_id"] for row in await rows_of(client, kb)}
    classes = {p: value for p, value in truth_classes(truth).items() if p in ids}
    paths = sample(classes, asked["docs"])
    await client.aclose()
    batches = [paths[start : start + BATCH] for start in range(0, len(paths), BATCH)]

    def session(batch: list[str]) -> dict[str, Any]:
        lines = "\n".join(f"- {ids[path]} {path}" for path in batch)
        prompt = TASK.format(docs=lines)
        return run(prompt, root, model=asked["model"], home=home, max_turns=80).as_dict()

    try:
        with ThreadPoolExecutor(2) as pool:  # nothing is timed here
            sessions = list(pool.map(session, batches))
    finally:
        stop = [sys.executable, "-m", "telcontar", "daemon", "--stop"]
        await asyncio.to_thread(
            subprocess.run,
            stop,
            stdout=subprocess.DEVNULL,
            env={**os.environ, "TCT_HOME": str(home)},
        )
    async with InProcessClient(TctHome(home)) as after:
        await after.open_kb(root)
        rows = [r for r in await rows_of(after, kb) if r["path"] in set(paths)]
    said = [(classes[r["path"]], r) for r in rows if r["proposal"]]
    return {
        **score(rows, classes),
        "asked": len(paths),
        "model": sessions[0]["model"],
        "misses": [
            {"path": r["path"], "want": want, **{k: r["proposal"][k] for k in SHOWN}}
            for want, r in said
            if want != r["proposal"]["disposition"]
        ],
        "sessions": [{k: v for k, v in s.items() if k not in ("text", "calls")} for s in sessions],
    }


SHOWN = ("disposition", "value", "justification")


async def _run(
    corpus: str, size: str, base: Path | None, claude: str | None = None, docs: int = 60
) -> dict[str, Any]:
    name = {"corpus": f"{corpus}-{size}"}
    source = ensure_corpus(corpus, size)
    if base is not None:
        async with InProcessClient() as client:
            kb = (await client.open_kb(base))["kb_id"]
            classes = truth_classes(load_ground_truth(source))
            return {**name, **score(await rows_of(client, kb), classes)}
    from tests.support.graph_truth import populate  # stands for a model that read everything

    with tempfile.TemporaryDirectory(prefix="tct-capitalisation-") as tmp:
        root = Path(tmp) / "base"
        truth = copy_tree(source, root)
        async with InProcessClient(TctHome(Path(tmp) / "home")) as client:
            made = {"path": str(root), "profile": truth["profile"]}
            kb = (await client.call("kb.init", made))["kb_id"]
            await client.open_kb(root)
            started = await client.call("kb.scan", {"kb": kb})
            await client.job_wait(started["job_id"], 1800)
            await populate(client, kb, truth)
            if claude is not None:
                home = Path(tmp) / "home"
                asked = {"model": claude, "docs": docs}
                return {**name, **await ask_claude(client, kb, root, home, truth, **asked)}
            report = await scenario(client, kb, truth)
    del report["plan_id"]
    return {**name, **report}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run capitalisation", description=__doc__)
    parser.add_argument("--corpus", default="sirh", choices=["sirh", "household", "labo"])
    parser.add_argument("--size", default="S", choices=["S", "M"])
    parser.add_argument("--base", type=Path, help="score the proposals of this base")
    parser.add_argument("--claude", metavar="MODEL", help="ask this model through Claude Code")
    parser.add_argument("--docs", type=int, default=60, help="how many documents (with --claude)")
    args = parser.parse_args(argv)
    found = asyncio.run(_run(args.corpus, args.size, args.base, args.claude, args.docs))
    print(json.dumps(found, indent=2, ensure_ascii=False))
    return 0
