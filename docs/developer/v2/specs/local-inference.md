# Spec — Local inference (`telcontar[local]`)

Small models run on the user's CPU for the tasks that are repeated on every document. The server holds no
model key (ADR-05), and sending such bulk work through the model of a runtime would cost too much.
Nothing leaves the machine.

*References: specification 6.5, Q-31, ADR-05, ADR-14. Code: `telcontar/core/inference/`,
`telcontar/core/analysis/stages.py`, `telcontar/cli/commands/models.py`. For users: [Local
inference](../../../user-guide/local-inference.md).*

Tier 0 is what exists: two small models, on the CPU. Tier 1 (larger local models, for knowledge units and
summaries) is after 2.0. Embeddings and a reranker do not exist.

## Models and downloads

`telcontar/core/inference/models.toml`, shipped in the package, lists the models:

| Key | Tasks | Model |
|---|---|---|
| `gliner25-multi-int4` | `entities`, `pii` | GLiNER2.5-multi, int4. Kinds: `person`, `organisation`, `date`, `email`, `phone`, `iban` |
| `gliner25-decide-q8` | `classify`, `prequalify` | GLiNER2.5-multi-Decide, int8, classification only |

Both are under Apache-2.0, from Fastino (US) on a Microsoft (US) base.

- **Manifest.** Each model is pinned by a `revision` and by the size and SHA-256 of each file. The entry
  also holds the licence, the publisher, the origin (`chinese_origin`), the measured speed (`docs_per_s`)
  and memory (`ram_mb`), one line of `quality` for the setup wizard, and for the entity model the
  `labels` and a score `threshold` per kind.
- **Producer.** Each value records `tct-tier0/<key>@<version>`. New weights mean a new key or a new
  version.
- **Extra.** `telcontar[local]` adds `onnxruntime`, `tokenizers` and `numpy`; no PyTorch. The weights are
  never in a package.
- **Store.** `<TCT_HOME>/models/<repo, with / as -->/<first 12 characters of the revision>/`. A file
  counts as installed when it has its pinned size; `tct models verify` hashes it again (`missing`,
  `hash_mismatch`).
- **Download.** `tct models pull [KEY...] [--dry-run]`: from `huggingface.co`, or from `[models] mirror`
  (`<mirror>/<repo>/resolve/<revision>/<file>`; a `file://` folder works). It asks for 500 MB free beyond
  the file, writes `<file>.part`, and keeps the file only when its hash is the pinned one.
- **After a failure** an empty `.part` file stays, because telcontar never deletes. Nothing reads it, and
  the next pull overwrites it.
- **Errors.** `model_unavailable` with a `data.reason`: `disk_full`, `download_failed`, `hash_mismatch`,
  `not_installed`, `extra_missing`.
- **Policy.** The machine policy can pin the mirror. `allow.local_inference = false` refuses every
  download (`policy_locked`, ADR-41).
- **Hardware.** `detect()` reads the RAM, AVX2 (Linux only), the free disk, and an NVIDIA GPU (for
  information: tier 0 uses the CPU).

## Routing

`[routing]` in the user's `config.toml` sends each task to `local` or `runtime`. It is set once, never
per document or by a tool.

| Task | Default | Local means |
|---|---|---|
| `entities`, `pii` | `local` | the entity model |
| `pair_presort` | `local` | lexical similarity, no weights. Nothing uses it yet |
| `classify`, `prequalify` | `runtime` | the classifier (opt-in, because its accuracy is lower) |
| `summarise`, `extract_ku` | `runtime` | no local model: falls back to the runtime |

`route(task, config, home)` returns `{task, where, model, warning}` and never raises. When the model, the
extra or the weights are missing, the task falls back to `runtime`, with a warning in the report of the
job.

## Inference

`gliner.py` has two factories. They load `onnxruntime`, `numpy` and `tokenizers` only when called, keep
at most two models in memory, and use the CPU with two threads.

- `entity_extractor(home, key).extract(text, max_windows=...)` returns spans `{kind, start, end, score,
  text}`. A long text is read in windows.
- `classifier(home, key).classify(text, task, labels, descriptions?, budget=512)` returns one logit per
  label.

## Integration points

| Consumer | Uses |
|---|---|
| Analysis, `entities` | the entity model, for the person sidecar |
| Analysis, `classify` | the classifier, for the document type |
| Ventilation, stage 3 | the classifier, one choice per level of the taxonomy |
| Sensitivity (MEC-16) | the person sidecar |

- **Entities.** The stage writes `<hex>.pii.json` for each document, from its **whole** text: a partial
  sidecar would let a name through unmasked. An existing sidecar is kept.
- **Document type.** Written with the source `local_classifier` and the softmax as confidence, when the
  profile has a `type` field and no value of level L2 or better exists. The result points to the
  benchmark for the accuracy.
- **Ventilation.** The labels are the names of the categories; the classifier reads at most 256 tokens.
  Level by level, it keeps the 3 best paths. The confidence of a path is the product of its levels. It
  cannot apply a plan unattended until a calibration measured it ([Safety &
  policy](safety-policy.md#policy-mec-21)).
- **Ledger.** Rows `analyze.entities`, `analyze.classify` and `ventilate.classify`. `local_cpu_minutes`
  counts the tokens as documents of 1,000, over the measured speed of the slowest routed model.
- **Egress.** The stages send nothing out: they write no `egress` row, and local-only mode does not block
  them.

## Acceptance criteria

1. Entities and PII run at 0.2 documents/s or more, at 1,000 tokens on 2 vCPU.
2. Classification is opt-in, and its accuracy is reported.
3. The peak RAM of tier 0 is at most 3 GB.
4. A missing model sends the task to `runtime` and says so, without a crash.

Gate G0 (2026-12-05) replaced the first targets (5 documents/s, a threshold of classification per
language) by the first two criteria: the [POC-3 report](../poc/local-inference.md) showed that they were
out of reach. Criterion 4 is tested in `tests/mcp/test_phase33_acceptance.py`. The others are measured by
`benchmarks.run tier0` ([Testing & validation](testing-validation.md#tier-0-benchmark)). A test with the
real weights runs only when `TCT_TEST_MODELS` is set.

### Measured results (2026-12-13)

`benchmarks.run tier0 --size M --docs 100`, on synthetic corpora (ADR-22), on a Windows 11 ARM64 laptop.
Exact match on (kind, normalised value); 95 % interval in brackets, bootstrap of 500 rounds; speed at
1,000 tokens with 2 threads; memory with both models loaded.

| Corpus | Entities, micro F1 | Entities, macro | PII, micro F1 | PII, macro | Docs/s | Peak MB |
|---|---|---|---|---|---|---|
| `sirh` M | 0.881 (0.848–0.908) | 0.864 | 0.890 (0.874–0.905) | 0.961 | 0.268 | 1456 |
| `household` M | 0.941 (0.934–0.947) | 0.868 | 0.955 (0.945–0.963) | 0.942 | 0.251 | 1978 |
| `labo` M | 0.927 (0.896–0.950) | 0.897 | 0.962 (0.952–0.972) | 0.989 | 0.471 | 1808 |

| F1 per kind | `sirh` | `household` | `labo` |
|---|---|---|---|
| date | 0.911 | 0.979 | 0.983 |
| organisation | 0.795 | 0.673 | 0.750 |
| person | 0.886 | 0.953 | 0.958 |
| email | 1.000 | 1.000 | 1.000 |
| iban | 1.000 | 0.847 | 1.000 |
| phone | 0.957 | 0.967 | 1.000 |

| Other | `sirh` | `household` | `labo` |
|---|---|---|---|
| Calibration error, entities | 0.025 | 0.082 | 0.068 |
| Calibration error, PII | 0.030 | 0.059 | 0.069 |
| Classification accuracy (labels) | 0.240 (9) | 0.510 (8) | 0.390 (7) |

`onnxruntime` 1.32 has a native `win_arm64` wheel. A Snapdragon X laptop reached 0.54 docs/s for entities
in POC-3.
