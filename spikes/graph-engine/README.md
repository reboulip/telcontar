# POC-1: graph engine

Throwaway code. Findings: `docs/developer/v2/poc/graph-engine.md`.

Run everything from the repository root. `sirh` M and L must be in `benchmarks/.cache/corpora/`
(`uv run --no-sync python -m benchmarks.corpusgen --corpus sirh --size M`, same for L). The S
ground truth is committed.

```bash
uv sync --project spikes/graph-engine
run="uv run --project spikes/graph-engine --no-sync python spikes/graph-engine"
export HOME="$PWD/spikes/graph-engine/.cache/home"     # keep engines out of the real home

$run/offline.py                 # downloads the extensions, then checks offline behaviour
$run/wheels.py                  # wheel availability, sizes, native files
$run/dll_check.py               # Windows only: run-time DLLs the wheel lacks
$run/findings.py --upgrade      # behaviours: bulk load, read-only, accents, export, upgrade
for e in sqlite ladybug duckpgq duckdb_sql; do
  $run/bench.py --engine $e --size M --repeats 3 --incremental 1000 --algorithms
  $run/bench.py --engine $e --size L
done
$run/concurrency.py --size M    # builds its own databases from the projection
$run/report.py                  # tables, and row agreement between engines
$run/smoke.py                   # what CI runs, on sirh S
```

| File | Content |
|---|---|
| `projection.py` | ground truth to nodes and relations, with the seeded synthetic fill |
| `adapter_ladybug.py`, `adapter_duckdb.py`, `adapter_sqlite.py` | one engine each, same interface (`common.py`) |
| `bench.py`, `concurrency.py`, `offline.py`, `findings.py`, `wheels.py` | the measurements |
| `results/*.json` | what the report quotes |
| `.cache/` | databases, extensions, projections (ignored by git) |

On a shared host, run the measurements one at a time (`flock /tmp/tct-poc-bench.lock <command>`).
