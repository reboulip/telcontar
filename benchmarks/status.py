"""Status benchmark (gate G1): file-axis accuracy after seeded mutations, per S corpus.

For each corpus and mutation set: copy the corpus, scan, mutate, scan again, and compare every
path of ``kb.status`` / ``doc.list`` with the states the mutation oracle says it must get. The
report goes to ``benchmarks/reports/status-<date>.md`` (gitignored); the exit code is 1 below 100 %.

It reuses the test support helpers (oracle, in-process client), so it runs from a source checkout.
"""

from __future__ import annotations

import asyncio
import itertools
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from benchmarks.corpusgen import mutate
from benchmarks.corpusgen.cache import REPO_ROOT, ensure_corpus
from tests.support.corpora import copy_corpus
from tests.support.oracle import (
    assert_the_oracle_hides_no_document,
    clutter_never_shares_bytes,
    make_nothing_racy,
)
from tests.support.scan import by_path, listing, open_client, scan_result, start

RUNS = [
    ("sirh", "default"),
    ("household", "default"),
    ("labo", "default"),
    ("sirh", "relocations"),
    ("sirh", "contents"),
]
REPORTS = REPO_ROOT / "benchmarks" / "reports"


async def measure(name: str, mutation_set: str, work: Path) -> dict[str, Any]:
    source = ensure_corpus(name, "S")
    base = work / f"{name}-{mutation_set}"
    truth = copy_corpus(source, base)
    clutter = clutter_never_shares_bytes(truth, base)
    serial = itertools.count(1)
    make_nothing_racy(base, serial)
    async with open_client(work / f"home-{name}-{mutation_set}") as client:
        kb = await start(client, base)
        await scan_result(client, kb, prequalify=True)
        expected = mutate.apply_mutations(base, source, 1, mutation_set)
        make_nothing_racy(base, serial)
        states = assert_the_oracle_hides_no_document(expected, truth, clutter)
        second = await scan_result(client, kb, prequalify=True)
        listed = by_path(await listing(client, kb))
        status = await client.call("kb.status", {"kb": kb})
    right = sum(
        1
        for path, entry in states.items()
        if listed[path]["state"] == entry["state"]
        and listed[path]["duplicate"] == entry["duplicate"]
    )
    return {
        "corpus": f"{name}-S",
        "set": mutation_set,
        "documents": len(states),
        "correct": right,
        "scan": second["counts"],
        "status_files": status["files"],
    }


def render(rows: list[dict[str, Any]]) -> str:
    lines = [
        f"# Status benchmark — {date.today().isoformat()}",
        "",
        "| corpus | mutation set | documents | correct | accuracy |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        percent = 100 * row["correct"] / row["documents"]
        lines.append(
            f"| {row['corpus']} | {row['set']} | {row['documents']} | {row['correct']} "
            f"| {percent:.1f} % |"
        )
    total = sum(r["documents"] for r in rows)
    right = sum(r["correct"] for r in rows)
    lines += ["", f"**File-axis accuracy: {100 * right / total:.1f} %** ({right} of {total})", ""]
    return "\n".join(lines)


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        rows = [asyncio.run(measure(n, s, Path(folder))) for n, s in RUNS]
    report = render(rows)
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"status-{date.today().isoformat()}.md"
    path.write_text(report, encoding="utf-8")
    print(report)
    print(f"report: {path}")
    return 0 if all(r["correct"] == r["documents"] for r in rows) else 1
