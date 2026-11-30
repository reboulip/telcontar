# POC-1 — Graph engine

!!! warning "Outcome: provisional — go with workarounds for LadybugDB"

    On Linux, LadybugDB 0.23.0 meets the measurable go criteria: `sirh` M rebuilds in about 4 s,
    the worst journey query p95 is 57 ms, and one writer works with concurrent readers. It needs
    workarounds: full-text search is a separate native extension to vendor, the native algorithm
    extension does not load, bulk load can corrupt data silently with incomplete options, and a
    read-only database is **not** a safe sandbox for model-written Cypher. **On Windows the wheel
    does not load as installed** (CI run 46258025790): it needs two OpenSSL DLLs that it does not
    ship. With the two DLLs copied beside the module, it loads and the smoke passes. A clean
    machine is still to check (maintainer, G0). The SQLite control is faster on most queries and
    has none of these problems; it has no Cypher.

## Question

Which embedded engine holds the graph projection: LadybugDB, DuckDB with DuckPGQ, or SQLite node
and edge tables (ADR-09, Q-07)? Criteria: [Phase 0 proofs of concept](../specs/poc-plan.md).

## Protocol as run and deviations

`spikes/graph-engine/projection.py` turns the `sirh` ground truth into nodes and relations, as a
stand-in for `.tct/records/`. Three adapters expose one interface. `bench.py` rebuilds a
database, runs each journey query 100 times with rotating parameters (68 times for the slowest
DuckPGQ query on L, which hit the 60 s budget), then measures upserts, algorithms and export. Each engine runs in its own process.

| | `sirh` M | `sirh` L |
|---|---|---|
| Documents | 2,000 | 10,000 |
| Nodes | 21,981 | 109,206 |
| Relations | 100,385 | 501,584 |

Every relation carries the properties of the [knowledge model](../specs/knowledge-model.md).
After each bulk load, the stored values are compared with the projection, and the engines' query
results are compared with each other: no node or relation differs, and the journey queries
(full text excepted) return identical rows on M and L.

Deviations from the spec:

- A seeded synthetic fill adds what the ground truth lacks: discovered concepts and their `ABOUT`
  links, minor persons, location history, event links, and the `source`, `confidence` and
  `status` values. Counts are in each result file.
- Relation types added to the core ontology: `DECIDED_BY` (needed for "who decided"), `LEADS`,
  `SUPPLIES`.
- DuckDB is measured twice: `duckpgq` (neighbourhood and path in SQL/PGQ) and `duckdb_sql` (the
  same two queries as an application-side search over SQL).
- SQLite uses an application-side search and `networkx` instead of `igraph`.
- The rebuild loads an in-memory projection. Reading the ground truth and building the projection
  cost another 2 s (M) and 12 s (L), whatever the engine.
- Full text covers node labels and aliases, not fragment text.
- Neighbourhood and path queries follow every relation, with no validity filter, because DuckPGQ
  cannot filter relations inside a path.
- Louvain and PageRank run in `networkx` on the exported edges, once per size.
- The vector index was not exercised.

## Environment and pinned versions

| Item | Value |
|---|---|
| Date | 2026-11-29 |
| Local host (all M and L figures) | Debian 12 container, kernel 6.1, 2 vCPU, 3.7 GB RAM, shared; measurements serialised by a lock; Python 3.12.14; SQLite 3.53.1 |
| CI, Windows | `windows-latest` (Windows Server 2025, 10.0.26100); Python 3.12.10 and 3.13.17; SQLite 3.49.1 and 3.50.4 |
| CI, Linux | `ubuntu-latest` (kernel 7.0 azure, glibc 2.43); Python 3.12.16 and 3.13.18; SQLite 3.54.1 |
| `ladybug` | 0.23.0 (storage version 53), MIT |
| `duckdb` | 2.0.1; `duckpgq` community extension `7e300af593`; `fts` extension `623ee80e0b` |
| SQLite | standard library, FTS5 |
| `networkx` | 3.7 |
| Engine limits | 2 threads; 512 MB buffer (LadybugDB, DuckDB); 256 MB page cache (SQLite) |

The PyPI package is **`ladybug`** (the project README says `pip install ladybug`). The older name
`real_ladybug` stopped at 0.15.3 in April 2026.

CI evidence: GitHub Actions run **46258025790** (workflow `poc-graph-engine`, commit `ae8a465`),
four jobs, all green. A green job means the smoke ran to the end; the results below come from the
files it uploaded. The smoke uses `sirh` S (150 documents) only.

**Not measured:** M and L on Windows; a Windows machine without developer tools; laptop hardware;
cold queries with an empty operating-system cache; vector search.

## Results vs go criteria

| Criterion (LadybugDB) | Threshold | Measured | Verdict |
|---|---|---|---|
| Wheels resolve for Windows x64 and Linux x64, Python 3.12 and 3.13 | both OSes | `uv pip compile --only-binary :all:` succeeds for all four | PASS |
| Install and load on Linux x64 | works | 3.12 locally (all runs below); 3.12 and 3.13 in CI | PASS |
| Windows x64: engine loads as installed | works | **no**, on 3.12 and 3.13: `DLL load failed while importing _lbug` | FAIL |
| Windows x64: engine loads with the two OpenSSL DLLs beside the module | works | yes, on 3.12 and 3.13 in CI; vendored `fts` loads and searches | PASS (workaround) |
| Windows x64: the same on a machine without developer tools | works | not run | PENDING — maintainer (G0) |
| Rebuild of M | < 2 min | 3.8 to 4.1 s (3 runs); L 12.6 s | PASS |
| Every journey query p95 on M | < 300 ms | worst 57 ms (3-hop neighbourhood) | PASS |
| Algorithms natively or by a documented path | either | native: extension does not load; `networkx` on exported edges works | PASS (by the path only) |
| No blocker in the single-writer model under the daemon | none | see Concurrency | PASS |

### Journey queries, p50 / p95 in ms

`sirh` M:

| Query | LadybugDB | DuckPGQ | DuckDB SQL | SQLite |
|---|---|---|---|---|
| Neighbourhood of a concept, 2 hops | 12 / 18 | 110 / 190 | 22 / 30 | 3 / 9 |
| Neighbourhood of a concept, 3 hops | 41 / 57 | 131 / 193 | 60 / 79 | 57 / 81 |
| Shortest path person to knowledge unit | 4 / 5 | 116 / 199 | 23 / 43 | 2 / 4 |
| Superseded chain | 0.7 / 1 | 6 / 10 | 4 / 7 | 0.02 / 0.03 |
| Full-text entry points | 4 / 8 | 37 / 52 | 34 / 52 | 0.5 / 3 |
| Current leads of a work package (`valid_to` empty) | 0.3 / 0.4 | 3 / 5 | 4 / 4 | 0.01 / 0.03 |
| Current documents of a folder | 0.5 / 1 | 4 / 5 | 4 / 6 | 0.1 / 0.2 |
| Document context | 3 / 13 | 16 / 21 | 17 / 21 | 0.2 / 0.2 |
| Who decided, about a concept | 3 / 5 | 22 / 34 | 22 / 30 | 1 / 1 |

`sirh` L (information only; the criteria are on M):

| Query | LadybugDB | DuckPGQ | DuckDB SQL | SQLite |
|---|---|---|---|---|
| Neighbourhood, 2 hops | 44 / 69 | 690 / **1,007** | 66 / 104 | 16 / 37 |
| Neighbourhood, 3 hops | 166 / 229 | 862 / **1,128** | 296 / **390** | 341 / **471** |
| Shortest path | 7 / 11 | 719 / **1,236** | 67 / 103 | 11 / 22 |
| Full-text entry points | 8 / 31 | 40 / 69 | 43 / 70 | 3 / 14 |
| Who decided | 9 / 12 | 37 / 47 | 37 / 50 | 5 / 7 |

First run of a query in a fresh process (M): open takes 164 ms for LadybugDB, 353 ms for DuckPGQ
and 1 ms for SQLite; the slowest first query takes 60 ms, 243 ms and 50 ms.

### Rebuild, size, writes

| | LadybugDB | DuckDB | SQLite |
|---|---|---|---|
| Bulk rebuild M / L | 4.0 s / 12.6 s | 1.9 s / 8.2 s | 0.7 s / 4.3 s |
| Load of M through upserts, batches of 1,000 | 15.4 s | 5.9 s | 1.2 s |
| Database size M / L | 50 / 119 MB | 17 / 75 MB | 22 / 108 MB |
| Upsert of 50 relations, p50 / p95 (M) | 14 / 23 ms | 16 / 24 ms | 1 / 10 ms |
| New text searchable | at once | after an index rebuild (0.3 s M, 1.1 s L) | at once (triggers) |
| Peak memory of a query-only process M / L | 535 / 609 MB | 248 / 485 MB | 92 / 345 MB |
| Adapter size (non-blank lines) | 209 | 254 | 204 |

DuckDB upserts must be one set-based statement: a first version with `executemany` was about 30
times slower.

Algorithms in `networkx`: PageRank 0.8 s and Louvain 3.4 s on M; 2.6 s and 22 s on L, with a
process peak of 803 MB on L. Run them as daemon jobs, not inside a request. DuckPGQ has a native
PageRank (0.1 s on M) and no Louvain.

### Concurrency in one process (M, one writer thread and two reader threads, 15 s per phase)

| | LadybugDB | DuckPGQ | SQLite (WAL) |
|---|---|---|---|
| Read p95, readers alone / with the writer | 7 / 14 ms | 223 / **319** ms | 15 / 15 ms |
| Write batch of 50, p95 / max | 165 / 442 ms | 45 / 73 ms | 7 / 21 ms |
| Read errors; relation count after | 0; exact | 0; exact | 0; exact |
| `kill -9` of a writer, 8 rounds | no acknowledged write lost, no partial batch | same | same |
| Two writer threads | all 20 batches succeed | same | same |
| Second process, read-write | refused | refused | allowed |
| Second process, read-only | **allowed** | refused | allowed |
| Stop a runaway query (200 ms limit) | `set_query_timeout`, 216 ms | `interrupt()`, 203 ms | `interrupt()`, 202 ms |
| Other Python threads run during queries | yes | yes | yes |

LadybugDB's documentation says that a read-write and a read-only `Database` on the same file are
not safe together, yet a second process opens it read-only while the writer holds the lock. Only
the daemon may open the graph.

### Offline use and extensions

Run locally on Linux, then in CI on Ubuntu and on Windows (with the two DLLs in place): the same
results on all three.

| Check | Result |
|---|---|
| LadybugDB full-text and vector search in the wheel | no: extensions, downloaded by `INSTALL` |
| Vendored `fts` file, loaded by path, empty home folder | works; nothing written to the home folder (2.3 MB on Linux, 16.6 MB on Windows) |
| Database with a full-text index, `fts` not loaded | reads work; **inserts into the indexed table fail** |
| LadybugDB `algo` extension | **does not load** on Linux (`libnetworkit.so`, `libarrow.so.2600` not shipped) or on Windows (a dependency is not found) |
| DuckDB `duckpgq` file loaded by path | refused (signature) |
| DuckDB extension folder filled at build time by `INSTALL`, loaded by name | works with auto-install off (`duckpgq` 51.5 MB, `fts` 15.7 MB on Linux) |
| SQLite FTS5 | built in |

### Windows: what the runner showed

The binaries import these libraries at load time, beyond what Windows and the wheel provide
(read from their import tables):

| File | Imports |
|---|---|
| `_lbug.pyd` (wheel) | `libssl-3-x64.dll`, `libcrypto-3-x64.dll` |
| `fts`, `vector` extensions | the same two, and `MSVCP140.dll` |
| `algo` extension | the same, plus `arrow.dll`, `networkit_state.dll`, `VCOMP140.DLL` |
| `_duckdb.pyd` | none |

- **As installed, the engine does not load**, although the runner has OpenSSL installed
  (`C:\Program Files\OpenSSL\bin`, plus Git and others). None of those folders is searched for a
  Python extension, and the DLLs are not in `System32`. CPython ships OpenSSL under other names.
- `dll_check.py` then copied `libssl-3-x64.dll` and `libcrypto-3-x64.dll` from the runner into
  `site-packages/ladybug/`. After that the engine loaded, and `fts` and `vector` loaded too.
  **Every Windows result below was obtained with these two copied DLLs.**
- Upstream issue LadybugDB/ladybug#775 reports the same since 0.19.0; the maintainer closed it as
  intended and suggests installing OpenSSL. On the runner, an installed OpenSSL was not enough.

### CI smoke on `sirh` S (Windows and Ubuntu, Python 3.12 and 3.13)

| Check | Result in all four jobs |
|---|---|
| Stored values after a rebuild, all engines | no node or relation differs |
| Journey query rows, full text excepted | identical across engines; no query fails |
| Behaviours of `findings.py` (bulk load, read-only database, accents, export, DuckPGQ) | the same on Windows as on Linux |
| One writer and two readers in one process | no read error; relation count exact |
| Stop a runaway query | works for all engines |
| Second process while the writer holds the database | LadybugDB: read-write refused, read-only allowed; DuckDB: both refused; SQLite: both allowed |
| `kill` of a writer | no acknowledged write lost, but see below |

The crash rounds prove little here: on the small corpus the writer usually finished before it
was killed. On Windows only one LadybugDB round of six, one DuckPGQ round of six and no SQLite
round of six were killed during writes. The eight-round test on M (Linux, local) is the crash
evidence. Runner timings on this tiny corpus are not quoted as figures.

## Maintainer checks

| Check | How | Status |
|---|---|---|
| Windows without developer tools or OpenSSL (a disposable VM): `ladybug` loads once the two DLLs sit beside `_lbug.pyd`; the vendored `fts` extension loads (it also needs `MSVCP140.dll`) | `uv sync --project spikes/graph-engine`; put the two OpenSSL 3 x64 DLLs in `site-packages/ladybug/`; run `dll_check.py`, then `offline.py` | PENDING — maintainer (G0) |
| Windows laptop figures for `sirh` M | generate the corpus, then `bench.py --engine ladybug --size M --repeats 3` and the same for `sqlite` | PENDING — maintainer (G0) |

### Frozen build on Windows (follow-up, 2026-11-30)

Run [46390979571](https://github.com/reboulip/telcontar/actions/runs/46390979571). A PyInstaller program with `ladybug` 0.23.0, the two OpenSSL DLLs and the vendored
`fts` extension ran on the runner with a `PATH` reduced to Windows folders: the engine and full
text pass, and `libssl-3-x64.dll`, `libcrypto-3-x64.dll` and `MSVCP140.dll` all load **from the
bundle**. The artifact `poc1-clean-kit` (kept 90 days) is that program, to run on a PC without
developer tools; the runner itself is not such a PC. A Python managed by `uv` ships both OpenSSL
DLLs, so the engine also loaded in a `uv` environment without any copy (not checked on a clean PC).

## Gaps and workarounds (LadybugDB)

1. **Bulk load can corrupt values without an error.** `COPY` with only `ESCAPE` set keeps dialect
   detection on. When the first sampled lines have no quotes, later quoted values are split at
   their commas; if the last column is empty, the load succeeds with shifted values. This
   happened in the first runs of this spike and the row comparison found it. Workaround: set
   `AUTO_DETECT=false`, `DELIM`, `QUOTE` and `ESCAPE`, and verify values after a rebuild, not only
   counts.
2. **A read-only database does not contain model-written Cypher.** It still allows `LOAD FROM`
   (read any file), `COPY ... TO` and `EXPORT DATABASE` (write files), `LOAD EXTENSION` by path
   (run native code), `INSTALL` (download; seen in an early probe), `CALL` settings and several
   statements in one string. No setting turns these off. `graph_query` therefore needs an
   **allow-list** parser: one statement made of reading clauses, no `CALL`, a bounded depth. A
   deny-list of write clauses is not enough.
3. **Full text does not fold accents.** With the French stemmer, `reunion` does not find
   `réunion`, and `decision` does not find `décision`. An index takes one stemmer, for a corpus in
   three languages. Workaround: index a folded copy of each text and fold the query; or use the
   FTS5 index of `state.db` (AH7) for entry points.
4. **Extensions.** Ship `fts` (and `vector` later) with the application, pin each file by SHA-256,
   load it before any write. Never call `INSTALL` at run time. Upstream issue
   LadybugDB/ladybug#971 reports published Windows extensions that did not match their release
   and crashed, so test every pair of engine and extension.
5. **Algorithms** run outside the engine, in `networkx`.
6. **Export and import do not work for this schema.** `EXPORT DATABASE` refuses a relation table
   that joins more than one pair of node types. Upgrade by rebuilding from the records. A trivial
   database written by 0.17.1, 0.21.2 or 0.22.3 still opened in 0.23.0, although the storage
   version moved from 41 to 53; do not rely on it.
7. **Windows DLLs.** The application bundle must carry `libssl-3-x64.dll` and
   `libcrypto-3-x64.dll` (OpenSSL 3, Apache-2.0) beside the engine, and then owns their security
   updates. Installing OpenSSL on the machine does not help by itself.
8. **Linux** wheels link to the system `libssl.so.3` and `libcrypto.so.3`.
9. **Churn.** Releases from 0.16.0 to 0.23.0 span seven months. Pin exactly.

Gaps of the other engines: DuckPGQ cannot filter relations inside a path, has no Louvain, is
slower than plain SQL here, passes 300 ms on L and under a concurrent writer, and its full-text
index does not follow writes. SQLite has no graph query language: traversals are application
code, and `graph_query` would need another contract than Cypher.

## Unverified assumptions

- A Windows machine without developer tools: the runner has the Visual C++ runtime, and the
  extensions import `MSVCP140.dll`, which the application may also have to carry.
- The DLL workaround inside the frozen (PyInstaller) application.
- Rebuild time and query latency on Windows at M or L scale.
- Crash safety on Windows (too few writers were killed during writes).
- A Linux distribution with OpenSSL 1.1 only cannot load the wheel.
- The cost of validity filters inside LadybugDB traversals (the syntax works; not benchmarked).
- A graph loaded by upserts holds the same values as a rebuilt one: only counts were compared.
  The adapter sends empty strings for missing values in parameter lists.
- Full-text index behaviour on updates and deletes.
- Vector index quality, speed and offline use.
- Ranking quality of full-text search (not compared).
- Real graphs have the shape of the synthetic one (24 named persons make very dense hubs).

## Proposed ADR update

To add to ADR-09 in `decisions.md`:

> **Phase 0 outcome (POC-1, 2026-11-29):** go with workarounds, provisional until the maintainer
> checks. LadybugDB, package `ladybug` pinned to 0.23.0, with its `fts` extension vendored and
> pinned by SHA-256. On `sirh` M (Linux, 2 vCPU) the rebuild takes 4 s and the worst journey query
> p95 is 57 ms. Algorithms run in `networkx`, because the native `algo` extension does not load.
> Only the daemon opens the database. A read-only database is not a security boundary:
> `graph_query` accepts allow-listed Cypher only. On Windows the wheel loads only when
> `libssl-3-x64.dll` and `libcrypto-3-x64.dll` sit beside it (CI run 46258025790), so the bundle
> carries OpenSSL 3.
> **Plan B changes** from DuckDB + DuckPGQ to SQLite node and edge tables (faster, built in,
> offline; no Cypher). Plan B applies if the engine or its `fts` extension cannot be made to load
> reliably on Windows.
> **Upgrade procedure:** change the pin; fetch the matching extensions and record their hashes;
> run the spike on Windows and Linux; store the engine and storage versions beside the database,
> and rebuild from `.tct/records/` when they differ. Never migrate in place.

Status: Conditional until the check on a Windows machine without developer tools passes, then
Accepted.

## Items to amend (Phases 29-38)

| Item | Amendment |
|---|---|
| AI1 | Pin `ladybug==0.23.0`; vendored, hashed `fts`; bulk load with the full CSV dialect and a value check; rebuild on version change; `networkx` for communities and centrality; only the daemon opens the database; add `DECIDED_BY` to the ontology |
| AI2 | Replace "write clauses rejected by parsing" with an allow-list parser (single statement, reading clauses only); the 50-string fuzz list adds `LOAD`, `COPY`, `EXPORT`, `IMPORT`, `INSTALL`, `LOAD EXTENSION`, `ATTACH`, `CALL` and stacked statements |
| AI6 | Accent-insensitive entry points: folded text in the graph index, or FTS5 from `state.db` |
| AI7 | "Rebuilt == incremental" compares property values, including empty versus missing |
| AK1 | Graph communities run as a job through `networkx` |
| AM3 | The Windows package carries the `fts` extension, the two OpenSSL DLLs beside the engine and, if the clean-machine check asks for it, `MSVCP140.dll`; the SBOM lists them; the package test imports the engine and loads `fts` |

Specs: `knowledge-model.md` (graph engine and access layer, `DECIDED_BY`) takes the same changes.

## Reproduce

From the repository root, with `sirh` M and L generated
(`uv run --no-sync python -m benchmarks.corpusgen --corpus sirh --size M`):

```bash
uv sync --project spikes/graph-engine
export HOME="$PWD/spikes/graph-engine/.cache/home"
run="uv run --project spikes/graph-engine --no-sync python spikes/graph-engine"
$run/offline.py
$run/findings.py --upgrade
$run/wheels.py
for e in sqlite ladybug duckpgq duckdb_sql; do
  $run/bench.py --engine $e --size M --repeats 3 --incremental 1000 --algorithms
  $run/bench.py --engine $e --size L --algorithms
done
$run/concurrency.py --size M --rounds 8
$run/report.py
```

The recorded runs used `--incremental` for every engine except `duckdb_sql` (same database as
`duckpgq`) and `--algorithms` (`networkx`) for SQLite only. Result files are in
`spikes/graph-engine/results/`. The CI jobs run `smoke.py`; their result files are the artifacts
of run 46258025790 (kept 14 days).
