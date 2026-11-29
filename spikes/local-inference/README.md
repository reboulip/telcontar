# POC-3: tier-0 local inference

Throwaway code for the roadmap item AC6. Findings: `docs/developer/v2/poc/local-inference.md`.

ONNX Runtime on CPU, 2 threads, no PyTorch, one model per process. All quality numbers are
synthetic (ADR-22).

## Files

| File | Content |
|---|---|
| `models.toml` | pinned repository, revision, SHA-256, licence, origin, export provenance |
| `fetch.py` | download from huggingface.co (no token) and verify |
| `labels.toml` | zero-shot label wordings and the entity labels |
| `corpus.py` | ground truth, samples, text extraction cache |
| `gliner_onnx.py` | torch-free GLiNER2.5 (boundary) and GLiClass inference |
| `embed.py` | embedders, rerankers, MinHash / RapidFuzz baselines |
| `bench.py`, `chunks.sh`, `jobs/` | resumable jobs under `flock`, one per line |
| `report.py`, `results/` | metrics from `.cache/runs/` |

## Run

From the repository root (about 5.2 GB of downloads, several hours of CPU on 2 vCPU):

```bash
uv run python -m benchmarks.corpusgen --corpus sirh --size M      # also household, labo
uv sync --project spikes/local-inference -p 3.12
uv run --project spikes/local-inference python spikes/local-inference/fetch.py
for f in 01-fidelity 02-dev-type 03-heldout-type 04-dev-embed 06-entities 07-speed; do
  spikes/local-inference/chunks.sh spikes/local-inference/jobs/$f.txt
done
uv run --project spikes/local-inference python spikes/local-inference/report.py
```

`chunks.sh` holds `/tmp/tct-poc-bench.lock` (override with `TCT_BENCH_LOCK`) for at most about
18 minutes at a time. A job that spends its time budget exits with code 3 and is run again.
Caches (`.cache/`: models, text, raw runs) are not committed. Delete `.cache/runs/` to measure
again.

`jobs/08-not-measured.txt` holds the measurements the Phase 28 run did not make.
