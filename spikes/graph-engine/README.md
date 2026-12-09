# POC-1: graph engine (what is left)

Throwaway code. Findings: `docs/developer/v2/poc/graph-engine.md`.

Phase 34 ported what the product needs (the projection rules, the journey queries, the contract
checks) into `telcontar/core/graph/`, `tests/` and `benchmarks/graph.py`, and removed the engine
adapters and measurement scripts. They stay at the tag `g0-spikes`
(`git checkout g0-spikes` for the runbook that reproduces the report's figures).

What stays, until AM10, because the Windows ARM64 job and the clean-PC kit use it:

| File | Content |
|---|---|
| `relate_checks.py` | Relate behaviours: wheels, Windows imports, read-only handle, accents, threads, upgrade |
| `dll_check.py` | Windows only: run-time DLLs the LadybugDB wheel lacks |
| `fetch_extensions.py` | fetches the LadybugDB extensions into `.cache/ext` (the clean-PC kit bundles `fts`) |
| `projection.py` | ground truth to nodes and relations (imported by `relate_checks.py`) |
| `pyproject.toml`, `uv.lock` | the pins the ARM64 job installs with `--locked` |
| `results/` | what the report quotes |

Run from the repository root:

```bash
uv sync --project spikes/graph-engine
uv run --project spikes/graph-engine --no-sync python spikes/graph-engine/relate_checks.py --offline
```

## Windows ARM64

PyPI has no `win_arm64` wheel for `relate-db`, so `uv sync` tries to build it from source. Take
the wheel that `.github/workflows/poc-win-arm64.yml` builds from the pinned sdist instead
(artifact `relate-db-win-arm64`; `ORIGIN.txt` gives its run and hashes):

```powershell
Expand-Archive relate-db-win-arm64.zip spikes\graph-engine\.cache\wheels -Force
uv python install cpython-3.12-windows-aarch64
uv sync --project spikes/graph-engine --python cpython-3.12-windows-aarch64 --no-install-package relate-db
uv pip install --python spikes\graph-engine\.venv --no-index --find-links spikes\graph-engine\.cache\wheels relate-db==1.5.0
```

The environment must use an ARM64 Python: an x64 `uv` picks an x64 Python by default, and the
wheel then fails with "no wheels with a matching platform tag". Delete `spikes\graph-engine\.venv`
first if it exists. Run the scripts with `--no-sync`; if a later `uv sync` of the spike tries to
build `relate-db`, run the two lines above again. LadybugDB publishes no extension for
`win_arm64`. The root project does not install on ARM64 (`onnxruntime` 1.20.1 and `httptools`
0.8.0 have no wheel).
