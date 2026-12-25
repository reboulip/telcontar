"""Dialogue benchmark (Phase 34): the ``sirh`` question set asked of a populated graph.

``uv run python -m benchmarks.run dialogue [--size M]``

Builds the base like the graph benchmark (ground truth written through the product commands), then
asks the 24 questions with the model-free asker of ``tests/support/scripted_dialogue.py``. Exit
code 1 below 90 % correct, 90 % cited from the right fragment, or with any citation of a replaced
decision or a superseded document. The report lists every miss.

Limit: the asker follows the skill with plain code. It measures what the product retrieves and what
it marks as replaced, not what a model would write from the passages.
"""

from __future__ import annotations

import argparse
import asyncio
import platform
import statistics
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from benchmarks.corpusgen.cache import REPO_ROOT, ensure_corpus
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from tests.support import graph_truth
from tests.support import scripted_dialogue as dialogue
from tests.support.corpora import copy_corpus
from tests.support.scan import open_client, scan_result, start

REPORTS = REPO_ROOT / "benchmarks" / "reports"
SHARE = 0.90


async def run(work: Path, size: str) -> tuple[dialogue.Score, list[float], float, list[float]]:
    update_user_config(TctHome(work / "home"), {"graph": {"engine": "relate"}})
    root = work / "base"
    gt = copy_corpus(ensure_corpus("sirh", size), root)
    async with open_client(work / "home") as client:
        kb = await start(client, root, "is_it_project")
        await scan_result(client, kb)
        started = time.perf_counter()
        truth = await graph_truth.populate(client, kb, gt)
        built = time.perf_counter() - started
    # A new session on the base just filled: its first search brings the index up to date.
    async with open_client(work / "home") as client:
        session = []
        for step in ("open", "first search", "second search"):
            started = time.perf_counter()
            if step == "open":
                await client.open_kb(root)
            else:
                params = {"kb": kb, "query": gt["questions"][0]["q"], "mode": "any"}
                await client.call("kb.search", params)
            session.append(time.perf_counter() - started)
        times, answers = [], []
        for question in gt["questions"]:
            started = time.perf_counter()
            answers.append(await dialogue.ask(client, kb, question["q"]))
            times.append((time.perf_counter() - started) * 1000)
    return dialogue.score(truth, answers), times, built, session


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run dialogue", description=__doc__)
    parser.add_argument("--size", default="M", choices=["S", "M", "L"])
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        result, times, built, session = asyncio.run(run(Path(folder), args.size))
    ok = (
        result.correct >= SHARE * result.total
        and result.source_match >= SHARE * result.total
        and result.superseded == 0
        and result.unsourced == 0
    )
    lines = [
        f"# Dialogue benchmark — sirh-{args.size} — {date.today().isoformat()}", "",
        f"Questions: {result.total}. Correct: {result.correct}. Cited from the right fragment: "
        f"{result.source_match}. Replaced or superseded citations: {result.superseded}. "
        f"Answers not read through the graph: {result.unsourced}.", "",
        f"Population of the graph: {built:.0f} s. Per question (search + 2 graph queries): "
        f"p50 {statistics.median(times):.0f} ms, max {max(times):.0f} ms.", "",
        f"New session ({platform.system()} {platform.machine()}): open {session[0]:.1f} s, first "
        f"search {session[1]:.1f} s, second search {session[2]:.1f} s.", "",
        f"**{'Within' if ok else 'OUTSIDE'} the thresholds** (at least {SHARE:.0%} correct and cited, "
        "none superseded).", "",
        "The asker follows the skill with plain code: it measures retrieval and citation, not the "
        "quality of a model's answer.", "",
    ]  # fmt: skip
    lines += ["Misses:", *[f"- {m}" for m in result.misses]] if result.misses else []
    report = "\n".join(lines) + "\n"
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"dialogue-{date.today().isoformat()}.md"
    path.write_text(report, encoding="utf-8")
    print(report)
    print(f"report: {path}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
