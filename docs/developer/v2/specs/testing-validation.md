# Spec — Testing, validation and synthetic corpora

Covers the specification's test-pruning comment (section 11), the milestones of the roadmap
sketch, INT-03, and ADR-22. The corpus factory is built in Phase 28; every later phase adds its
acceptance scenario on top.

## Test strategy

The 1.x suite (≈ 1,230 tests) is deleted with the 1.x code in Phase 31 — it tests code that no
longer exists. The 2.x suite is built with a different shape: fewer redundant unit tests, more
journey-level tests, high coverage kept.

| Layer | What | Where | Runs |
|---|---|---|---|
| Core unit tests | invariants of each core module (state transitions, provenance, plan checks, path guards, record files) — property-based where it pays (Hypothesis) | `tests/core/` | every commit (`/test-select`) |
| Contract tests | the MCP surface: annotations, schemas, errors, pagination, fallbacks; the IPC protocol; the CLI `--json` schemas | `tests/contract/` | every commit |
| Journey scenarios | each workflow end to end on a synthetic corpus with the scripted runtime | `tests/journeys/` | every commit (small corpus), nightly (medium) |
| Benchmarks | accuracy, cost, latency on medium/large corpora; produce a report | `benchmarks/` | on demand, and at each gate |
| View tests | component tests of the shared views in both adapters | `views/` (JS toolchain) | CI job |
| Runtime checks | real runtimes driving the server | manual checklists + scripted opencode / Claude Code headless where possible | at gates |

Targets: core line coverage ≥ 90 %, overall ≥ 85 % (CI gate from Phase 31). Full-suite runtime
stays under 3 minutes; slow scenarios are marked `@pytest.mark.slow` and run nightly.

**Test isolation.** Every test runs with `TCT_HOME` pointing to a temporary directory (autouse
fixture), the 2.x equivalent of `_isolated_user_config_dir`. A CI check fails if a test run
creates anything under the real user data or config dirs.

## Synthetic corpus factory

Package: `benchmarks/corpusgen/` (dev/test dependency group only; never shipped). Deterministic:
same seed + same version → byte-identical files (fixed timestamps in Office metadata, fixed PDF
creation dates, sorted zip entries).

### Corpora

| Corpus | Domain | Language | Profile | Sizes |
|---|---|---|---|---|
| `sirh` | IS/IT project (an HR information system rollout: work packages, steering committees, suppliers) | French (main), some English | `is_it_project` | S 150 · M 2,000 · L 10,000 |
| `household` | personal files (bills, contracts, health, taxes, travel, school) | English | `personal_files` | S 150 · M 2,000 |
| `labo` | research group bibliography and drafts | German and English | `research_papers` | S 150 · M 2,000 |

S is committed under `tests/fixtures/corpora/` (≈ 10–20 MB budget). M and L are generated on demand
into a gitignored cache (`benchmarks/.cache/`) by `uv run python -m benchmarks.corpusgen
--corpus sirh --size M`.

### Content generation

- A **world model** per corpus (seeded): organisations, people with roles and name variants,
  concepts and acronyms, a timeline of events (milestones, decisions, deliveries), work packages /
  life domains / research topics.
- Documents are rendered from templates filled from the world model, with paragraph banks per
  language for body text (written once, committed; optionally drafted with an LLM offline, then
  frozen — generation itself never calls a model).
- Formats: `.docx`, `.pptx`, `.xlsx`, `.pdf`, `.md`, `.txt`, `.eml`, `.msg` (if a writer library is
  practical; else `.eml` only), `.csv`, images without text (`.png`, for "nothing to extract").
  Writers: python-docx, python-pptx, openpyxl, a PDF writer (fpdf2 or reportlab), the stdlib e-mail
  package.

### Planted phenomena (each one recorded in the ground truth)

| Phenomenon | Exercises |
|---|---|
| exact duplicates (same bytes, other folder/name) | file axis, bundles |
| near-duplicates (minor edits) | MinHash candidates |
| version families (`v1`, `v2`, `final`, `final2`, dated names) and "cancels and replaces" mentions | supersedes relations |
| contradicting decisions across documents | contradictions |
| title slides, near-empty pages | poor-fragment merge |
| the same slide reused in several decks | fragment reuse |
| multi-topic decks | composite documents |
| Office metadata (author, title, created) — sometimes wrong or default ("User") | L1 pre-qualification, provenance weights |
| Purview-like sensitivity labels (`MSIP_Label_*` properties) | MEC-16 |
| personal data (names, e-mails, IBAN-like numbers) | PII detection |
| password-protected / corrupt files | `failed` marker |
| very long paths (> 260 chars), forbidden characters, reserved names | plan checks |
| a messy initial tree (flat dumps, "Nouveau dossier (3)", mixed conventions) | taxonomy, ventilation |
| a hidden 1.x-style `_quarantine/` (fixture variant) | migration |

### Ground truth manifest

`<corpus>/ground_truth.json` (schema in `benchmarks/corpusgen/schema.json`):

```json
{"corpus": "sirh", "size": "S", "seed": 42, "generator_version": "1.0",
 "documents": [{"path": "…", "content_id": "sha256:…", "type": "steering_minutes",
   "date": "2026-03-14", "title": "…", "authors": ["p:…"], "language": "fr",
   "category": "governance/steering", "fragments": 12, "value_class": "reference",
   "sensitivity": null, "pii": [], "expected_failure": null}],
 "relations": [{"kind": "supersedes", "from": "…", "to": "…"}],
 "bundles": [{"id": "b1", "members": ["…"], "canonical": "…"}],
 "contradictions": [{"ku_a": "…", "ku_b": "…", "concept": "c:…"}],
 "knowledge_units": [{"type": "decision", "statement": "…", "fragment": "…#slide=12"}],
 "questions": [{"q": "Qui a validé l'architecture cible du lot 2 ?", "answer": "…",
                "sources": ["…#slide=12"]}],
 "world": {"theme": "…", "period": ["2025-09", "2026-11"], "main_actors": ["p:…"]}}
```

### Mutation scripts

`benchmarks/corpusgen/mutate.py` applies seeded mutation sets (move, rename, modify, delete, copy,
add new) and writes the expected file-axis states — used by Phase 29–30 acceptance tests.

## Scripted runtime

A deterministic fake MCP client + fake LLM (`tests/support/scripted_runtime.py`) that follows a
skill's steps, answers model questions from the ground truth, and injects a configurable error rate
(wrong type, missed entity, wrong relation) with a fixed seed. It exercises the server, skills'
tool sequences and the core under realistic call patterns, without model cost or flakiness. Real
model quality is out of its scope (and out of CI).

## Benchmarks (`benchmarks/run.py`, later `tct bench`)

Each benchmark writes `benchmarks/reports/<name>-<date>.md` (gitignored) and, at gates, a summary
committed under `docs/developer/v2/poc/` or attached to the gate's roadmap note:

| Benchmark | Metrics |
|---|---|
| scan | time cold / warm per size; hashes computed |
| status | file-axis accuracy after mutations |
| graph | rebuild time, query p50/p95 for the journey query set, disk size |
| tier 0 | accuracy and calibration per task and language; docs/s; peak RAM |
| ventilation | accuracy and decided share per stage; cost per stage |
| bundles | pairwise relation precision / recall / F1 |
| dialogue | answer correctness, source match, superseded-citation count |

## Gates

Gates are user validation points (◆ in `ROADMAP.md`); a sprint never crosses one on its own.

| Gate | After | The user checks | Evidence produced by the sprints |
|---|---|---|---|
| G0 Decisions recorded | Phase 28 | POC reports; confirms graph engine, view stack, tier-0 models, IPC design, package format | `docs/developer/v2/poc/*.md`, decisions page updated |
| G1 `tct status` reliable on three corpora | Phase 30 | runs `tct init/scan/status/log/show` on the three S corpora and one own folder (optional); reads migration output on the 1.x fixture | status benchmark report: 100 % file-axis accuracy after mutations |
| G2 One journey end to end in two runtimes | Phase 32 | runs the duplicate-cleanup journey in Claude Code and opencode on `sirh` S: elicitation, fallback, undo via CLI; Windows pipe check | contract suite green; scripted journey green; checklist |
| G3 Alpha 2.0.0a1 | Phase 34 | discovery + dialogue in Claude Code and one other runtime on `sirh` M; reads answers and sources | dialogue + discovery benchmarks; `/release` of 2.0.0a1 |
| G4 Beta 2.0.0b1 | Phase 36 | all six journeys; taxonomy apply + undo; bundles and capitalisation reviews | all journey benchmarks; `/release` of 2.0.0b1 |
| G5 Release 2.0.0 | Phase 38 | clean Windows VM install, right-click, setup wizard, enterprise policy lock, docs read-through | release CI with SBOM + attestations; checklist |

Each gate's checklist lives in the roadmap's gate block. Known limit: model-quality numbers are
synthetic (ADR-22).
