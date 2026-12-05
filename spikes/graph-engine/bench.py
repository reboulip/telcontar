"""Benchmark one engine on one corpus size: rebuild, journey queries, upserts, disk, export.

One engine per process, so peak memory is that engine's. Results go to
``results/<engine>-<size>.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time
from importlib.metadata import version
from pathlib import Path

from engines import ENGINES, make
from projection import CACHE, load_or_build

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RUNS = 100
BUDGET_S = 60.0
DEPTHS = (2, 3)


def queries(db, params: dict) -> dict:
    """Name -> (call(i), number of distinct parameter values)."""
    concept, pair, chain = params["concept"], params["pair"], params["superseding"]
    docs, leads, folders = params["document"], params["work_package"], params["folder"]
    terms, hubs = params["term"], params["hub_concept"]
    out = {}
    for depth in DEPTHS:
        out[f"q1_neighbourhood_{depth}hop"] = (
            lambda i, d=depth: db.neighbourhood(concept[i % len(concept)], d),
            len(concept),
        )
    out["q2_path_person_ku"] = (lambda i: db.shortest_path(*pair[i % len(pair)]), len(pair))
    out["q3_superseded_chain"] = (lambda i: db.superseded_chain(chain[i % len(chain)]), len(chain))
    out["q4_fulltext"] = (lambda i: db.search(terms[i % len(terms)]), len(terms))
    out["q5_current_leads"] = (lambda i: db.current_leads(leads[i % len(leads)]), len(leads))
    out["q5_current_folder"] = (
        lambda i: db.current_folder(folders[i % len(folders)]),
        len(folders),
    )
    out["q6_doc_context"] = (lambda i: db.doc_context(docs[i % len(docs)]), len(docs))
    out["q7_who_decided"] = (lambda i: db.who_decided(hubs[i % len(hubs)]), len(hubs))
    return out


def digest(value) -> str:
    text = json.dumps(value, ensure_ascii=False, default=list)
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:10]


def percentile(samples: list[float], q: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, max(0, round(q * len(ordered) + 0.5) - 1))]


def summary(samples: list[float]) -> dict:
    return {
        "runs": len(samples),
        "p50_ms": round(statistics.median(samples), 2),
        "p95_ms": round(percentile(samples, 0.95), 2),
        "max_ms": round(max(samples), 2),
    }


def timed(call, *args):
    start = time.perf_counter()
    value = call(*args)
    return value, (time.perf_counter() - start) * 1000


def measure_queries(db, params: dict, runs: int, budget: float) -> dict:
    out = {}
    for name, (call, distinct) in queries(db, params).items():
        samples, digests, rows = [], [], []
        try:
            call(0)  # warm-up, not recorded
            started = time.perf_counter()
            for i in range(runs):
                value, ms = timed(call, i)
                samples.append(ms)
                if i < min(distinct, 32):
                    digests.append(digest(value))
                    rows.append(len(value) if isinstance(value, list) else value)
                if time.perf_counter() - started > budget and i >= 4:
                    break
        except Exception as error:  # a failing query is a result, not a crash
            out[name] = {"error": f"{type(error).__name__}: {error}"[:300]}
            continue
        out[name] = summary(samples) | {"digests": digests, "rows": rows}
        print(f"  {name:28} {out[name]['p50_ms']:>9} / {out[name]['p95_ms']:>9} ms", flush=True)
    return out


def content_check(db, projection) -> dict:
    """Does the loaded database hold exactly the projected values? Counts alone do not tell."""
    nodes, edges = db.dump()
    want_nodes = {(r[0], r[1], r[2], r[5]) for rows in projection.nodes.values() for r in rows}
    want_edges = {
        (key[0], r[0], r[1], r[5], r[6], r[7], r[8], r[9])
        for key, rows in projection.edges.items()
        for r in rows
    }
    return {
        "nodes_differing": len(want_nodes - {tuple(r) for r in nodes}),
        "relations_differing": len(want_edges - {tuple(r) for r in edges}),
    }


def disk_bytes(directory: Path) -> int:
    return sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())


def peak_rss_mb() -> float | None:
    try:
        import resource
    except ImportError:
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def rebuild(engine: str, projection, directory: Path, repeats: int) -> dict:
    times = []
    staging = CACHE / f"staging-{engine}"
    for _ in range(repeats):
        shutil.rmtree(directory, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        _, ms = timed(make(engine, directory).create, projection, staging)
        times.append(round(ms / 1000, 2))
    shutil.rmtree(staging, ignore_errors=True)
    return {"bulk_s": times, "disk_bytes": disk_bytes(directory)}


def upserts(db, projection, seed: int = 7) -> dict:
    """30 transactions of 50 relations: half new pairs, half updates of existing ones."""
    rng = random.Random(seed)
    key = ("ABOUT", "Document", "Concept")
    existing = projection.edges[key]
    docs = [row[0] for row in projection.nodes["Document"]]
    concepts = [row[0] for row in projection.nodes["Concept"]]
    samples = []
    before = db.counts()[1]
    pairs = {(row[0], row[1]) for row in existing}
    added = 0
    for _ in range(30):
        batch = {}
        for row in rng.sample(existing, 25):
            batch[row[0], row[1]] = (*row[:8], "validated", row[9])
        while len(batch) < 50:
            pair = (rng.choice(docs), rng.choice(concepts))
            if pair in pairs or pair in batch:
                continue
            batch[pair] = (*pair, "human", "bench", 1.0, None, "2026-11-01", None, "proposed", None)
        added += len(batch.keys() - pairs)
        pairs |= batch.keys()
        _, ms = timed(db.upsert, key, list(batch.values()))
        samples.append(ms)
    return summary(samples) | {"relations_added_as_expected": db.counts()[1] - before == added}


def search_freshness(db) -> dict:
    word = "zorglubique"
    db.add_node("Concept", ("c:fresh", f"portail {word}", None, "concept", None, "proposed"))
    out = {"visible_after_write": "c:fresh" in db.search(word)}
    _, ms = timed(db.refresh_search)
    out["refresh_ms"] = round(ms, 1)
    out["visible_after_refresh"] = "c:fresh" in db.search(word)
    return out


def algorithms(db, engine: str, run_networkx: bool) -> dict:
    edges, export_ms = timed(db.edge_list)
    out: dict = {"edge_export_s": round(export_ms / 1000, 2), "edges_exported": len(edges)}
    if engine.startswith("duck"):
        try:
            rows, ms = timed(db.native_pagerank)
            out["native_pagerank"] = {"s": round(ms / 1000, 2), "rows": len(rows)}
        except Exception as error:
            out["native_pagerank"] = {"error": str(error)[:300]}
        out["native_louvain"] = "not offered by DuckPGQ"
    if run_networkx:
        import networkx as nx

        graph, ms = timed(nx.Graph, [tuple(edge) for edge in edges])
        del edges
        out["networkx_build_s"] = round(ms / 1000, 2)
        _, ms = timed(nx.pagerank, graph)
        out["networkx_pagerank_s"] = round(ms / 1000, 2)
        communities, ms = timed(lambda: nx.community.louvain_communities(graph, seed=42))
        out["networkx_louvain_s"] = round(ms / 1000, 2)
        out["networkx_communities"] = len(communities)
        out["peak_rss_with_networkx_mb"] = peak_rss_mb()
    return out


def export_import(engine: str, db, directory: Path) -> dict:
    """The engine's own dump and reload, the upgrade path that does not need the records."""
    target = CACHE / f"export-{engine}"
    shutil.rmtree(target, ignore_errors=True)
    try:
        if engine == "ladybug":
            _, ms = timed(db.conn.execute, f"EXPORT DATABASE '{target.as_posix()}'")
        elif engine.startswith("duck"):
            _, ms = timed(db.db.execute, f"EXPORT DATABASE '{target.as_posix()}'")
        elif engine == "relate":
            # No export statement in the binding: the store (WAL + Parquet) is the dump.
            def copy() -> None:
                db._call(db.db.flush)
                shutil.copytree(db.path, target)

            _, ms = timed(copy)
        else:
            target.mkdir(parents=True)
            _, ms = timed(db.db.execute, f"VACUUM INTO '{(target / 'copy.sqlite').as_posix()}'")
    except Exception as error:
        return {"export_error": str(error)[:300]}
    out = {"export_s": round(ms / 1000, 2), "export_bytes": disk_bytes(target)}
    if engine.startswith("duck"):
        import duckdb

        fresh = target.with_suffix(".reimport")
        fresh.unlink(missing_ok=True)
        from fetch_extensions import path_of

        other = duckdb.connect(str(fresh), config={"extension_directory": str(path_of("duckdb"))})
        try:
            other.execute("LOAD duckpgq")
            other.execute("LOAD fts")
            _, ms = timed(other.execute, f"IMPORT DATABASE '{target.as_posix()}'")
            out["import_s"] = round(ms / 1000, 2)
            other.execute("SET active_grammar_extensions = ['duckpgq']")
            rows = other.execute(
                "SELECT count(*) FROM graph_table(g MATCH (a:nodes)-[e:edges]->(b:nodes) "
                "COLUMNS (a.id))"
            ).fetchone()[0]
            out["property_graph_survives_import"] = rows == db.counts()[1]
        except Exception as error:
            out["import_error"] = str(error)[:300]
        finally:
            other.close()
            fresh.unlink(missing_ok=True)
    shutil.rmtree(target, ignore_errors=True)
    return out


def cold(engine: str, size: str, directory: Path) -> dict:
    """First execution of each query in a fresh process (OS file cache not dropped)."""
    # Parameters only: this process's memory is then the engine's, not the projection's.
    params = json.loads((CACHE / f"params-{size}.json").read_text(encoding="utf-8"))
    db = make(engine, directory)
    _, open_ms = timed(db.open)
    out = {"open_ms": round(open_ms, 1)}
    for name, (call, _) in queries(db, params).items():
        try:
            _, ms = timed(call, 1)
            out[name] = round(ms, 1)
        except Exception as error:
            out[name] = f"error: {error}"[:200]
    db.close()
    out["query_process_peak_rss_mb"] = peak_rss_mb()
    return out


def environment() -> dict:
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "ladybug": version("ladybug"),
        "relate": version("relate-db"),
        "duckdb": version("duckdb"),
        "networkx": version("networkx"),
        "sqlite": __import__("sqlite3").sqlite_version,
        "threads": 2,
        "buffer_limit_mb": 512,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=ENGINES, required=True)
    parser.add_argument("--size", choices=("S", "M", "L"), required=True)
    parser.add_argument("--repeats", type=int, default=1, help="bulk rebuild repetitions")
    parser.add_argument("--incremental", type=int, default=0, help="batch size; 0 skips")
    parser.add_argument("--algorithms", action="store_true", help="also run networkx")
    parser.add_argument("--quick", action="store_true", help="10 runs per query (smoke)")
    parser.add_argument("--cold", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    # duckpgq and duckdb_sql share one database.
    family = "duckdb" if args.engine.startswith("duck") else args.engine
    directory = CACHE / "db" / f"{family}-{args.size}"
    if args.cold:
        print(json.dumps(cold(args.engine, args.size, directory)))
        return

    projection = load_or_build(args.size)
    result: dict = {
        "engine": args.engine,
        "size": args.size,
        "environment": environment(),
        "projection": projection.stats,
    }
    print(
        f"{args.engine} {args.size}: {projection.node_count} nodes, "
        f"{projection.edge_count} relations",
        flush=True,
    )
    if args.incremental:
        scratch = CACHE / "db" / f"{family}-{args.size}-incremental"
        shutil.rmtree(scratch, ignore_errors=True)
        _, ms = timed(make(args.engine, scratch).create_incremental, projection, args.incremental)
        check = make(args.engine, scratch)
        check.open()
        counts = check.counts()
        check.close()
        result["incremental"] = {
            "batch": args.incremental,
            "s": round(ms / 1000, 2),
            "disk_bytes": disk_bytes(scratch),
            "counts_match": counts == (projection.node_count, projection.edge_count),
        }
        shutil.rmtree(scratch, ignore_errors=True)
        print(f"  incremental {result['incremental']['s']} s", flush=True)

    (CACHE / f"params-{args.size}.json").write_text(
        json.dumps(projection.params, ensure_ascii=False), encoding="utf-8"
    )
    result["rebuild"] = rebuild(args.engine, projection, directory, args.repeats)
    print(
        f"  rebuild {result['rebuild']['bulk_s']} s, "
        f"{result['rebuild']['disk_bytes'] / 1e6:.1f} MB",
        flush=True,
    )

    cold_run = subprocess.run(
        [sys.executable, __file__, "--engine", args.engine, "--size", args.size, "--cold"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = cold_run.stdout.strip().splitlines()
    result["cold"] = json.loads(lines[-1]) if lines else {"error": cold_run.stderr[-500:]}

    db = make(args.engine, directory)
    db.open()
    result["counts_match"] = db.counts() == (projection.node_count, projection.edge_count)
    result["content"] = content_check(db, projection)
    print(f"  content check {result['content']}", flush=True)
    runs, budget = (10, 10.0) if args.quick else (RUNS, BUDGET_S)
    result["queries"] = measure_queries(db, projection.params, runs, budget)
    result["search_accents"] = {w: len(db.search(w)) for w in ("réunion", "reunion")}
    result["algorithms"] = algorithms(db, args.engine, args.algorithms)
    result["upsert_50"] = upserts(db, projection)
    result["search_freshness"] = search_freshness(db)
    result["export_import"] = export_import(args.engine, db, directory)
    db.close()
    result["peak_rss_mb"] = peak_rss_mb()
    adapter = {"ladybug": "ladybug", "sqlite": "sqlite", "relate": "relate"}.get(
        args.engine, "duckdb"
    )
    source = (HERE / f"adapter_{adapter}.py").read_text(encoding="utf-8").splitlines()
    result["adapter_loc"] = sum(
        1 for line in source if line.strip() and not line.lstrip().startswith("#")
    )
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{args.engine}-{args.size}.json"
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  wrote {out.name}")


if __name__ == "__main__":
    main()
