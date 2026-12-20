# POC-1 — Graph engine

!!! note "Code of this proof of concept"
    The `spikes/` folders this page names were deleted from `develop` (Phase 38, AM10). The code and
    the result files stay at the tag [`g0-spikes`](https://github.com/reboulip/telcontar/tree/g0-spikes).

Code: the scripts this report names (`adapter_*.py`, `bench.py`, `findings.py`, `concurrency.py`, `offline.py`,
`wheels.py`, `report.py`, `smoke.py`) are at the tag `g0-spikes`
([`spikes/graph-engine/`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/graph-engine)); Phase 34
removed them from `develop`. `projection.py`, `relate_checks.py`, `dll_check.py` and `fetch_extensions.py` stay
until AM10. The product's own graph checks are `benchmarks/graph.py` and the Phase 34 acceptance tests.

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

    **Follow-up (2026-12-03): Relate**, the embedded graph engine Neo4j released on 2026-11-11,
    removes the Windows DLLs, the extensions to vendor and the read-only gap, and folds accents;
    it loads as installed and frozen on the Windows runner. Its 3-hop neighbourhood p95 on M is
    346 ms on the Linux host (criterion 300 ms) and 231 ms on the Windows runner; it needs about
    twice LadybugDB's memory on L, and is three weeks old. Proposed: plan B in place of SQLite, not the
    primary engine; check again before AI1. See [Follow-up: Relate](#follow-up-relate-2026-12-03).

    **Windows ARM64 (2026-12-05):** LadybugDB publishes no extension for `win_arm64`, so it has no
    full-text search there. Relate has no `win_arm64` wheel on PyPI, but its sdist builds in CI and
    passes natively. See [Windows ARM64](#windows-arm64-2026-12-05).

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
| Windows x64: the same on a machine without developer tools | works | Windows Sandbox on the maintainer's ARM64 laptop, x64 kit under emulation: engine and `fts` PASS, the three DLLs load from the bundle | PASS (maintainer, G0 book, 2026-12-05) |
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
| Windows without developer tools or OpenSSL (a disposable VM): `ladybug` loads once the two DLLs sit beside `_lbug.pyd`; the vendored `fts` extension loads (it also needs `MSVCP140.dll`) | `uv sync --project spikes/graph-engine`; put the two OpenSSL 3 x64 DLLs in `site-packages/ladybug/`; run `dll_check.py`, then `offline.py` | DONE with the clean-PC kit instead (next rows): PASS (maintainer, G0 book, 2026-12-05) |
| Windows laptop figures for `sirh` M | generate the corpus, then `bench.py --engine ladybug --size M --repeats 3` and the same for `sqlite` and `relate` | DONE on ARM64 for SQLite and Relate (below); LadybugDB not measured on the laptop (no `fts` there) |
| Windows without developer tools: the frozen Relate check passes and loads no DLL from outside Windows and its own folder | run `relate_check.exe` from the `poc1-clean-kit` artifact (G0 dry run) | PASS (maintainer, G0 book, 2026-12-05): three PASS; the only DLL from outside Windows and the bundle is Defender's `MpOav.dll` |
| Windows ARM64 laptop figures for `sirh` M (SQLite and Relate; LadybugDB has no `fts` there) | install the `relate-db-win-arm64` wheel from the ARM64 run, then `bench.py` as above | DONE (maintainer, G0 book, 2026-12-05), see below |
| Windows ARM64 without developer tools: the native frozen Relate check passes | run `relate_check.exe` from the `poc1-clean-kit-arm64` artifact (ARM64 run) | REPORTED DONE (maintainer, G0 book, 2026-12-05); the output was not recorded, the CI run passes natively |

**Maintainer's laptop (Snapdragon X, native ARM64, 2026-12-05), `sirh` M**, 21,981 nodes and 100,385
relations, 0 nodes and 0 relations differing:

| | rebuild (3 runs) | 3-hop p95 | 2-hop p95 | full text p95 |
|---|---|---|---|---|
| SQLite | 0.5 to 0.6 s | 128 ms | 12 ms | 3 ms |
| Relate 1.5.0 | 6.0 to 10.6 s | **160 ms** | 64 ms | 36 ms |

Relate passes the 300 ms criterion with a margin of nearly two on this machine; the 346 ms miss was
specific to the 2 vCPU Linux host. LadybugDB has no figures here because it has no full text on
`win_arm64`. Decision at G0: Relate is the default engine and LadybugDB the fallback (D-01).

### Frozen build on Windows (follow-up, 2026-11-30)

Run [46390979571](https://github.com/reboulip/telcontar/actions/runs/46390979571). A PyInstaller program with `ladybug` 0.23.0, the two OpenSSL DLLs and the vendored
`fts` extension ran on the runner with a `PATH` reduced to Windows folders: the engine and full
text pass, and `libssl-3-x64.dll`, `libcrypto-3-x64.dll` and `MSVCP140.dll` all load **from the
bundle**. The artifact `poc1-clean-kit` (kept 90 days) is that program, to run on a PC without
developer tools; the runner itself is not such a PC. A Python managed by `uv` ships both OpenSSL
DLLs, so the engine also loaded in a `uv` environment without any copy (not checked on a clean PC).

## Follow-up: Relate (2026-12-03)

**Question.** Neo4j released [Relate](https://github.com/relatedb/relate) on 2026-11-11: an
embedded property graph written in Rust, queried with Neo4j Cypher, Apache-2.0, published as a
Neo4j Labs project. Can it hold the graph projection instead of LadybugDB, and what changes?

### Scope

| | LadybugDB 0.23.0 | Relate 1.5.0 (`relate-db`) |
|---|---|---|
| Storage | on disk, columnar; buffer pool, so a graph can exceed memory | **whole graph in memory**; a write-ahead log and Parquet checkpoints on disk |
| Query language | Kuzu dialect of Cypher (`label(r)`, typed node and relation tables) | Neo4j Cypher 25 and GQL; labels, no schema needed |
| Full text, vectors | extensions to download and vendor | built in (Lucene-style analyzers, vector index) |
| Graph algorithms | `algo` extension (does not load) | none |
| Threads (Python) | several connections per database, reads in parallel | a handle works only on the thread that opened it |
| Processes | one writer; a read-only process can open | one writer; a read-only process can open |
| Other surfaces | none | CLI, Bolt, HTTP and MCP server, WebAssembly, Markdown-folder stores, pull and push with Neo4j, an agent skill |
| Licence; backing | MIT; community fork of Kuzu | Apache-2.0; Neo4j Labs ("no SLAs or guarantees around backwards compatibility and deprecation") |
| Age | 0.16.0 to 0.23.0 in seven months | public since 2026-11-04; eight PyPI releases from 1.0.0 (2026-11-11) to 1.5.0 (2026-12-01) |

The in-memory model fits ADR-09: the graph is a projection rebuilt from `.tct/records/`. Its cost
is memory, per open base, in the daemon. The extra surfaces do not serve telcontar. `relate serve
--mcp` is a generic Cypher endpoint without telcontar's guardrails: never expose it beside our
MCP server. The Markdown-folder store overlaps `.tct/records/`, which stays the source of truth.
A pull and push with Neo4j could be an after-2.0 export.

### Protocol

The same projection, queries, harness and host as above (Linux, 2 vCPU). `adapter_relate.py`
(199 lines) implements the adapter interface. The rebuild sends rows as parameters, 5,000 per
statement, with durability set to checkpoints only (the store is rebuildable), then checkpoints.
Each label has a range index on `id`; one full-text index covers the six entry-point labels with
the `standard-folding` analyzer. Every engine call runs on one engine thread owned by the adapter,
because a Python handle is thread-affine: this is how the daemon would use it.
`relate_checks.py` records the behaviours below. CI evidence: run **47104919017**
(`poc-graph-engine`: smoke on `sirh` S, Windows and Ubuntu, Python 3.12 and 3.13, all green) and
run **47104918757** (G0 dry run: `sirh` M on the Windows runner, and the frozen `relate_check.exe`
tried with a `PATH` reduced to Windows folders).

### Results vs go criteria (Relate)

| Criterion | Threshold | Measured | Verdict |
|---|---|---|---|
| Wheels resolve for Windows x64 and Linux x64, Python 3.12 and 3.13 | both | one `abi3` wheel per platform (10.9 MB download, 31 MB unpacked) | PASS |
| Windows x64: engine loads as installed | works | yes, on 3.12 and 3.13, with nothing copied: the module imports only Windows DLLs (`kernel32`, `ntdll`, `bcrypt`, `bcryptprimitives`, `advapi32`) and `python3.dll`; the C runtime is static | PASS |
| Windows x64: frozen, on a machine without developer tools | works | on the runner, `relate_check.exe` passes (engine, folded full text, store reopened); the only DLL loaded from outside Windows and the bundle is Windows Defender's `MpOav.dll`. The runner is not a clean PC | PASS on the runner and in Windows Sandbox (maintainer, G0 book, 2026-12-05) |
| Rebuild of M | < 2 min | 10.6 to 12.3 s (3 runs); L 61 s | PASS |
| Every journey query p95 on M | < 300 ms | Linux host: **346 ms** (3-hop neighbourhood), then full text 108 ms. Windows runner: 231 ms and 55 ms | **FAIL** on the Linux host; borderline |
| Algorithms natively or by a documented path | either | none native; `networkx` on exported edges (export 0.55 s on M) | PASS (by the path only) |
| No blocker in the single-writer model under the daemon | none | works on one engine thread; reads queue behind writes (see below) | PASS, with a cost |

Journey queries, p50 / p95 in ms (row agreement with SQLite: no mismatch on M or L):

| Query | LadybugDB M | Relate M | LadybugDB L | Relate L |
|---|---|---|---|---|
| Neighbourhood, 2 hops | 12 / 18 | 25 / 48 | 44 / 69 | 95 / 205 |
| Neighbourhood, 3 hops | 41 / 57 | 286 / **346** | 166 / 229 | 1,402 / **1,739** |
| Shortest path | 4 / 5 | 1 / 2 | 7 / 11 | 7 / 12 |
| Superseded chain | 0.7 / 1 | 0.4 / 0.5 | 0.7 / 1 | 0.4 / 0.6 |
| Full-text entry points | 4 / 8 | 77 / 108 | 8 / 31 | 385 / **523** |
| Current leads | 0.3 / 0.4 | 0.2 / 0.4 | 0.3 / 0.4 | 0.2 / 0.4 |
| Current documents of a folder | 0.5 / 1 | 0.6 / 1 | 1 / 2 | 2 / 3 |
| Document context | 3 / 13 | 1 / 2 | 3 / 4 | 1 / 1 |
| Who decided | 3 / 5 | 3 / 5 | 9 / 12 | 11 / 15 |

On the Windows runner (G0 dry run, `sirh` M, 3 rebuilds), Relate rebuilds in 5.2 to 6.2 s and
its p95 is 231 ms for 3 hops, 31 ms for 2 hops, 55 ms for full text; LadybugDB gives 3.0 to 3.2 s,
45, 16 and 6 ms; SQLite 0.6 s, 72, 6 and 2 ms. No value differs after a rebuild, for the three.

The 3-hop query uses `ANY SHORTEST` paths, the fastest form found: an application-side search
over Relate took 458 / 627 ms on M. The full-text procedure and the `SEARCH` clause cost the same
(about 72 ms p50 on M); the time grows with the number of hits.

| | LadybugDB | Relate | SQLite |
|---|---|---|---|
| Bulk rebuild M / L | 4.0 s / 12.6 s | 10.9 s / 60.6 s | 0.7 s / 4.3 s |
| Load of M through upserts, batches of 1,000 | 15.4 s | 12.9 s | 1.2 s |
| Database size M / L | 50 / 119 MB | 2.8 / 13.7 MB | 22 / 108 MB |
| Open, fresh process, M / L | 164 / 216 ms | 568 / 2,598 ms (it reads the whole graph) | 1 / 1 ms |
| Peak memory of a query-only process M / L | 535 / 609 MB | 413 / **1,199 MB** | 92 / 345 MB |
| Upsert of 50 relations, p50 / p95 (M) | 14 / 23 ms | 5 / 7 ms | 1 / 10 ms |
| New text searchable | at once | at once | at once |

Concurrency on M (one engine thread; one writer thread and two reader threads submit to it):

| | LadybugDB | Relate | SQLite (WAL) |
|---|---|---|---|
| Read p95, readers alone / with the writer | 7 / 14 ms | 5 / 11 ms | 15 / 15 ms |
| Write batch of 50, p95 / max | 165 / 442 ms | 14 / 27 ms | 7 / 21 ms |
| Read errors; relation count after | 0; exact | 0; exact | 0; exact |
| `kill -9` of a writer, 8 rounds | no acknowledged write lost, no partial batch | same | same |
| Second process, read-write / read-only | refused / allowed | refused / allowed | allowed / allowed |
| Stop a runaway query (200 ms limit) | 216 ms | `set_statement_timeout`, 222 ms | 202 ms |
| Other Python threads run during queries | yes | yes | yes |

The read mix is light. A heavy query holds the engine thread for its whole run: a model query
that hits the 2 s limit blocks the base for 2 s. On Windows (smoke, `sirh` S) the same harness had
no read error and an exact count; its crash rounds prove nothing, as the writer finished before
each kill.

### Behaviours (`relate_checks.py`; Linux, and Windows 3.12 and 3.13 with the same results)

| Check | Result |
|---|---|
| Read-only handle: `CREATE`, `MERGE`, `SET`, `DELETE`, `FOREACH`, `CALL … IN TRANSACTIONS`, index changes, write procedures | all refused; the graph does not change |
| `LOAD CSV` from a file or a URL | refused by default, on read-only **and** writable handles (opt-in by environment variable) |
| Procedures (35 listed) | none reads or writes files, uses the network or loads native code |
| Two statements in one call | refused at parse time |
| `EXPLAIN` before a query | returns its plan-time type (`r`, `w`, `rw`, `s`) without running it; `LOAD CSV` and write procedures are `rw` |
| Still readable | settings (`SHOW SETTINGS`, `dbms.listConfig`), `USE system SHOW DATABASES` |
| Path bounds | unbounded patterns run (the statement timeout bounds them); explicit bounds above 2,000 hops are refused |
| Accents, `standard-folding` index | `reunion` finds `Réunion`, `decision` finds `Décision`, `coeur` finds `Cœur`, `reun*` works |
| Accents, `french` index | no folding: `reunion` misses `Réunion` |
| Handle used from another thread | refused (`thread-affine`) |
| Second writable handle, same process or another | refused (`storage locked`) |
| Read-only handle in the writer's process | opens (434 ms, +62 MB on M) but **does not see writes made after it opened** |
| Home folder | nothing written (empty `HOME`, `USERPROFILE`, `APPDATA`); the embedded API sends no telemetry (only the CLI does) |
| Stores written by 1.0.0, 1.2.0 and 1.4.0 | open in 1.5.0 (store format 5); full text still finds |
| Documentation drift | `Connection.memory_usage()` is documented but missing; `db.checkpoint` is listed but not found |

### What Relate removes, compared with LadybugDB

- Gaps 7 and 8: no OpenSSL DLLs, no `MSVCP140.dll` to ship on Windows; on Linux it needs glibc
  only. AM3 loses its DLL part.
- Gap 4: no extension to vendor, hash and load before writes.
- Gap 3: accent folding is built in. AI6 needs no folded copy.
- Gap 2: the read-only boundary held for every probe, and `EXPLAIN` classifies a query before it
  runs. The daemon has one writable handle, so `graph_query` would run on it: accept a query only
  if `EXPLAIN` says `r`, and keep AI2's allow-list as a second layer.
- Gap 1: rows travel as parameters; there is no CSV dialect to get wrong.
- Gap 6, so far: stores from every 1.x release opened.
- The dialect is Neo4j's, the one most public Cypher examples use.

### Gaps and costs (Relate)

1. **Speed.** The 3-hop neighbourhood fails the criterion on M and takes 1.7 s on L; full text
   takes 108 ms on M and 523 ms on L. Workarounds: two hops in interactive use; entry points from
   the FTS5 index of `state.db` (AH7).
2. **Memory.** The whole graph sits in the daemon's memory for each open base: about 0.4 GB on M,
   1.2 GB on L. Opening reads it all (2.6 s on L). A size cap exists
   (`RELATE_LOGICAL_GRAPH_SIZE_LIMIT`); a larger base needs a laptop with more memory.
3. **One engine thread per base.** Reads queue behind writes and behind each other. A second,
   read-only handle costs another copy and goes stale.
4. **Maturity.** Three weeks of public releases; Neo4j Labs gives no SLA and may deprecate the
   project. Pin exactly, and keep the adapter small.
5. **Rebuild grows faster than size**: 11 s on M, 61 s on L.

### Windows ARM64 (2026-12-05)

The maintainer's laptop for gate G0 runs Windows on ARM64, and `uv sync --project
spikes/graph-engine` fails there. Run
[47552289772](https://github.com/reboulip/telcontar/actions/runs/47552289772)
(`poc-win-arm64.yml`, GitHub's `windows-11-arm` runner) checks both engines natively.

| | LadybugDB 0.23.0 | Relate 1.5.0 |
|---|---|---|
| `win_arm64` wheel on PyPI | yes; it holds its own OpenSSL and `msvcp140` DLLs (`ladybug.libs/`), so it loads as installed | **no** (only macOS, Linux and Windows x64). The sdist (Rust, maturin) builds in 5.8 min with Rust 1.99 or later and LLVM's `clang` (for `ring`) |
| Extensions for `win_arm64` | **none**: `fts`, `algo` and `vector` return HTTP 404 for 0.22.0 to 0.23.1; `INSTALL fts` fails the same way. Upstream issue [LadybugDB#560](https://github.com/LadybugDB/ladybug/issues/560) is open | none needed |
| Full text | **no** | yes, with accents folded |
| Behaviours (`relate_checks.py --offline`) | — | the same as on Linux: read-only boundary, `EXPLAIN` type, accents, one writable handle |
| Frozen, `PATH` reduced to Windows folders | not built (no `fts`) | `relate_check.exe` passes its three steps; the only DLL from outside Windows and the bundle is Windows Defender's `MpOav.dll` |
| `sirh` M, 3 rebuilds | not measured: the adapter stops at the missing `fts` | rebuild 4.3 s; 3-hop neighbourhood p95 **219 ms** (criterion 300 ms); full text 50 ms; no node or relation differs. SQLite on the same runner: 0.6 s, 57 ms, 2 ms |

Result files: [`spikes/graph-engine/results/win-arm64/`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/graph-engine/results/win-arm64) (with the wheel's `ORIGIN.txt`).

DuckDB 2.0.1 has a `win_arm64` wheel, and its `fts` and `duckpgq` extensions install. SQLite's
FTS5 is built in.

The root project also blocks on ARM64. The 1.x dependencies `onnxruntime` 1.20.1 (capped by
`magika` 0.6.3 on Windows) and `httptools` 0.8.0 have no `win_arm64` wheel, so `uv sync` of the
root project fails. `cryptography` 47.0.0 to 50.0.0 have none either: the lock moved to 51.0.1, so
the corpus writers install with `uv run --only-group corpus`.

What it means:

- **Native ARM64 rules out LadybugDB** until it publishes extensions: no full-text search.
- **Relate works natively**, but someone must build its wheel. Until Neo4j publishes one, the
  release build would compile it from the pinned sdist, as `poc-win-arm64.yml` does (Rust in the
  release CI, one more job).
- **An x64 build runs on ARM64 through Windows emulation.** The x64 MSI already passed R-02 on the
  ARM64 laptop. A 2.0 that ships x64 only still runs there, more slowly.

The R-10 figures on the laptop use the wheel from that run (cahier R-10, ARM64 steps).
Decision D-14 of the G0 book asks whether 2.0 ships a native ARM64 build.

### Verdict and proposal

Relate solves the problems that make LadybugDB conditional (Windows DLLs, extensions, read-only
gap, accents), and it loads as installed and frozen on the Windows runner. Its 3-hop neighbourhood
fails the speed criterion on the Linux host and passes narrowly on the Windows runner; it needs
about twice the memory on L, and has no track record yet. **Proposed:** keep LadybugDB as the provisional engine; make Relate the plan B in
place of SQLite, because it keeps the Cypher contract of `graph_query`; keep SQLite tables as the
last resort. The engine is pinned only at AI1 (Phase 34): check both engines again then, with the
Windows figures (R-10), the clean-PC results (R-11) and Relate's next releases. If LadybugDB fails
on a clean PC, switch to Relate with the two workarounds of gap 1. A switch costs one adapter.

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

Follow-up (2026-12-03), to add after it:

> **Relate evaluated (2026-12-03):** Relate 1.5.0 (Neo4j Labs, Apache-2.0) loads without extra DLLs,
> has built-in full text with accent folding, and its read-only handle and `EXPLAIN` contain
> model-written Cypher. On `sirh` M its 3-hop neighbourhood p95 is 346 ms on the Linux host
> (criterion 300 ms) and 231 ms on the Windows runner, and it holds the whole graph in memory
> (1.2 GB for L). **Plan B becomes Relate**, pinned exactly;
> SQLite tables stay the last resort. Both engines are checked again before AI1 pins one.

## Items to amend (Phases 29-38)

| Item | Amendment |
|---|---|
| AI1 | Pin `ladybug==0.23.0`; vendored, hashed `fts`; bulk load with the full CSV dialect and a value check; rebuild on version change; `networkx` for communities and centrality; only the daemon opens the database; add `DECIDED_BY` to the ontology. Added 2026-12-03: before pinning, run this spike again for LadybugDB and Relate (plan B), on Windows too; with Relate, all graph calls of a base run on one engine thread and `graph_query` passes an `EXPLAIN` check (type `r`) |
| AI2 | Replace "write clauses rejected by parsing" with an allow-list parser (single statement, reading clauses only); the 50-string fuzz list adds `LOAD`, `COPY`, `EXPORT`, `IMPORT`, `INSTALL`, `LOAD EXTENSION`, `ATTACH`, `CALL` and stacked statements |
| AI6 | Accent-insensitive entry points: folded text in the graph index, or FTS5 from `state.db` |
| AI7 | "Rebuilt == incremental" compares property values, including empty versus missing |
| AK1 | Graph communities run as a job through `networkx` |
| AM3 | The Windows package carries the `fts` extension, the two OpenSSL DLLs beside the engine and, if the clean-machine check asks for it, `MSVCP140.dll`; the SBOM lists them; the package test imports the engine and loads `fts` |

Specs: `knowledge-model.md` (graph engine and access layer, `DECIDED_BY`) takes the same changes.

## Reproduce

The measurement scripts (adapters, `bench.py`, `findings.py`, `concurrency.py`, `offline.py`,
`wheels.py`, `report.py`, `smoke.py`) were removed from `develop` in Phase 34. Run this at the tag
`g0-spikes` (`git checkout g0-spikes`), from the repository root, with `sirh` M and L generated
(`uv run --no-sync python -m benchmarks.corpusgen --corpus sirh --size M`). On `develop`, the
product's own checks replace them: `uv run python -m benchmarks.run graph` (rebuild time, journey
queries, memory, both engines) and `uv run python -m benchmarks.run dialogue`. Only
`relate_checks.py`, `dll_check.py`, `fetch_extensions.py` and `projection.py` stay in `spikes/graph-engine/`
until AM10.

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
# Relate follow-up (2026-12-03)
$run/relate_checks.py
$run/bench.py --engine relate --size M --repeats 3 --incremental 1000 --algorithms
$run/bench.py --engine relate --size L
$run/concurrency.py --size M --rounds 8 --engines relate
# Windows ARM64 (2026-12-05): .github/workflows/poc-win-arm64.yml on windows-11-arm
```

The recorded runs used `--incremental` for every engine except `duckdb_sql` (same database as
`duckpgq`) and `--algorithms` (`networkx`) for SQLite only. Result files are in
[`spikes/graph-engine/results/`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/graph-engine/results). The CI jobs ran `smoke.py` (workflow `poc-graph-engine.yml`, removed
in Phase 34, present at the tag); their result files are the artifacts of run 46258025790 (kept 14 days,
the run page stays valid).
