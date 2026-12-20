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

*As built in Phase 33 (see [Implementation](#implementation-phase-33-ah4)); where this page differs,
the code is the rule:* `tct models pull` has no `--tier` option (only tier 0 exists; it takes model
keys, `--dry-run` and `--json`) and proposes no set: it downloads the models you name (default: all
of the manifest) and prints a RAM warning. The hardware check reads RAM, AVX2 (Linux only), free disk
and an NVIDIA GPU. The mirror is `[models] mirror` in the user's `config.toml`; the machine policy can
pin it, and `allow.local_inference = false` refuses every download (`policy_locked`, ADR-41). The manifest holds two models, not the candidate list of the tiers
table, and no embedding or reranker model exists. The `entities`, `pii` and `pair_presort` tasks are
routed `local` by default (G0), the others `runtime`. `pair_presort` has no consumer yet.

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

*Implemented in Phase 33.* Criterion 4 is tested in `tests/mcp/test_phase33_acceptance.py`: the
`sirh` analysis runs with no model installed, and its result carries the "used the runtime" warning.
A second test, gated by `TCT_TEST_MODELS` (a `TCT_HOME` that holds the weights; the test links its
`models` folder into a test home), runs the real tier-0 entity model through `kb.analyze` and checks
the person sidecar. The measured criteria (accuracy, docs/s, RAM) are the job of
`benchmarks.run tier0`, not of the test suite; see
[Testing & validation](testing-validation.md#tier-0-benchmark-phase-33-ah11).

### Measured results (AH12, 2026-12-13, synthetic)

`benchmarks.run tier0 --size M --docs 100` on the three corpora, on a Windows 11 ARM64 laptop (about
30 minutes in all). Model `gliner25-multi-int4` for entities and PII, thresholds of the manifest
(fitted on S), exact match on (kind, normalised value), bootstrap of 500 rounds (95 % interval).
Docs/s is at 1,000 tokens with 2 threads; peak RSS is with both models. The run is to be repeated
after AH4b swaps the models.

| Corpus | Entities micro F1 | Entities macro | PII micro F1 | PII macro | Docs/s | Classification accuracy (opt-in) | Peak RSS MB |
|---|---|---|---|---|---|---|---|
| `sirh` M | 0.881 (0.848–0.908) | 0.864 | 0.890 (0.874–0.905) | 0.961 | 0.268 | 0.240 (9 labels) | 1456 |
| `household` M | 0.941 (0.934–0.947) | 0.868 | 0.955 (0.945–0.963) | 0.942 | 0.251 | 0.510 (8 labels) | 1978 |
| `labo` M | 0.927 (0.896–0.950) | 0.897 | 0.962 (0.952–0.972) | 0.989 | 0.471 | 0.390 (7 labels) | 1808 |

| F1 per kind | `sirh` | `household` | `labo` |
|---|---|---|---|
| date | 0.911 | 0.979 | 0.983 |
| organisation | 0.795 | 0.673 | 0.750 |
| person | 0.886 | 0.953 | 0.958 |
| email | 1.000 | 1.000 | 1.000 |
| iban | 1.000 | 0.847 | 1.000 |
| phone | 0.957 | 0.967 | 1.000 |

Expected calibration error (`sirh` / `household` / `labo`): entities 0.025 / 0.082 / 0.068, PII
0.030 / 0.059 / 0.069. The floor of 0.2 docs/s is met on all three, and peak RAM is under the 3 GB
of criterion 3.

## Implementation (Phase 33, AH4)

*Implemented in `telcontar/core/inference/` and `telcontar/cli/commands/models.py`. Only the two
models G0 chose exist; embeddings, the reranker and tier 1 do not. The only caller of the stages is
the `kb.analyze` job (AH5, see "Local stages in analyze" below).*

- **Manifest** (`manifest.py`, `models.toml` shipped in the package). One `[[model]]` per model,
  pinned by `revision` and by the SHA-256 and size of each file. Fields: `key`, `version`, `arch`,
  `tasks`, `repo`, `revision`, `licence`, `publisher`, `base_model`, `base_publisher`,
  `chinese_origin`, `quantisation`, `provenance`, `docs_per_s` (measured on the 2 vCPU host at
  1,000 tokens), `ram_mb` (peak, the model alone), `files`, and for the entity model `labels` (a model
  label to the kind telcontar records) and `thresholds` (a score floor per kind). The producer string
  is `tct-tier0/<key>@<version>`; changing weights means a new key or version. Two models:

  | Key | Tasks | Notes |
  |---|---|---|
  | `gliner25-multi-int4` | `entities`, `pii` | GLiNER2.5-multi, int4; kinds `person`, `organisation`, `date`, `email`, `phone`, `iban` |
  | `gliner25-decide-q8` | `classify`, `prequalify` | GLiNER2.5-multi-Decide, int8, classification path only |

  Both are Apache-2.0, from Fastino (US) on a Microsoft (US) base, `chinese_origin` false.
- **Store** (`store.py`). Weights live under `<TCT_HOME>/models/<repo with / as -->/<revision[:12]>/`. A
  file counts as installed when it has its pinned size (cheap: routing uses it); `verify` re-hashes
  and reports `missing` or `hash_mismatch`. `pull` downloads from `huggingface.co` or from
  `[models] mirror` (laid out as `<mirror>/<repo>/resolve/<revision>/<file>`; a `file://` folder
  works), checks the free disk (the file size plus 500 MB), downloads to `<file>.part`, and keeps the
  file only if its SHA-256 is the pinned one. A failed download or a bad hash leaves an **empty**
  `.part` file, not a deleted one (the never-delete rule); the next pull overwrites it and no code
  reads it as a model. Failures are `model_unavailable` with `data.reason` `disk_full`,
  `download_failed` or `hash_mismatch` (the other reasons are `not_installed` and `extra_missing`).
- **Hardware** (`hardware.py`). `detect(where)` reads the RAM, AVX2 (from `/proc/cpuinfo`, so unknown
  on Windows and macOS), the free disk and the presence of an NVIDIA GPU (informative; tier 0 uses
  the CPU only).
- **Routing** (`routing.py`). `route(task, config, home)` returns `Route {task, where, model,
  warning}`. Tasks: `prequalify`, `classify`, `entities`, `pii`, `pair_presort`, `summarise`,
  `extract_ku`. A task set to `runtime` runs on the runtime. `pair_presort` set to `local` needs no
  weights (lexical similarity). A task set to `local` with no model in the manifest, with the `local`
  extra missing, or with weights not installed, falls back to `runtime` with a `warning`; routing
  never raises. Settings are the typed `[routing]` and `[models]` tables of the user's
  `config.toml`; no tool argument changes them. The defaults are the G0 choices: `entities`, `pii`
  and `pair_presort` `local`; `prequalify`, `classify`, `summarise` and `extract_ku` `runtime`.
- **Inference** (`gliner.py`). `entity_extractor(home, key)` gives an `EntityExtractor` whose
  `extract(text)` returns spans `{kind, start, end, score, text}` (offsets into the text given; the
  per-kind thresholds of the manifest apply; a long text is read in windows). `classifier(home, key)`
  gives a `Classifier` whose `classify(text, task, labels, descriptions?, budget=512)` returns one
  logit per label. Both factories keep at most two models loaded (`lru_cache`) and import
  `onnxruntime`, `numpy` and `tokenizers` lazily. They raise `model_unavailable` when the extra or
  the weights are missing. Sessions use the CPU provider with 2 threads.
- **Packaging.** The extra is `telcontar[local]` = `onnxruntime>=1.22`, `tokenizers>=0.21`,
  `numpy>=2`; `tokenizers` and `numpy` are also in the dev and test groups, so the stages' unit
  tests run with fakes. A test with the real weights runs only when `TCT_TEST_MODELS` is set.
  Since Phase 36 `numpy` is also a main dependency (the MinHash of the bundle candidates).
- **CLI.** `tct models list|pull|verify` (see [Daemon and CLI](daemon-cli.md#cli-tct)).
  They need no base and no daemon.
- **Benchmark** (AH11). `uv run --extra local python -m benchmarks.run tier0` measures quality
  (F1, calibration, bootstrap interval), speed (docs/s at 1,000 tokens, 2 threads), classification
  accuracy (opt-in) and peak RAM of both models; it exits 1 below 0.2 docs/s for entities and PII.
  See [Testing & validation](testing-validation.md#tier-0-benchmark-phase-33-ah11).
- **Local stages in analyze** (AH5, `telcontar/core/analysis/stages.py`; `LocalStages` reads the
  routes once per job). *Entities:* when `entities` is routed `local` and the model runs, the stage
  writes the person sidecar `<hex>.pii.json` of each document from its **whole** text (every window:
  a partial sidecar would let a name through unmasked); `EntityExtractor.extract(text,
  max_windows=...)` takes a window limit for this. A sidecar that already exists is kept. *Classify*
  (opt-in, `classify = "local"`): the stage writes the document `type` with source
  `local_classifier` (the softmax of the logits as confidence) when the profile has a `type` field and
  no value of level L2 or better exists; the result carries a warning that points to
  `python -m benchmarks.run tier0` for the accuracy. A model or extra that is missing falls back to
  the runtime with the routing warning in the job result. Each stage writes ledger rows
  (`analyze.entities`, `analyze.classify`; producer `tct-tier0/<key>@<version>`) and its token work
  gives `local_cpu_minutes` (the tokens counted as documents of 1,000 tokens, over the `docs_per_s`
  of the slowest routed model).
- **Ventilation stage 3** (Phase 35, AJ4; `LocalStages.category_path`, called by the `placement`
  job). Same routing and opt-in as *Classify*. The labels are the category **names** only; the
  classifier reads at most 256 tokens of the text. Level by level it keeps the 3 best paths; the
  confidence of a path is the product of the softmax of its levels. One ledger row
  `ventilate.classify` per document read. The classifier is not trusted to apply a plan unattended
  until a calibration measured it (see [Safety and policy](safety-policy.md#policy-mec-21)).
- **Egress.** The local stages send nothing out: they write no `egress` row, and local-only mode
  does not block them. See [Safety and policy](safety-policy.md#egress-dep-03).

## G0 amendments (2026-12-05)

- The 5 docs/s target and the per-language classification thresholds are replaced by measured
  floors: entities and PII at least 0.2 docs/s at 1,000 tokens on 2 vCPU. Classification by tier 0
  is opt-in and reports its accuracy; the model-routed default stays (D-04, POC-3).
- The setup wizard shows hardware check, size, measured speed, quality, licence and origin before
  any model download, so the user decides. *Implemented in Phase 37 (AL5a):* the `quality` field of
  `models.toml` (`ModelEntry.quality`, a one-line string, empty when not measured) holds the figure
  the wizard shows: the entities model "entity micro-F1 0.88 (French), 0.92 to 0.94 (English), 0.96
  (German) on synthetic corpora (POC-3)", and the decide model "document type macro-F1 0.86 (German
  labels), 0.71 and 0.43 (English labels) on synthetic corpora (POC-3): weak on types that differ
  by function". See [Integration & deployment](integration-deployment.md#setup-wizard-int-06-phase-37).
- Windows ARM64 runs the same models natively (`onnxruntime` 1.32 has a `win_arm64` wheel):
  0.54 docs/s for entities on a Snapdragon X laptop.
