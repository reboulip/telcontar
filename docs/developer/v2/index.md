# Telcontar 2.x — Overview

Telcontar 2 turns a local directory organizer into a **local knowledge-management engine whose
main product is an MCP server**. The 1.x safety base stays (content identity, plan → approve →
execute, never delete, undo journal, path guards, egress log). Its logic leaves the host process
for a single core library, served to agentic runtimes, to a minimal local web app, and to a
command line (`tct`).

!!! info "Status — Phase 38 implemented, gate G5 open (2026-12-20)"
    Phases 29 to 38 are implemented. Phase 38 (Windows integration, enterprise policy, packages,
    2.0 docs) is implemented except gate G5: the validation on a clean Windows 11 VM is not yet
    run, so the Windows-only parts (right-click verbs, the MSI as a standard user and its uninstall
    custom actions, the machine policy owner check, the Claude Desktop extension) are verified in
    CI dry runs only. Gates G0 to G4 are ticked. The user and administrator documentation is under
    [Getting Started](../../getting-started/installation.md) and the
    [User Guide](../../user-guide/how-it-works.md). The rest of this note records what each phase
    added.

    Phases 29 (repository, scan and document state L0–L1) and 30 (below) are implemented, as are
    Phases 31 to 33 (summarised below) and Phase 34 (AI9 removed the
    graph-engine measurement scripts from `spikes/graph-engine/`, which stay at the tag
    `g0-spikes`). After Phase 29 the code is the `telcontar/` package with `tct --version` (also
    `tct version [--json]`) and the core foundations in `telcontar/core/` (structured errors with
    stable codes, ULIDs, a UTC clock, the local-state root and `config.toml` loading, a command
    registry and engine, a job runner, `KbClient` with `InProcessClient`), the safety primitives
    in `telcontar/core/safety/` (path confinement, no-overwrite collisions, the injection
    delimiter, the keyring secret store), the repository layer
    (`kb.init`, `kb.open` and `kb.close`, `.tct/kb.toml`, `.tctignore`, the sharded JSONL record
    store with compaction and repair, and the `Source` interface), the document and content
    records with per-field provenance and version history, the base history (`kb.log`), the local
    index (`state.db`: migrations, a projection of the records with catch-up and rebuild, the
    file-axis state derivation, `kb.rebuild`), the scanner (`kb.scan` as a resumable job with
    durable jobs and fingerprints, the classification of changes, `doc.list`, a cloud-file policy),
    the L1 pre-qualification (deductions from file names, folders and the embedded metadata of
    Office Open XML, PDF and e-mail files), the Phase 29 acceptance journeys (`tests/journeys/`: the
    three S corpora in the default suite, the M corpus behind the `slow` mark), the synthetic corpus
    factory (`benchmarks/corpusgen/`) and the throwaway proofs of concept (since removed; their code is at the tag `g0-spikes`).

    Phase 30 adds: profiles v2 (Markdown with a YAML header, inheritance, the generic default and
    the three 1.x profiles converted, `tct profile convert`); whole-document text extraction with a
    cache, and the identity sheet renderer (no caller yet); knowledge levels L0–L4, reliability and
    derived staleness (per-field versions, ADR-33); the `tct` CLI (`init`, `scan`, `status`, `log`,
    `show`, `diff`, `duplicates`, `rebuild --index`, `stats`, `migrate`, `profile convert`, `version`); the 1.x
    migration with a committed 1.x fixture; and the Phase 30 acceptance journeys with golden files
    and the status benchmark (`python -m benchmarks.run status`, 100 % on 790 of 790 paths).

    Phase 31 added the local daemon, the MCP facade (`tct mcp`, the read tools and resources),
    file watching and the Phase 31 acceptance. Phase 32 (items AG1 to AG6 so far) adds plans: the
    plan model, preview and checks, `plan.apply` with its undo journal, `plan.undo`, the trash
    commands (`tct undo`, `tct restore`, `tct purge`), the approval modes, `plan.approve` and the
    approval form of `plan_apply`, and `tct plan`; and the write tools `doc_set_metadata`,
    `doc_set_state` and `note_save` with the `tct://kb/memory` resource and the trust rule; and the
    duplicate-cleanup journey (`kb.duplicates`, `kb_duplicates`, the prompt `check` and the skill
    `tct-check`); and `tct install` / `tct uninstall` for six runtimes, with the Claude plugin and
    marketplace files (their formats are not verified on a real runtime yet).

    Phase 33 added fragments, the egress and sensitivity policy, local (tier-0) inference, analysis
    worklists (`kb.analyze`, the skill `tct-analyse-document`) and full-text search (`kb.search`).
    Phase 34 adds the knowledge graph (`telcontar.core.graph`: Relate by default, LadybugDB as
    fallback, `tct rebuild --graph`; `graph_query`, `graph_upsert`, `ku_upsert`), concepts with
    merges and the glossary, knowledge units and contradictions (`tct contradictions`), the discovery
    journey and the identity sheet in the root `README.md` (`discovery_sample`, `discovery_save`,
    `tct sample`, the prompt `discover`), and the dialogue journey (search over concepts, entities and
    units, supersession marks, the subgraph view, the prompt `ask` and the skill `tct-dialogue`),
    with the benchmarks `python -m benchmarks.run graph` and `python -m benchmarks.run dialogue`.

    Phase 35 (items AJ1 to AJ8) adds the versioned taxonomy with its profile templates,
    placement records and plan-vs-disk gaps (`taxonomy_save`, `tct://kb/taxonomy`,
    `tct taxonomy show|validate`), and the shared views: the plan review view as an MCP App and as
    a local browser page served by the daemon; and the first two placement stages (rules,
    neighbours) with `placement_suggest`, `placement_plan`, the prompt `taxonomy` and the skill
    `tct-taxonomy`; and the approval policy (`policy_propose`, `tct policy`), under which a
    conforming plan applies without a person; and ventilation: the local classifier stage, the
    calibration of the stages, `placement_set`, the prompt `ventilate`, the skill `tct-ventilate`
    and `tct ventilate`; and the policy, taxonomy and batch review views, plan amendment and
    rejection, and the benchmark `python -m benchmarks.run ventilation`.

    Phase 36 added bundles (candidates, roles, the member comparison view), capitalisation (the
    batch review view), the derived registers (`tct export`) and the full health check
    (`tct check`). Phase 37 added the local app (`tct app`, its screens and the dialogue screen),
    the embedded runtime (headless runs with `tct analyze --run` and `tct ventilate --llm`, and the
    dialogue), the setup wizard (`tct setup` and the app's first screen) and the Gate G4 approval
    relaxations (the `policy` mode by default, decided plans). Phase 38 added the Windows right-click
    menu (`tct install explorer`), the machine policy (ADR-41) and its locked settings in the app,
    the per-user MSI, the zip and the Claude Desktop extension (unsigned), the SBOMs and
    `pip-audit`, `tct uninstall --all`, and the 2.0 documentation.

    `develop` carries the 2.x work from roadmap Phase 28 on; 1.x is in maintenance (security
    fixes only) on the `maint/1.x` branch. The specs describe the design; their *Implemented* and
    *as built* notes describe the code, and where the two differ, the note is the rule.

## Source documents

| Document | Role |
|---|---|
| [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French, v0.2) | The reviewed functional specification. Holds the requirement IDs, the 1.x → 2.x inventory and the question register (Q-01…Q-32). |
| [Architecture decisions](decisions.md) | Every structural decision taken in the specification, with context and consequences. |
| [Architecture](architecture.md) | Components, process model, storage, data flow. |
| `specs/*.md` (below) | Detailed, implementable specifications per subsystem. Sprint planners read these. |
| `ROADMAP.md`, Phases 28–38 | The delivery plan: one roadmap phase per sprint, with validation gates. |

## Requirement IDs

Roadmap items and specs cite the specification's stable IDs:

| Prefix | Area | Detailed in |
|---|---|---|
| `ARCH-nn` | Architecture | [architecture.md](architecture.md), [MCP surface](specs/mcp-surface.md), [daemon & CLI](specs/daemon-cli.md) |
| `MEC-nn` | Deep mechanisms (repository, state, graph, policy) | [repository](specs/repository.md), [document state](specs/document-state.md), [knowledge model](specs/knowledge-model.md), [safety & policy](specs/safety-policy.md) |
| `UC-xxx` | Macro use cases (DEC, CAP, BUN, PDC, VEN, DIA) | [workflows](specs/workflows.md) |
| `APP-nn` | Local app | [app & embedded runtime](specs/app-runtime.md) |
| `INT-nn` | Runtime integration | [integration & deployment](specs/integration-deployment.md) |
| `DEP-nn` | Deployment & cyber validation | [integration & deployment](specs/integration-deployment.md), [safety & policy](specs/safety-policy.md) |
| `Q-nn` | Question register entry (all 32 are decided) | [decisions](decisions.md) |
| `ADR-nn` | Decision record on these pages | [decisions](decisions.md) |

## Detailed specifications

| Spec | Covers |
|---|---|
| [Repository](specs/repository.md) | `.tct/` layout, record files, local state, identifiers, sync-safety, portable mode. |
| [Document state](specs/document-state.md) | File axis, knowledge levels L0–L4, markers, provenance per field, reliability, `tct status`. |
| [Knowledge model](specs/knowledge-model.md) | Ontology, fragments, concepts, knowledge units, contradictions, graph projection. |
| [MCP surface](specs/mcp-surface.md) | Tools, resources, prompts, instructions, elicitation, jobs/tasks, MCP Apps, skills, fallbacks. |
| [Daemon & CLI](specs/daemon-cli.md) | Process model, single writer, IPC, `tct` commands, file watching. |
| [Safety & policy](specs/safety-policy.md) | Plans and operations, trash vs quarantine, approval modes, policy approval, egress, sensitivity. |
| [Profiles](specs/profiles.md) | Markdown + YAML domain profiles, generic default profile, TOML conversion. |
| [Workflows](specs/workflows.md) | The six journeys (discovery, capitalisation, bundles, taxonomy, ventilation, dialogue) and the health check. |
| [Local inference](specs/local-inference.md) | `telcontar[local]` tier 0 / tier 1, per-task routing, model distribution, ventilation cascade. |
| [App & embedded runtime](specs/app-runtime.md) | Seven screens, shared views, view toolchain, i18n, Pydantic AI runtime. |
| [Integration & deployment](specs/integration-deployment.md) | `tct install`, setup wizard, packaging, signing, right-click, enterprise policy, supply chain. |
| [Migration from 1.x](specs/migration-1x.md) | `.organizer/` → `.tct/` mapping. |
| [Testing & validation](specs/testing-validation.md) | Test strategy, synthetic corpora, benchmarks, gates, 1.x suite pruning. |
| [Phase 0 proofs of concept](specs/poc-plan.md) | The proofs that close Phase 28, with go / no-go criteria. |

## Delivery plan at a glance

The specification's seven phases (0–6) map onto eleven roadmap phases (one sprint each).
Five user validation gates (◆) sit between them; they are the specification's milestones.

```
Spec phase              Roadmap phase (sprint)                         Gate (◆ in ROADMAP.md)
──────────────────────  ─────────────────────────────────────────────  ──────────────────────────────
0 Decide and prove      28  Foundations & proofs of concept             G0  Decisions recorded
1 Core and repository   29  Repository, scan, L0/L1                     
                        30  CLI, status, profiles v2, extraction, 1.x   G1  tct status reliable on
                            migration                                        three synthetic corpora
2 MCP server v2         31  Daemon, SDK v2, legacy removal, read surface
                        32  Plans, approval, prompts, skills, install   G2  One journey end to end
                                                                             in two runtimes
3 Knowledge             33  Fragments, analysis, tier 0, search
                        34  Graph, concepts, KUs, discovery, dialogue   G3  Alpha 2.0.0a1
4 Organisation          35  Taxonomy, policy, ventilation, review apps
5 Structuring           36  Bundles, capitalisation, registers, check   G4  Beta 2.0.0b1
6 Delivery              37  Local app, embedded runtime, setup wizard
                        38  Windows, enterprise, packaging, docs         G5  Release 2.0.0
```

The specification allows phases 4 and 5 to run in parallel; the roadmap runs them one after the
other (one integration branch, one sprint at a time) and either order works.

## Repository conventions during the refonte

- **New code lives in the `telcontar/` package** (`core`, `cli`, `daemon`, `mcp`, `web`, `agent`
  sub-packages). `host/`, `server/` and `config/` were the 1.x code: they were deleted in
  Phase 31 (2026-12-06) when the MCP SDK v2 landed (the 1.x code pinned `mcp<2`, so both could not
  share one environment). The `telcontar` command is now an alias of `tct`.
- **1.x fixes** go to `maint/1.x` (branched from tag `v1.3.0`) and ship as `v1.3.x` tags.
- **2.x pre-releases** (`2.0.0a1` at gate G3, `2.0.0b1` at G4) go through the normal
  `develop` → `main` PR and are tagged on `main`; CI marks them as prereleases.
- **Validation uses synthetic corpora only** (generated, with ground truth): see
  [Testing & validation](specs/testing-validation.md).
- Throwaway proof-of-concept code was kept under `spikes/` (never packaged) and is deleted from
  `develop`; it stays at the tag `g0-spikes`. Its findings are in the `docs/developer/v2/poc/` pages.

## Gate G0 brief (2026-11-29)

All seven proofs ran. Every verdict is **provisional** until your checks. Figures come from a
2 vCPU Linux container, GitHub runners and synthetic corpora (ADR-22).

| Proof | Result | You confirm |
|---|---|---|
| [POC-1 graph](poc/graph-engine.md) | LadybugDB works; on Windows it needs two OpenSSL DLLs shipped by us. Follow-up 2026-12-03: Relate needs no DLL and contains model queries, but is slower on 3-hop traversals and holds the graph in memory. Windows ARM64 (2026-12-05): LadybugDB has no full-text search there; Relate needs a wheel built by us | LadybugDB with Relate as plan B (proposed), Relate, or SQLite (faster, no Cypher) |
| [POC-2 MCP SDK](poc/mcp-sdk-v2.md) | SDK 2.3.0 works with our own code for a few gaps | the workarounds |
| [POC-3 local models](poc/local-inference.md) | entities and PII accurate but slow (0.2 docs/s); document type good in German only | tier 0 optional; entities and PII still local |
| [POC-4 runtime](poc/embedded-runtime.md) | Pydantic AI works (local stub only) | Pydantic AI, without `pydantic-ai-skills` |
| [POC-5 views](poc/view-toolchain.md) | Vite + Preact | built pages committed to git |
| [POC-6 daemon](poc/daemon-ipc.md) | works, except: on Windows a daemon started by the MCP relay dies with its host | WMI launch, another escape, or resume at next start |
| [POC-7 packaging](poc/windows-packaging.md) | unsigned per-user MSI built and tested in CI (132 MB); a standard user is refused where Windows Installer policy blocks unmanaged installs | MSI with the zip as fallback; WiX version |

**Safety findings to settle before the write surface (Phases 32, 34, 35):**

- A client without elicitation could apply a plan with the model-visible `confirm_token` in the
  POC. **Settled in Phase 32 (AG3):** the `confirm_token` alone never approves a plan. Without a
  form, `plan_apply` answers `approval_required` and the user approves outside the model (`tct plan
  approve`); see [Safety and policy](specs/safety-policy.md#approval).
- The reference MCP Apps host declares no MCP Apps: view approval needs its own token (AJ5).
- A read-only LadybugDB can still read and write files from Cypher: allow-list parser (AI2).

**Found on the way:** `lxml` 6.2.0 broke `.docx` extraction on a fresh install. `lxml` 6.2.1 fixes
it, and both `develop` and `maint/1.x` now exclude 6.2.0.

**Your checks:** listed in the G0 block of `ROADMAP.md`; each report has the exact steps.

**Decisions ADR-24 to ADR-30:** only ADR-27 was informed (confirmed, with details). ADR-30 and the
approval path should take the first safety finding into account.

**Roadmap changes (applied 2026-12-05, see G0 outcome below):** each report ends with "Items to amend". The main ones
are AF1 and AF7 (Windows daemon launch), AG3, AH4, AH5 and the Phase 33 speed and accuracy targets,
AI1, AI2, AJ5, AJ6, AL3 and AM3.

### G0 outcome (2026-12-05)

The maintainer ran the acceptance book on a Windows ARM64 laptop and decided every subject, and
validated the gate (D-13: go). The full table is in
[decisions](decisions.md#gate-g0-decisions-2026-12-05). In short:

- **Graph engine:** Relate by default, LadybugDB as fallback, behind the graph access layer.
- **Platforms:** 2.0 ships natively on Windows x64 and ARM64; an unsigned per-user MSI built with
  WiX 7.0.1, with the zip as fallback.
- **Approval:** without the form, approval happens outside the model; unattended runs cannot apply a
  plan until the Phase 35 policy mode.
- **Models:** tier 0 optional, entities and PII local, classification opt-in; the embedded agent is
  Pydantic AI without `pydantic-ai-skills`, with Chat Completions and Responses selectable.
- **Roadmap:** the "Items to amend" of the seven reports are applied to the ROADMAP (25 items) and
  four specs, tagged **G0 amendment (2026-12-05)**.
