"""Fill the graph of a scanned base with the ground truth of its generated corpus (gate G3).

``uv run python -m benchmarks.seed_graph --kb <base> --corpus <corpus folder>``

For the acceptance of the dialogue (Phase 34 gate G3): the knowledge graph of a ``sirh`` base is
written through the product commands, as the dialogue benchmark does, so a person can ask questions
of a runtime without a model analysis of every document first. The graph then holds what the
generator knows (concepts, people, knowledge units, replaced decisions, contradictions), not what a
model read. Stop the daemon first: this opens the base for writing. Uses ``TCT_HOME`` like ``tct``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

from telcontar.core.client import InProcessClient
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.state.jobstore import RoutingJobStore
from tests.support import graph_truth
from tests.support.scan import base_of


async def seed(base: Path, corpus: Path) -> int:
    truth_file = corpus / "ground_truth.json.gz"
    if not truth_file.is_file():
        print(f"error: {truth_file} not found (give the folder made by benchmarks.corpusgen)")
        return 2
    gt = graph_truth.load(truth_file)
    async with InProcessClient(engine=Engine(job_store=RoutingJobStore())) as client:
        opened = await client.open_kb(base)
        kb = str(opened["kb_id"])
        started = time.perf_counter()
        truth = await graph_truth.populate(client, kb, gt)
        nodes, relations = base_of(client, kb).graph.counts()
    print(f"seeded in {time.perf_counter() - started:.0f} s")
    print(f"graph: {nodes} nodes, {relations} relations, {len(truth.kus)} knowledge units")
    print(f"documents of the truth not found in the base: {len(truth.unmapped)}")
    return 1 if truth.unmapped else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.seed_graph", description=__doc__)
    parser.add_argument("--kb", type=Path, required=True, help="the scanned base folder")
    parser.add_argument("--corpus", type=Path, required=True, help="the corpus folder (corpusgen)")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(seed(args.kb.resolve(), args.corpus.resolve()))
    except TctError as error:
        hint = (
            " Stop the daemon first: tct daemon --stop"
            if error.code == ErrorCode.kb_read_only
            else ""
        )
        print(f"error: {error}.{hint}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
