"""One writer plus readers in one process, second processes, kill -9, timeouts and the GIL.

Builds its own databases from the projection. Results go to
``results/concurrency-<size>.json``.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from bench import RESULTS, summary
from engines import make
from projection import CACHE, load_or_build

KEY = ("ABOUT", "Document", "Concept")
ENGINES = ("ladybug", "duckpgq", "sqlite", "relate")


def base_of(engine: str, size: str) -> Path:
    return CACHE / "conc" / f"{engine}-{size}-base"


def build_base(engine: str, size: str, projection) -> None:
    """A database holding exactly the projection, so that relation counts can be predicted."""
    staging = CACHE / "conc" / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(base_of(engine, size), ignore_errors=True)
    make(engine, base_of(engine, size)).create(projection, staging)
    shutil.rmtree(staging, ignore_errors=True)


def fresh_copy(engine: str, size: str, tag: str) -> Path:
    target = CACHE / "conc" / f"{engine}-{size}-{tag}"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(base_of(engine, size), target)
    return target


def new_pairs(projection, count: int = 150_000) -> list[tuple[str, str]]:
    """Seeded (document, concept) pairs that the loaded graph does not hold yet."""
    docs = [row[0] for row in projection.nodes["Document"]]
    concepts = [row[0] for row in projection.nodes["Concept"]]
    taken = {(row[0], row[1]) for row in projection.edges[KEY]}
    count = min(count, (len(docs) * len(concepts) - len(taken)) // 2)
    rng = random.Random(11)
    pairs: list[tuple[str, str]] = []
    while len(pairs) < count:
        pair = (rng.choice(docs), rng.choice(concepts))
        if pair not in taken:
            taken.add(pair)
            pairs.append(pair)
    return pairs


def new_rows(batch: int, pairs: list[tuple[str, str]]) -> list[tuple]:
    """50 relations that exist only once this batch is written."""
    return [
        (*pair, "human", "conc", 1.0, None, "2026-11-01", None, "proposed", None)
        for pair in pairs[batch * 50 : (batch + 1) * 50]
    ]


def read_mix(handle, params: dict, rng: random.Random) -> None:
    choice = rng.randrange(5)
    if choice == 0:
        handle.doc_context(rng.choice(params["document"]))
    elif choice == 1:
        handle.who_decided(rng.choice(params["hub_concept"]))
    elif choice == 2:
        handle.superseded_chain(rng.choice(params["superseding"]))
    elif choice == 3:
        handle.current_folder(rng.choice(params["folder"]))
    else:
        handle.shortest_path(*rng.choice(params["pair"]))


def readers_and_writer(engine: str, directory: Path, projection, seconds: float) -> dict:
    pairs = new_pairs(projection)
    batches = len(pairs) // 50 - 20  # the last 20 are for two_writers
    db = make(engine, directory)
    db.open()
    before = db.counts()[1]
    out: dict = {}
    for phase, writing in (("readers_only", False), ("readers_with_writer", True)):
        stop = threading.Event()
        latencies: list[float] = []
        errors: list[str] = []
        writes: list[float] = []

        def read(seed: int, stop=stop, latencies=latencies, errors=errors) -> None:
            handle = db.reader()
            rng = random.Random(seed)
            while not stop.is_set():
                start = time.perf_counter()
                try:
                    read_mix(handle, projection.params, rng)
                    latencies.append((time.perf_counter() - start) * 1000)
                except Exception as error:
                    errors.append(f"read: {error}"[:200])
            handle.close()

        def write(stop=stop, writes=writes, errors=errors) -> None:
            handle = db.reader()
            batch = 0
            while not stop.is_set() and batch < batches:
                start = time.perf_counter()
                try:
                    handle.upsert(KEY, new_rows(batch, pairs))
                    writes.append((time.perf_counter() - start) * 1000)
                    batch += 1
                except Exception as error:
                    errors.append(f"write: {error}"[:200])
                    break
                time.sleep(0.01)
            handle.close()

        threads = [threading.Thread(target=read, args=(seed,)) for seed in (1, 2)]
        if writing:
            threads.append(threading.Thread(target=write))
        for thread in threads:
            thread.start()
        time.sleep(seconds)
        stop.set()
        for thread in threads:
            thread.join()
        out[phase] = {
            "reads": summary(latencies) if latencies else None,
            "errors": len(errors),
            "error_samples": sorted(set(errors))[:3],
        }
        if writing:
            out[phase]["write_batches"] = summary(writes) if writes else None
            out[phase]["relation_count_consistent"] = db.counts()[1] == before + 50 * len(writes)
    out["two_writers_same_process"] = two_writers(db, pairs)
    out["second_process"] = {mode: second_process(engine, directory, mode) for mode in ("rw", "ro")}
    db.close()
    return out


def two_writers(db, pairs: list[tuple[str, str]]) -> dict:
    """The daemon serialises writes; this records what happens if it did not."""
    errors: list[str] = []
    done = [0]

    def write(offset: int) -> None:
        handle = db.reader()
        for n in range(10):
            try:
                handle.upsert(KEY, new_rows(len(pairs) // 50 - 1 - offset - 2 * n, pairs))
                done[0] += 1
            except Exception as error:
                errors.append(str(error)[:200])
                break
        handle.close()

    threads = [threading.Thread(target=write, args=(offset,)) for offset in (0, 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return {"batches_ok": done[0], "of": 20, "error_samples": sorted(set(errors))[:2]}


def second_process(engine: str, directory: Path, mode: str) -> str:
    run = subprocess.run(
        [sys.executable, __file__, "--role", f"open-{mode}", engine, str(directory)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    text = run.stdout.strip() or run.stderr.strip()
    return text.replace(str(CACHE), "<cache>").replace(str(Path.home()), "<home>")[:200]


def crash_test(engine: str, size: str, projection, rounds: int) -> dict:
    """Kill a writer at a random moment; every acknowledged batch must still be there."""
    directory = fresh_copy(engine, size, "crash")
    db = make(engine, directory)
    db.open()
    expected = db.counts()[1]
    db.close()
    rng = random.Random(3)
    results = []
    next_batch = 0
    total = len(new_pairs(projection)) // 50
    initial = expected
    for _ in range(rounds):
        if total - next_batch < 300:  # a small corpus runs out of new relations: start over
            directory = fresh_copy(engine, size, "crash")
            expected, next_batch = initial, 0
        child = subprocess.Popen(
            [
                sys.executable,
                __file__,
                "--role",
                "writer",
                engine,
                str(directory),
                "--size",
                size,
                "--from-batch",
                str(next_batch),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        first = child.stdout.readline()
        if not first:
            results.append({"writer_failed_to_start": child.wait()})
            break
        time.sleep(rng.uniform(0.05, 1.5))
        child.kill()
        acked = [int(line) for line in (first + child.stdout.read()).split()]
        child.wait()
        try:
            db = make(engine, directory)
            db.open()
            found = db.counts()[1]
            db.close()
        except Exception as error:
            results.append({"acked_batches": len(acked), "reopen_error": str(error)[:250]})
            break
        extra = found - expected - 50 * len(acked)
        results.append({"acked_batches": len(acked), "unacked_relations_found": extra})
        next_batch += len(acked) + 1
        expected = found
    ok = len(results) == rounds and all(
        r.get("unacked_relations_found") in (0, 50) for r in results
    )
    return {"rounds": results, "no_acked_write_lost_and_no_partial_batch": ok}


def timeout_check(engine: str, db) -> dict:
    """Can a runaway read be stopped? ``graph_query`` needs a 2 s bound."""
    if engine == "relate":
        db.set_timeout(0.2)
        slow = "UNWIND range(1,100000) AS i UNWIND range(1,100000) AS j WITH i*j AS k "
        slow += "RETURN count(k % 7)"
        execute = db._rows
        how = "Database.set_statement_timeout"
        timer = None
    elif engine == "ladybug":
        db.conn.set_query_timeout(200)
        slow = "UNWIND range(1,100000) AS i UNWIND range(1,100000) AS j WITH i*j AS k "
        execute = db.conn.execute
        slow += "RETURN count(k % 7)"
        how = "Connection.set_query_timeout"
        timer = None
    else:
        slow = (
            "SELECT count(*) FROM range(100000) a(i), range(100000) b(j) WHERE (i*j) % 7 = 3"
            if engine == "duckpgq"
            else "WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r) "
            "SELECT count(*) FROM r"
        )
        execute = db.db.execute
        how = "interrupt() from a timer thread"
        timer = threading.Timer(0.2, db.db.interrupt)
    start = time.perf_counter()
    if timer:
        timer.start()
    try:
        result = execute(slow)
        if engine == "sqlite":
            result.fetchall()
        outcome = "ran to completion"
    except Exception as error:
        outcome = f"stopped: {type(error).__name__}"
    elapsed = round((time.perf_counter() - start) * 1000)
    if engine == "ladybug":
        db.conn.set_query_timeout(0)
    if engine == "relate":
        db.set_timeout(None)
    return {"mechanism": how, "limit_ms": 200, "outcome": outcome, "elapsed_ms": elapsed}


def gil_check(db, params: dict) -> dict:
    """Share of expected 5 ms ticks another thread gets while traversals run."""
    ticks = [0]
    stop = threading.Event()

    def tick() -> None:
        while not stop.is_set():
            ticks[0] += 1
            time.sleep(0.005)

    thread = threading.Thread(target=tick)
    thread.start()
    start = time.perf_counter()
    i = 0
    while time.perf_counter() - start < 3:
        db.neighbourhood(params["hub_concept"][i % 16], 2)
        i += 1
    elapsed = time.perf_counter() - start
    stop.set()
    thread.join()
    return {"tick_share": round(ticks[0] / (elapsed / 0.0051), 2), "queries": i}


def rss_mb() -> float | None:
    status = Path("/proc/self/status")
    if not status.exists():
        return None
    for line in status.read_text().splitlines():
        if line.startswith("VmRSS:"):
            return round(int(line.split()[1]) / 1024, 1)
    return None


def relate_snapshot_reader(directory: Path) -> dict:
    """Relate only: what a second, read-only handle in the same process costs and sees."""
    from concurrent.futures import ThreadPoolExecutor

    import relate

    out: dict = {"rss_before_mb": rss_mb()}
    writer = make("relate", directory)
    writer.open()
    out["rss_with_writer_mb"] = rss_mb()
    # The reader lives on its own thread, like a second engine thread in the daemon.
    with ThreadPoolExecutor(max_workers=1) as thread:
        start = time.perf_counter()
        reader = thread.submit(relate.Database, str(writer.path), read_only=True).result()
        out["reader_open_ms"] = round((time.perf_counter() - start) * 1000)
        out["rss_with_writer_and_reader_mb"] = rss_mb()
        before = thread.submit(reader.relationship_count).result()
        writer._exec(
            "MATCH (d:Document) WITH d LIMIT 1 MATCH (c:Concept) WITH d, c LIMIT 1 "
            "CREATE (d)-[:ABOUT {status: 'proposed'}]->(c)"
        )
        after = thread.submit(reader.relationship_count).result()
        thread.submit(reader.close).result()
    out["reader_sees_later_write"] = after != before
    writer.close()
    return out


def child(role: str, engine: str, directory: Path, size: str, from_batch: int) -> None:
    db = make(engine, directory)
    if role == "writer":
        pairs = new_pairs(load_or_build(size))
        db.open()
        for batch in range(from_batch, len(pairs) // 50):
            db.upsert(KEY, new_rows(batch, pairs))
            print(batch, flush=True)
        return
    try:
        db.open(read_only=role == "open-ro")
        print(f"opened, sees {db.counts()[1]} relations")
        db.close()
    except Exception as error:
        print(f"refused: {error}".replace("\n", " ")[:200])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", default="M", choices=("S", "M", "L"))
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--engines", nargs="+", default=list(ENGINES), choices=ENGINES)
    parser.add_argument("--role", help=argparse.SUPPRESS)
    parser.add_argument("--from-batch", type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument("rest", nargs="*", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.role:
        child(args.role, args.rest[0], Path(args.rest[1]), args.size, args.from_batch)
        return

    projection = load_or_build(args.size)
    result: dict = {"size": args.size, "seconds_per_phase": args.seconds}
    for engine in args.engines:
        print(engine, flush=True)
        build_base(engine, args.size, projection)
        directory = fresh_copy(engine, args.size, "rw")
        entry = readers_and_writer(engine, directory, projection, args.seconds)
        db = make(engine, directory)
        db.open()
        entry["query_timeout"] = timeout_check(engine, db)
        entry["gil"] = gil_check(db, projection.params)
        db.close()
        entry["crash"] = crash_test(engine, args.size, projection, args.rounds)
        if engine == "relate":
            entry["snapshot_reader"] = relate_snapshot_reader(fresh_copy(engine, args.size, "ro"))
        result[engine] = entry
        print(json.dumps(entry, indent=1)[:2500], flush=True)
        shutil.rmtree(CACHE / "conc", ignore_errors=True)
    RESULTS.mkdir(exist_ok=True)
    suffix = "" if args.engines == list(ENGINES) else "-" + "-".join(args.engines)
    out = RESULTS / f"concurrency-{args.size}{suffix}.json"
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
