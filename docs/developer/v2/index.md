# Telcontar 2.x — Overview

Telcontar 2 turns a local directory organizer into a **local knowledge-management engine whose
main product is an MCP server**. The 1.x safety base stays (content identity, plan → approve →
execute, never delete, undo journal, path guards, egress log). Its logic leaves the host process
for a single core library, served to agentic runtimes, to a minimal local web app, and to a
command line (`tct`).

!!! info "Status — in preparation (2026-11-28)"
    2.x is specified and planned. So far the code is the `telcontar/` package scaffold with
    `tct --version` (also `tct version [--json]`), the first part of the synthetic corpus
    factory (`benchmarks/corpusgen/`) and throwaway proofs of concept under `spikes/`.
    `develop` carries the 2.x work from roadmap Phase 28 on; 1.x is in maintenance (security
    fixes only) on the `maint/1.x` branch. Everything on these pages describes the **target**
    design, not shipped behaviour, unless a page says otherwise.

## Source documents

| Document | Role |
|---|---|
| [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French, v0.2) | The reviewed functional specification. Holds the requirement IDs, the 1.x → 2.x inventory and the question register (Q-01…Q-32). |
| [Architecture decisions](decisions.md) | Every structural decision taken in the specification, with context and consequences. |
| [Target architecture](architecture.md) | Components, process model, storage, data flow. |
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
  sub-packages). `host/`, `server/` and `config/` are 1.x code: frozen, never extended, and
  deleted in Phase 31 when the MCP SDK v2 lands (the 1.x code pins `mcp<2`, so both cannot share
  one environment).
- **1.x fixes** go to `maint/1.x` (branched from tag `v1.3.0`) and ship as `v1.3.x` tags.
- **2.x pre-releases** (`2.0.0a1` at gate G3, `2.0.0b1` at G4) go through the normal
  `develop` → `main` PR and are tagged on `main`; CI marks them as prereleases.
- **Validation uses synthetic corpora only** (generated, with ground truth): see
  [Testing & validation](specs/testing-validation.md).
- Throwaway proof-of-concept code lives under `spikes/` (never packaged); its findings land in
  `docs/developer/v2/poc/` pages.
