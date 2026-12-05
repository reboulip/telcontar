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

## Windows ARM64

PyPI has no `win_arm64` wheel for `relate-db`, so `uv sync` tries to build it from source. Take
the wheel that `.github/workflows/poc-win-arm64.yml` builds from the pinned sdist instead
(artifact `relate-db-win-arm64`; `ORIGIN.txt` gives its run and hashes):

```powershell
Expand-Archive relate-db-win-arm64.zip spikes\graph-engine\.cache\wheels -Force
uv python install cpython-3.12-windows-aarch64
uv sync --project spikes/graph-engine --python cpython-3.12-windows-aarch64 --no-install-package relate-db
uv pip install --python spikes\graph-engine\.venv --no-index --find-links spikes\graph-engine\.cache\wheels relate-db==1.5.0
uv run --only-group corpus python -m benchmarks.corpusgen --corpus sirh --size M
```

The environment must use an ARM64 Python: an x64 `uv` picks an x64 Python by default, and the
wheel then fails with "no wheels with a matching platform tag". Delete `spikes\graph-engine\.venv`
first if it exists.

Run the scripts with `--no-sync`, as above; if a later `uv sync` of the spike tries to build
`relate-db`, run the `uv sync` and `uv pip install` lines above again. LadybugDB publishes no
extension for `win_arm64`, so its adapter cannot search there; `offline.py` records the missing
files. The root project does not install on ARM64 (`onnxruntime` 1.20.1 and `httptools` 0.8.0 have
no wheel), hence `--only-group corpus` for the corpus.
