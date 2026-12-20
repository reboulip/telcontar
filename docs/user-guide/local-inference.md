# Local Inference

Some tasks are too many and too small to send to a large model: finding the people, the
organisations and the personal data in every document, for example. Telcontar can run them on
your CPU with small models (**tier 0**). Nothing leaves the machine, and nothing is logged as
egress.

Local inference is optional. Without it, every task goes to a model through your runtime: it
costs more, and it needs fewer packages.

## Install

- **Windows packages** (MSI, zip): the code is included.
- **uv:** install the `local` extra: `uv tool install "telcontar[local]"`. It adds ONNX Runtime and
  a tokenizer, not PyTorch.

The model weights are not in any package. Download them with the setup wizard, or:

```bash
tct models list               # each model: tasks, licence, publisher, size, installed or not
tct models pull --dry-run     # what would be downloaded, and how much
tct models pull               # download (all models, or the keys you name)
tct models verify             # hash the installed files again
```

`tct models pull` checks the free disk first and checks each file against the SHA-256 pinned in
telcontar. It warns when the machine has less than twice the RAM a model needs.

## The models

| Model | Tasks | Size |
|---|---|---|
| `gliner25-multi-int4` | `entities` (people, organisations, dates) and `pii` (e-mail, phone, IBAN, person) | about 260 MB |
| `gliner25-decide-q8` | `classify` (document type, ventilation stage 3) and `prequalify` | about 365 MB |

Both are GLiNER2.5 models by Fastino (US) on a Microsoft (US) base, under the Apache-2.0 licence.
They run on the CPU only, with two threads. There is no embedding model and no larger local
model (tier 1) in 2.0.

**Speed and quality** (measured on synthetic corpora, so take them as a guide): the entity model
reads about 0.25 to 0.5 documents of 1,000 tokens per second on a laptop CPU, with a micro-F1 of
0.88 to 0.94 for entities. Peak memory with both models stays under 2 GB. Document-type
classification by the local model is weaker: it is off by default.

## Routing

Each task runs `local` or `runtime`. You set it once, in `config.toml` or in the app's Settings,
never per document.

| Task | Default | Local model |
|---|---|---|
| `entities` | `local` | `gliner25-multi-int4`; it also finds the person names that sensitivity masking needs |
| `pii` | `local` | `gliner25-multi-int4` |
| `pair_presort` | `local` | none needed (no consumer yet) |
| `classify` | `runtime` | `gliner25-decide-q8`: the document type in analysis, and ventilation stage 3 (opt-in) |
| `prequalify` | `runtime` | `gliner25-decide-q8` |
| `summarise` | `runtime` | none: always the runtime |
| `extract_ku` | `runtime` | none: always the runtime |

```toml
[routing]
classify = "local"     # opt in to the local classifier
```

A task routed `local` whose model or packages are missing runs on the runtime instead, and the job
report says so. Every field records which model produced it, so a later change of routing redoes
only what the old producer made.

## Downloads and mirrors

By default the weights come from Hugging Face, pinned to one revision. A company can use an
internal mirror laid out like Hugging Face (a `file://` folder works too):

```toml
[models]
mirror = "https://mirror.example.com/hf"
```

An administrator can impose the mirror, or turn local inference off for every user
([Enterprise deployment](enterprise.md)).

## Windows ARM64

The same models run natively on Windows ARM64.
