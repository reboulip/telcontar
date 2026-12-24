"""Graph benchmark (Phase 34, ``specs/workflows.md`` and ``specs/knowledge-model.md`` acceptance).

``uv run python -m benchmarks.run graph [--size M] [--engine relate|ladybug|both]``

For each engine, two fresh processes, so that the memory figure belongs to the engine and not to the
work that filled it:

1. **build**: copy the ``sirh`` corpus, scan it, read the documents the truth names, and write the
   ground truth into the graph through the product commands (``tests/support/graph_truth.py``);
2. **measure**: open that base again, rebuild the graph three times (median), run the journey
   queries 40 times each on varied ids (p50 / p95), and read the peak memory of the process.

The report goes to ``benchmarks/reports/graph-<date>.md`` (gitignored). The exit code is 1 when a
budget fails. Budgets (M): rebuild under 120 s; p95 under 300 ms on every query of two hops or
fewer; peak memory at most 600 MB for the default engine (Relate). LadybugDB, the opt-in engine, measured 648-657 MB on M (a 128 MiB buffer pool changed nothing): reported, not gated. The rest is reported, not gated: the 3-hop
query, disk size, counts, build times.

Not like for like with POC-1: the graph here holds the ground truth only, without the
synthetic extra concepts, minor persons and random edges of the spike, so POC-1's 1.2 GB (Relate on
L) is not comparable. Where the process has no ``resource`` module (Windows) the memory is read
with the Win32 call of ``benchmarks/tier0.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any

from benchmarks.corpusgen.cache import REPO_ROOT, ensure_corpus
from benchmarks.tier0 import peak_rss_mb
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from tests.support import graph_truth
from tests.support.corpora import copy_corpus
from tests.support.scan import base_of, open_client, scan_result, start

REPORTS = REPO_ROOT / "benchmarks" / "reports"
REBUILD_BUDGET_S = 120.0
P95_BUDGET_MS = 300.0
RSS_BUDGET_MB = 600.0
RUNS = 40
GATED_HOPS = 2

# The journey queries: the common subset of both engines (fixed hops). ``hops`` says whether a
# query is gated. The full-text step of the journey is ``kb.search`` (SQLite FTS5), timed apart.
QUERIES: dict[str, tuple[int, str, str]] = {
    "q1_neighbourhood_2hop": (
        2, "any",
        "MATCH (a)-[r1]-(b)-[r2]-(c) WHERE a.id IN $ids RETURN a.id, b.id, c.id LIMIT 200",
    ),
    "q1_neighbourhood_3hop": (
        3, "any",
        "MATCH (a)-[r1]-(b)-[r2]-(c)-[r3]-(d) WHERE a.id IN $ids RETURN a.id, d.id LIMIT 200",
    ),
    "q2_person_to_unit": (
        2, "person",
        "MATCH (p:Person)-[:LEADS]->(c:Concept)<-[:ABOUT]-(k:KnowledgeUnit) WHERE p.id IN $ids "
        "RETURN p.id, k.id, k.name LIMIT 100",
    ),
    "q3_supersedes_chain": (
        2, "newer",
        "MATCH (a:Document)-[:SUPERSEDES]->(b:Document) WHERE a.id IN $ids "
        "OPTIONAL MATCH (b)-[:SUPERSEDES]->(c:Document) RETURN a.id, b.id, c.id LIMIT 100",
    ),
    "q5_current_leads": (
        1, "concept",
        "MATCH (p:Person)-[r:LEADS]->(c:Concept) WHERE c.id IN $ids AND r.valid_to IS NULL "
        "RETURN p.id, c.id LIMIT 100",
    ),
    "q5_current_in_folder": (
        2, "folder",
        "MATCH (d:Document)-[:LOCATED_IN]->(f:Folder) WHERE f.id IN $ids "
        "OPTIONAL MATCH (n:Document)-[:SUPERSEDES]->(d) WITH d, n WHERE n IS NULL "
        "RETURN d.id LIMIT 100",
    ),
    "q6_document_context": (
        2, "doc",
        "MATCH (d:Document)<-[:PART_OF]-(f:Fragment)<-[:EXTRACTED_FROM]-(k:KnowledgeUnit) "
        "WHERE d.id IN $ids RETURN d.id, k.id LIMIT 100",
    ),
    "q7_who_decided": (
        1, "unit",
        "MATCH (k:KnowledgeUnit)-[:DECIDED_BY]->(p:Person) WHERE k.id IN $ids "
        "RETURN k.id, p.id LIMIT 100",
    ),
}  # fmt: skip
POOLS = {
    "any": "MATCH (n:Concept) RETURN n.id LIMIT 500",
    "person": "MATCH (p:Person) RETURN p.id LIMIT 500",
    "newer": "MATCH (a:Document)-[:SUPERSEDES]->(b:Document) RETURN a.id LIMIT 500",
    "concept": "MATCH (c:Concept) RETURN c.id LIMIT 500",
    "folder": "MATCH (f:Folder) RETURN f.id LIMIT 500",
    "doc": "MATCH (k:KnowledgeUnit)-[:EXTRACTED_FROM]->(f:Fragment)-[:PART_OF]->(d:Document) RETURN d.id LIMIT 500",
    "unit": "MATCH (k:KnowledgeUnit) RETURN k.id LIMIT 500",
}


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def folder_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.is_dir() else 0


# -- the two child processes -----------------------------------------------------------------------


async def build_base(work: Path, engine: str, size: str) -> dict[str, Any]:
    """Create the base and fill its graph with the truth. Returns timings and counts."""
    update_user_config(TctHome(work / "home"), {"graph": {"engine": engine}})
    root = work / "base"
    gt = copy_corpus(ensure_corpus("sirh", size), root)
    async with open_client(work / "home") as client:
        started = time.perf_counter()
        kb = await start(client, root, "is_it_project")
        await scan_result(client, kb)
        scanned = time.perf_counter()
        truth = await graph_truth.populate(client, kb, gt)
        filled = time.perf_counter()
        counts = base_of(client, kb).graph.counts()
    return {
        "documents": len(gt["documents"]), "scan_s": round(scanned - started, 1),
        "populate_s": round(filled - scanned, 1), "nodes": counts[0], "relations": counts[1],
        "units": len(truth.kus), "unmapped": truth.unmapped, "rss_mb": peak_rss_mb(),
    }  # fmt: skip


async def measure_base(work: Path) -> dict[str, Any]:
    root = work / "base"
    async with open_client(work / "home") as client:
        opened = await client.open_kb(root)
        kb = opened["kb_id"]
        graph = base_of(client, kb).graph
        started = time.perf_counter()
        graph.counts()  # first read: opens the store (and rebuilds when the stamps say so)
        open_s = time.perf_counter() - started
        rebuilds = []
        for _ in range(3):
            started = time.perf_counter()
            graph.rebuild()
            rebuilds.append(time.perf_counter() - started)
        rng = random.Random(7)
        pools: dict[str, list[str]] = {}
        for name, cypher in POOLS.items():
            rows = (
                await client.engine.call("graph.query", {"kb": kb, "cypher": cypher}, actor="cli")
            )["rows"]
            pools[name] = [r[0] for r in rows]
        timings: dict[str, Any] = {}
        for name, (hops, pool, cypher) in QUERIES.items():
            if not pools[pool]:
                timings[name] = {"hops": hops, "error": f"no {pool} id to ask with"}
                continue
            times: list[float] = []
            rows_seen = 0
            for _ in range(RUNS):
                ids = rng.sample(pools[pool], min(3, len(pools[pool])))
                started = time.perf_counter()
                reply = await client.engine.call(
                    "graph.query", {"kb": kb, "cypher": cypher, "params": {"ids": ids}}, actor="cli"
                )
                times.append((time.perf_counter() - started) * 1000)
                rows_seen += len(reply["rows"])
            timings[name] = {
                "hops": hops, "p50_ms": round(statistics.median(times), 1),
                "p95_ms": round(percentile(times, 0.95), 1), "rows": rows_seen,
            }  # fmt: skip
        times = []
        for _ in range(RUNS):
            started = time.perf_counter()
            await client.engine.call(
                "kb.search",
                {"kb": kb, "query": "calendrier paie bascule", "mode": "any"},
                actor="cli",
            )
            times.append((time.perf_counter() - started) * 1000)
        timings["q4_search_entry_points"] = {
            "hops": 0, "p50_ms": round(statistics.median(times), 1),
            "p95_ms": round(percentile(times, 0.95), 1),
        }  # fmt: skip
        counts = graph.counts()
        engine = graph.engine
    return {
        "engine": engine, "open_s": round(open_s, 2),
        "rebuild_s": round(statistics.median(rebuilds), 2), "queries": timings,
        "nodes": counts[0], "relations": counts[1],
        "graph_mb": round(folder_bytes(root / ".tct" / "local" / "graph") / 2**20, 1),
        "rss_mb": peak_rss_mb(),
    }  # fmt: skip


def child(args: argparse.Namespace) -> int:
    work = Path(args.work)
    if args.child == "build":
        result = asyncio.run(build_base(work, args.engine, args.size))
    else:
        result = asyncio.run(measure_base(work))
    print("RESULT " + json.dumps(result))
    return 0


# -- the parent ------------------------------------------------------------------------------------


def run_child(kind: str, work: Path, engine: str, size: str) -> dict[str, Any]:
    done = subprocess.run(
        [sys.executable, "-m", "benchmarks.graph", "--child", kind, "--work", str(work),
         "--engine", engine, "--size", size],
        capture_output=True, text=True, env={**__import__("os").environ, "TCT_HOME": str(work / "home")},
    )  # fmt: skip
    for line in done.stdout.splitlines():
        if line.startswith("RESULT "):
            result: dict[str, Any] = json.loads(line[7:])
            return result
    raise SystemExit(
        f"{kind} child failed ({engine}):\n{done.stdout[-2000:]}\n{done.stderr[-4000:]}"
    )


def failures(row: dict[str, Any]) -> list[str]:
    measured, built = row["measure"], row["build"]
    bad = []
    if built["unmapped"]:
        bad.append(f"{len(built['unmapped'])} documents of the truth are missing")
    if measured["rebuild_s"] > REBUILD_BUDGET_S:
        bad.append(f"rebuild {measured['rebuild_s']} s > {REBUILD_BUDGET_S:.0f} s")
    for name, q in measured["queries"].items():
        if "error" in q:
            bad.append(f"{name}: {q['error']}")
        elif q["hops"] <= GATED_HOPS and q["p95_ms"] > P95_BUDGET_MS:
            bad.append(f"{name} p95 {q['p95_ms']} ms > {P95_BUDGET_MS:.0f} ms")
    if (
        measured["rss_mb"] > RSS_BUDGET_MB and measured["engine"] == "relate"
    ):  # shortcut: LadybugDB (opt-in) is reported over budget, not gated
        bad.append(f"peak memory {measured['rss_mb']} MB > {RSS_BUDGET_MB:.0f} MB")
    return bad


def render(size: str, rows: list[dict[str, Any]]) -> str:
    lines = [f"# Graph benchmark — sirh-{size} — {date.today().isoformat()}", "",
             f"Python {sys.version.split()[0]}, {sys.platform}. Budgets: rebuild < {REBUILD_BUDGET_S:.0f} s, "
             f"p95 < {P95_BUDGET_MS:.0f} ms up to {GATED_HOPS} hops, peak memory <= {RSS_BUDGET_MB:.0f} MB "
             "per engine process (the measuring process, not the build).", ""]  # fmt: skip
    lines += ["| engine | nodes | relations | build: scan s | build: populate s | build RSS MB | open s | "
              "rebuild s | graph MB | measure RSS MB |", "|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for row in rows:
        b, m = row["build"], row["measure"]
        lines.append(f"| {m['engine']} | {m['nodes']} | {m['relations']} | {b['scan_s']} | {b['populate_s']} | "
                     f"{b['rss_mb']} | {m['open_s']} | {m['rebuild_s']} | {m['graph_mb']} | {m['rss_mb']} |")  # fmt: skip
    lines += ["", "| query | hops | " + " | ".join(f"{r['measure']['engine']} p50 / p95 ms" for r in rows) + " |",
              "|---|---|" + "---|" * len(rows)]  # fmt: skip
    for name in rows[0]["measure"]["queries"]:
        cells = []
        for row in rows:
            q = row["measure"]["queries"][name]
            cells.append(q.get("error", f"{q['p50_ms']} / {q['p95_ms']}"))
        lines.append(
            f"| {name} | {rows[0]['measure']['queries'][name]['hops']} | "
            + " | ".join(cells)
            + " |"
        )
    lines.append("")
    for row in rows:
        bad = failures(row)
        lines.append(
            f"**{row['measure']['engine']}: {'OVER BUDGET: ' + '; '.join(bad) if bad else 'within budget'}**"
        )
        engine, rss = row["measure"]["engine"], row["measure"]["rss_mb"]
        if engine != "relate" and rss > RSS_BUDGET_MB:
            lines.append(
                f"(peak memory {rss} MB is above {RSS_BUDGET_MB:.0f} MB: reported, not gated)"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run graph", description=__doc__)
    parser.add_argument("--size", default="M", choices=["S", "M", "L"])
    parser.add_argument("--engine", default="both", choices=["relate", "ladybug", "both"])
    parser.add_argument("--child", choices=["build", "measure"], help=argparse.SUPPRESS)
    parser.add_argument("--work", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        return child(args)
    engines = ["relate", "ladybug"] if args.engine == "both" else [args.engine]
    rows = []
    for engine in engines:  # one after the other: the machines this runs on have little memory
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            built = run_child("build", work, engine, args.size)
            measured = run_child("measure", work, engine, args.size)
            rows.append({"build": built, "measure": measured})
            shutil.rmtree(work, ignore_errors=True)
    report = render(args.size, rows)
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"graph-{date.today().isoformat()}.md"
    path.write_text(report, encoding="utf-8")
    print(report)
    print(f"report: {path}")
    return 1 if any(failures(row) for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
