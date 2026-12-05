# Spec — Local inference (`telcontar[local]`)

Covers specification 6.5 ("Option inférence locale"), Q-31, ADR-14, and the routing setting.
Implemented in Phase 33 (tier 0, routing, model distribution); tier 1 is after 2.0.

## Why

The server holds no model key (ADR-05). Bulk, low-value-per-document tasks — pre-qualification,
classification per taxonomy level, entity and PII detection, duplicate-pair pre-sorting — are too
costly to send through a runtime's LLM at scale. A CPU-only tier does them locally, with no egress.

## Tiers

| Tier | What | Models (candidates; chosen by POC-3) | Runtime | Size | 2.0? |
|---|---|---|---|---|---|
| 0 | entities, PII, zero-shot classification with probabilities, embeddings, reranker | GLiNER2.5-multi (entities, PII); GLiNER2.5-multi-Decide or GLiClass (classification); EmbeddingGemma 300M or Qwen3-Embedding 0.6B; a small multilingual reranker | ONNX Runtime, CPU | ≈ 1 GB | yes, optional, recommended |
| 1 | extraction and graph population: entities and relations, KUs, short summaries, grammar-constrained JSON | 8–16 GB RAM: Qwen3.5 4B, Gemma 4 E4B, Ministral 3 8B, Granite 4.x, Phi-4-mini; 24 GB GPU: larger | llama.cpp, or an existing Ollama / LM Studio via its OpenAI-compatible local endpoint | 3–20 GB | after 2.0 |

Without `telcontar[local]`, every task routes to the runtime LLM (the documented fallback:
costlier, lighter in dependencies).

## Packaging

- `uv tool install "telcontar[local]"` adds `onnxruntime`, `tokenizers`, the GLiNER/GLiClass
  inference code (ONNX exports, no PyTorch at run time) and `numpy`.
- Weights are **not** in the package or installer. `tct models pull [--tier 0]`:
  1. hardware check — RAM, CPU instruction set (AVX2), free disk, GPU presence (informative for
     tier 1) — and proposal of the suitable set;
  2. download from the default source or an **internal mirror** (`models.mirror` setting, or
     enterprise policy);
  3. SHA-256 verification against a manifest shipped in the package;
  4. licence and origin displayed per model; a non-Chinese alternative is listed at each tier
     (enterprise acceptance).
- `tct models list` shows installed models, licence, origin, size; `tct models verify` re-hashes.
- The setup wizard (INT-06) calls the same steps.

## Routing (global, permanent)

```toml
# user config.toml (enterprise policy may lock it)
[routing]
prequalify  = "local"      # local | runtime
classify    = "local"
entities    = "local"
pii         = "local"
pair_presort = "local"
summarise   = "runtime"
extract_ku  = "runtime"
```

- Set once, in settings or by enterprise policy; never decided document by document.
- `local` for a task whose model is not installed falls back to `runtime` with a warning in the
  job report.
- The evaluation set (validated documents) helps choose; every produced field records its
  `producer` (MEC-04), so switching routing later re-produces only what the old producer made.

## Integration points

| Consumer | Uses |
|---|---|
| L1/L2 pre-qualification (`analyze`) | classifier for type, entity extractor for author/organisations |
| Ventilation stage 3 | classifier, one choice per taxonomy level (hierarchical, beam width 3) |
| Bundles | embeddings + reranker to pre-sort candidate pairs ("does B supersede A?") |
| Sensitivity (MEC-16) | PII detection |
| Dialogue entry points | embeddings for alias matching (semantic search proper is after 2.0) |

## Acceptance criteria (Phase 33, on synthetic corpora)

1. Classification accuracy of tier 0 vs ground-truth type ≥ the threshold fixed by POC-3 (per
   language: en, fr, de), with calibrated probabilities (expected calibration error ≤ 0.1).
2. Throughput ≥ 5 documents/s for classification on the CI runner (2 vCPU) with 1,000-token inputs
   (target; recalibrated by POC-3).
3. Peak RAM of tier 0 ≤ 3 GB.
4. A missing model downgrades the task to `runtime` and says so; no crash.

Synthetic text limits these numbers (ADR-22); results are reported as "synthetic".

## G0 amendments (2026-12-05)

- The 5 docs/s target and the per-language classification thresholds are replaced by measured
  floors: entities and PII at least 0.2 docs/s at 1,000 tokens on 2 vCPU. Classification by tier 0
  is opt-in and reports its accuracy; the model-routed default stays (D-04, POC-3).
- The setup wizard shows hardware check, size, measured speed, quality, licence and origin before
  any model download, so the user decides.
- Windows ARM64 runs the same models natively (`onnxruntime` 1.32 has a `win_arm64` wheel):
  0.54 docs/s for entities on a Snapdragon X laptop.
