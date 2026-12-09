# POC-3 — Tier-0 local inference

!!! warning "Outcome: Go with workarounds — provisional"
    Entity and PII extraction pass on quality. Type classification passes in German only. No
    model reaches 5 documents/s on 2 vCPU. Tier 0 stays optional; document type routes to
    `runtime` by default. All quality numbers are **synthetic (ADR-22)**. On the maintainer's
    laptop (Snapdragon X, native ARM64) throughput is in line with the GitHub Windows runner:
    0.54 docs/s for entities and 0.68 for classification at 1,000 tokens.

## Question

Can CPU-only models run by ONNX Runtime do tier-0 work (entities, PII, document type, category,
near-duplicate pre-sort) well and fast enough to be recommended (ADR-14, Q-31)?

## Protocol as run and deviations

Code: [`spikes/local-inference/`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/local-inference) (tag `g0-spikes`; the folder was removed from `develop` in Phase 33). It was a standalone uv project, no PyTorch, 2 threads, one model per
process, runs serialised with `flock`. The GLiNER2.5 prompt and decoding are a port of
`gliner2` 2.2.0. Every repository was checked on the Hugging Face API, is ungated, and is pinned
by revision and SHA-256 in [`models.toml`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/local-inference/models.toml).

The product keeps the two chosen models, the prompt and the decoding in
[`telcontar/core/inference/`](https://github.com/reboulip/telcontar/tree/develop/telcontar/core/inference)
(pinned manifest `models.toml`, `gliner.py`, `store.py`) and a quality and speed harness in
[`benchmarks/tier0.py`](https://github.com/reboulip/telcontar/blob/develop/benchmarks/tier0.py). The harness
samples documents in another order and uses the ground-truth document types as labels, with 512
sub-tokens, so its figures are not comparable with the tables below. The rest (label wordings, the
embedding and reranker runs, temperature scaling, the fidelity test of int4 against fp32, the
regular-expression baseline, speed at 128, 256 and 512 tokens) exists only at the tag.

Wording, temperature and entity thresholds were chosen on S (dev) and frozen for M (held-out).

| Measurement | Sample |
|---|---|
| Type, wording choice | S, about 60 documents per corpus |
| Type, held-out | M, 600 per corpus (599 to 601) |
| Category | S only, about 60 per corpus |
| Entities and PII | S 39–40 per corpus (thresholds); M 148–151 per corpus |
| Quantisation fidelity | 90 documents (type), 32 documents (entities) |
| Pair pre-sort | S, all unique documents (135–136, 29 queries); `sirh` M 600 (baselines only) |
| Speed | 3 to 10 inputs of a fixed token length |

Deviations from the [protocol](../specs/poc-plan.md#poc-3-tier-0-local-inference):

- **GLiNER2.5 multi is a 4-bit weight-only file**, not int8: no int8 split-encoder export was
  found. Decide is 8-bit weight-only. All exports are third-party re-exports.
- **Category on M, input-length curve (128 / 512) and reranker accuracy were not run.**
- **Embeddings:** the lexical baselines saturate the pair task, so the long runs were stopped.
  `e5-small` and Granite cover S; EmbeddingGemma covers `sirh` S only; Qwen has speed only.
- Document type and category are read from at most 256 sub-tokens of the document start.
- Entities are scored per document as a set of (kind, normalised surface), 256-sub-token windows.
- `.eml` is parsed with the standard library; `.txt`, `.md`, `.csv` are read as UTF-8.
- Some unlocked result analysis ran at low priority beside a few timed jobs.

## Environment and pinned versions

| Item | Value |
|---|---|
| Host | Linux x86_64 container, Intel with AVX2 (no AVX-512), 2 vCPU, 3.7 GB RAM |
| Python | 3.12.14 |
| `onnxruntime` / `tokenizers` / `numpy` | 1.32.0 / 0.23.3 / 2.5.5 |
| `markitdown` / `lxml` / `rapidfuzz` | 0.1.6 / 6.1.1 / 3.14.6 |

### Models

| Role | Repository (ONNX file used) | Licence | Publisher; base model | MB |
|---|---|---|---|---|
| entities, PII | `florian-h05/gliner2.5-multi-v1-onnx-int4` | Apache-2.0 | Fastino (US); mDeBERTa-v3, Microsoft | 258 |
| type, category | `idemio-ug/gliner2.5-multi-decide-onnx` (q8) | Apache-2.0 | Fastino (US); mDeBERTa-v3, Microsoft | 365 |
| embedding | `ibm-granite/granite-embedding-97m-multilingual-r2` (uint8) | Apache-2.0 | IBM (US) | 124 |
| embedding | `intfloat/multilingual-e5-small` (int8) | MIT | intfloat; MiniLM, Microsoft | 135 |
| embedding | `onnx-community/embeddinggemma-300m-ONNX` (q8) | **Gemma terms** | Google (US) | 330 |
| embedding | `onnx-community/Qwen3-Embedding-0.6B-ONNX` (int8) | Apache-2.0 | **Alibaba (CN)** | 625 |
| reranker | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (uint8) | Apache-2.0 | sentence-transformers; MiniLM, Microsoft | 136 |
| reranker | `onnx-community/bge-reranker-v2-m3-ONNX` (int8) | Apache-2.0 | **BAAI (CN)** | 588 |
| comparison | `cnmoro/gliclass-x-base-onnx` (fp32, int8) | Apache-2.0 (base) | Knowledgator (UA); mDeBERTa-v3 | 1,137 / 357 |
| reference | `DanKau/gliner2.5-multi-v1-onnx` (fp32) | Apache-2.0 | as GLiNER2.5 multi | 1,137 |

EmbeddingGemma cannot be a default: its licence is not Apache, MIT or BSD.

### Not measured

| What | How to run it (at tag `g0-spikes`; job lines in `jobs/08-not-measured.txt`) |
|---|---|
| Category on M | `bench.py classify --target category --size M --n 600` |
| Type at 128 and 512 sub-tokens | `bench.py classify --tokens 128` (and `512`) |
| Reranker accuracy | `bench.py rerank --model … --first granite-97m-uint8` |
| EmbeddingGemma (`household`, `labo`) and Qwen on S | `bench.py embed --model … --size S` |
| Embeddings on M; baselines on `household` and `labo` M | `bench.py embed --size M --n 600` |
| Decide q8 against its fp32 export | add the fp32 repository to `models.toml` first |
| GLiNER2 PII fine-tune | span architecture, no usable ONNX export found; not run |
| Windows, any other CPU, the maintainer's laptop | see maintainer checks |

## Results vs go criteria

All values synthetic (ADR-22).

| Criterion | Threshold | Measured | Verdict |
|---|---|---|---|
| Type macro-F1, German (`labo`, M, n=395) | ≥ 0.8 | 0.89 | PASS |
| Type macro-F1, French (`sirh`, M, n=497) | ≥ 0.8 | 0.38 | FAIL |
| Type macro-F1, English (`household`, M, n=599) | ≥ 0.8 | 0.71 | FAIL |
| Type macro-F1, English (`labo`, n=206; `sirh`, n=103) | ≥ 0.8 | 0.77; 0.59 | FAIL |
| Entity micro-F1, per language (M) | ≥ 0.7 | fr 0.88; en 0.92–0.94; de 0.96 | PASS |
| Classification throughput, 1,000-token input | ≥ 5 docs/s | 0.13 docs/s (0.70 at 256) | FAIL |
| Entity throughput, 1,000-token input | ≥ 5 docs/s | 0.20 docs/s | FAIL |
| Peak RAM, four chosen models loaded and used | ≤ 3 GB | 1.6 GB | PASS |
| Calibration after temperature scaling (type, M) | ECE ≤ 0.1 | 0.040 / 0.075 / 0.047 | PASS |
| Throughput on the maintainer's laptop | report | native ARM64: classification 0.68 (1,000 tokens) and 3.9 docs/s (256 tokens), entities 0.54 docs/s; x64 emulated: 0.12, 0.42 and 0.38 | REPORTED (maintainer, G0 book, 2026-12-05) |

### Document type

| Corpus (M) | n | Macro-F1 [95 % CI] | Accuracy | ECE raw → scaled | Wording | Main confusion |
|---|---|---|---|---|---|---|
| `sirh` | 600 | 0.43 [0.40, 0.47] | 0.38 | 0.048 → 0.040 | English | working document → other (92) |
| `household` | 599 | 0.71 [0.67, 0.73] | 0.72 | 0.071 → 0.075 | English | other → tax (32) |
| `labo` | 601 | 0.86 [0.83, 0.88] | 0.81 | 0.110 → 0.047 | German | dataset → other (41) |

- Wording matters a lot: on `labo` S, German labels give 0.86 against 0.57 with English labels.
  On `sirh` S, French labels give 0.40 against 0.41, and label descriptions give 0.23.
- On the same 30 documents per corpus (`sirh` / `household` / `labo`, English labels):
  Decide q8 0.46 / 0.75 / 0.57; GLiClass fp32 0.23 / 0.45 / 0.33. GLiNER2.5 multi (non-Decide)
  scored 0.35 / 0.68 / 0.42 (59, 30, 29 documents).
- `sirh` types differ by function (steering-committee against workshop slides, draft against
  working document). The first 256 sub-tokens and a label name do not separate them.

**Category** (taxonomy level 1, S only, about 60 documents): macro-F1 0.16 (`household`),
0.24 (`sirh`, best wording), 0.34 (`labo`, German). Not usable.

### Entities and PII

| Corpus (M) | n | Micro-F1 [95 % CI] | Precision / recall | PII recall: person, email, phone, IBAN |
|---|---|---|---|---|
| `sirh` | 151 | 0.89 [0.88, 0.90] | 0.89 / 0.89 | 0.92, 1.00, 1.00, 0.75 (12) |
| `household` | 148 | 0.94 [0.94, 0.95] | 0.93 / 0.96 | 0.95, 1.00, 1.00, 1.00 (36) |
| `labo` | 149 | 0.94 [0.93, 0.96] | 0.91 / 0.98 | 0.96, 1.00, 1.00, 1.00 (7) |

- Organisation is the weak kind (0.67 on `household` with S thresholds).
- Regex baseline recall: email 1.00; IBAN 1.00; phone 0.84 to 1.00. Regex IBAN precision was
  1.00; the model's IBAN precision was 0.61 on `household`. A regex finds no person names.
- Per-kind thresholds from S: person 0.2, organisation 0.85, date 0.5, email 0.2, phone 0.35,
  IBAN 0.75.

### Near-duplicate and version pre-sort

| Pool | Model | Recall@10 | MAP |
|---|---|---|---|
| S, three corpora | MinHash (word 5-grams), RapidFuzz | 1.00 | 1.00 |
| S, three corpora | `e5-small`, Granite | 1.00 | 1.00 |
| `sirh` S | EmbeddingGemma | 1.00 | 1.00 |
| `sirh` M, 600 documents, 200 queries | MinHash, RapidFuzz | 1.00 | 1.00 |

No embedder can add the required +10 points: planted near-duplicates and versions are lexically
easy. Exact duplicates are removed first (hashing).

### Speed and memory (2 threads)

| Model | Task, input tokens | Docs or pairs/s | Peak RSS | Load |
|---|---|---|---|---|
| Decide q8 | type, 256 | 0.70 | 1.0 GB | 4.4 s |
| Decide q8 | type, 1,000 | 0.13 | 1.5 GB | 4.1 s |
| GLiNER2.5 multi int4 | entities, 1,000 | 0.20 | 0.9 GB | 3.9 s |
| `e5-small` | embed, 512 | 2.6 | 0.6 GB | 1.6 s |
| Granite | embed, 512 | 1.6 | 0.4 GB | 2.3 s |
| EmbeddingGemma | embed, 512 | 0.51 | 1.5 GB | 2.8 s |
| Qwen3 0.6B | embed, 512 | 0.18 | 1.2 GB | 4.5 s |
| mMiniLM | rerank, 512 | 2.3 | 0.6 GB | 1.9 s |
| bge v2-m3 | rerank, 512 | 0.27 | 1.3 GB | 4.3 s |

On whole documents, entity extraction took 3 to 7 s per document (M means): about 2,000
documents need 2 to 4 hours.

### Chosen models

| Task | Chosen | Non-Chinese alternative | Note |
|---|---|---|---|
| entities, PII | GLiNER2.5 multi int4 | already non-Chinese; fp32 of the same model | with regex for email, phone, IBAN |
| type, category (opt-in) | GLiNER2.5 multi-Decide q8 | already non-Chinese; GLiNER2.5 multi int4 | not the default route |
| pair pre-sort | no model: MinHash | — | |
| embedding (alias matching) | Granite 97m uint8 | already non-Chinese; `e5-small` | quality for aliases not measured |
| reranker | none in 2.0 | mMiniLM (Chinese option: bge v2-m3) | accuracy not measured |

Download size: 0.62 GB for entities and classification; 0.88 GB with embedder and reranker.

## Maintainer checks

| Check | How | Status |
|---|---|---|
| Docs/s on the maintainer's laptop | at tag `g0-spikes`: `fetch.py gliner25-decide-q8 gliner25-multi-int4`, then `bench.py speed` for the three tier-0 jobs of `jobs/07-speed.txt` (`chunks.sh` needs Linux) and `report.py speed`; with the product, `tct models pull` then `python -m benchmarks.run tier0` | DONE (maintainer, G0 book, 2026-12-05), see below |

Windows runner figures (4 vCPU class, two runs on 2026-11-30, the last being [46390979571](https://github.com/reboulip/telcontar/actions/runs/46390979571)), documents per
second: classification 0.50 and 0.78 at 1,000 tokens, 2.6 and 4.2 at 256 tokens; entities 0.49 and
0.92 at 1,000 tokens. The benchmark's memory probes were Unix-only until then.

**Maintainer's laptop (2026-12-05).** Snapdragon X X1P64100 (10 cores, 3.4 GHz), 15.6 GB of memory,
Windows on ARM64. Documents per second, same three jobs as above:

| Python | classification, 1,000 tokens | classification, 256 tokens | entities, 1,000 tokens |
|---|---|---|---|
| x64, emulated (the x64 `uv` default) | 0.115 | 0.42 | 0.38 |
| native ARM64 | **0.68** | **3.9** | **0.54** |

Emulation costs a factor of 6 on classification and 1.4 on entities. Native figures match the
GitHub runner, so the 2 to 4 hours for 2,000 documents (entities) stay the right order of magnitude. The
native environment needs `cryptography` 51.0.1: the locked 50.0.2 has no `win_arm64` wheel (the rest
of the lock resolves to wheels, `onnxruntime` 1.32.0 included).

## Gaps and workarounds

- **`lxml` 6.2.0 breaks `.docx` extraction.** With `lxml` 6.2.0 (released 2026-11-27),
  `markitdown` (0.1.6 and 0.1.9) fails on every `.docx` tried, including a default python-docx
  file: `Could not find the body element`. `lxml` 6.1.1 works. The root `uv.lock` holds 6.1.1,
  but a fresh install resolves 6.2.0, so **1.x installs are exposed today**. Workaround:
  constrain `lxml<6.2` (or `!=6.2.0`). Not tested on Word-authored files or on Windows.
- **Quantised files must be checked one by one.** GLiNER2.5 int4 keeps fp32 behaviour (same top
  type 88 %, macro-F1 0.50 against 0.50; entity F1 0.90 against 0.91). The published GLiClass
  int8 file is broken (same top type 20 %, macro-F1 0.11 against 0.36). The `onnx-community`
  Granite int8 file gives cosine ≈ 1.0 for unrelated sentences; IBM's own uint8 file works.
- **Third-party exports.** The chosen GLiNER files come from small community repositories.
  Phase 33 should export and quantise them itself, then host them or pin them by hash.
- **Slow on CPU.** Run tier 0 as a background job with progress, never inline.
- **Weak type classification.** Route to `runtime`; fine-tuning, file names as input and longer
  inputs were not tried.

## Unverified assumptions

- S and M share one world and the same templates. Wording, thresholds and temperatures tuned on
  S transfer to M more easily than to real documents. All entity scores are likely optimistic.
- `autre` ("other") is a catch-all over unlike templates and drives many confusions.
- The pair result says the corpus is too easy, not that embeddings are useless: translated,
  rewritten or heavily revised versions are not planted.
- Times come from a shared virtual machine; no other CPU was measured.

## Proposed ADR update

> **Phase 0 outcome (POC-3, 2026-11-29):** tier 0 stays optional and is not preselected. Models:
> GLiNER2.5 multi (entities, PII) and GLiNER2.5 multi-Decide (classification), quantised ONNX,
> both Apache-2.0 and non-Chinese. Default routing: `entities` and `pii` local when the extra is
> installed, as a background job; `prequalify` and `classify` runtime; `pair_presort` lexical
> (MinHash) with no model. No reranker in 2.0. All quality figures are synthetic (ADR-22).

Keeping `entities` and `pii` local despite the throughput failure is a judgement for G0: the
[protocol](../specs/poc-plan.md#poc-3-tier-0-local-inference) says a failing task is not
recommended. The reason to keep them is that nothing leaves the machine.

## Items to amend (Phases 29-38)

- **Now (1.x and 2.x):** constrain `lxml` below 6.2 in the package dependencies.
- **AH1:** add a `.docx` extraction test that runs on a fresh dependency resolution.
- **AH2:** PII = regex for email, phone, IBAN plus the model for persons.
- **AH4:** the models above; our own export and quantisation with a fidelity test against fp32;
  `onnxruntime` and `tokenizers` only (no `gliner2`, no PyTorch).
- **AH5:** routing defaults above; cost estimates must count minutes of local CPU time.
- **Phase 33 acceptance** ([local-inference](../specs/local-inference.md)): the 5 docs/s target
  and the per-language classification threshold are not reachable with these models. Replace
  them with measured floors or drop classification from tier 0.
- **Corpus:** add harder version pairs before any embedding or reranker decision.

## Reproduce

The spike was removed from `develop` in Phase 33. Check out the tag, then run from the repository root:

```bash
git checkout g0-spikes
uv run python -m benchmarks.corpusgen --corpus sirh --size M      # also household, labo
uv sync --project spikes/local-inference -p 3.12
uv run --project spikes/local-inference python spikes/local-inference/fetch.py
for f in 01-fidelity 02-dev-type 03-heldout-type 04-dev-embed 06-entities 07-speed; do
  spikes/local-inference/chunks.sh spikes/local-inference/jobs/$f.txt
done
uv run --project spikes/local-inference python spikes/local-inference/report.py
```

Raw metrics are in [`spikes/local-inference/results/`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/local-inference/results) at the tag. `fetch.py` without arguments downloads
every pinned model (about 5.2 GB). The `sirh` M baseline row in `pairs.json` was added from a
one-off run of the same functions.
