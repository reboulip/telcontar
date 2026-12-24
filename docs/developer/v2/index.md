# Telcontar 2.x — Overview

Telcontar 2 is a **local knowledge-management engine whose main product is an MCP server**. One
core library holds the logic. AI runtimes, a small local web app and the command line (`tct`) are
its clients. These pages are for people and agents who change telcontar: they say what was decided,
how it is built, and why.

It keeps the safety base of 1.x (content identity, plan → approve → execute, never delete, undo
journal, path guards, egress log), but not its host process.

!!! info "Status (2026-12-20)"
    Roadmap Phases 28 to 38 are implemented, and gates G0 to G4 are passed. **Gate G5 is open**: the
    check on a clean Windows 11 machine. Until then these Windows-only parts are proven in CI dry
    runs only: the right-click menu, the MSI as a standard user and its uninstall actions, the owner
    check of the machine policy, the Claude Desktop extension.

!!! note "How to read the specs"
    A spec describes the design. Its *Implemented* and *as built* notes describe the code. Where
    the two differ, the note is the rule.

## Source documents

| Document | Role |
|---|---|
| [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French, v0.2) | The reviewed functional specification. Holds the requirement IDs, the 1.x → 2.x inventory and the question register (Q-01…Q-32). |
| [Architecture decisions](decisions.md) | Every structural decision taken in the specification, with context and consequences. |
| [Architecture](architecture.md) | Components, process model, storage, data flow. |
| [Performance backlog](performance-backlog.md) | The performance work put off until after 2.0: measurements, target, steps, risks. |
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

## Delivery plan

The specification's seven phases (0 to 6) became eleven roadmap phases, one sprint each. Five user
validation gates sit between them.

| Spec phase | Roadmap phase | What it delivered | Gate |
|---|---|---|---|
| 0 Decide and prove | 28 | Decisions, seven proofs of concept, the synthetic corpora | **G0** decisions recorded |
| 1 Core and repository | 29 | `.tct/` repository, scanner, local index, levels L0 and L1 | |
| | 30 | `tct` CLI, status, profiles, whole-text extraction, migration from 1.x | **G1** `tct status` reliable on three corpora |
| 2 MCP server | 31 | Daemon, MCP facade with its read tools, file watching; the 1.x code removed | |
| | 32 | Plans, approval, undo, trash, write tools, `tct install` | **G2** one journey in two runtimes |
| 3 Knowledge | 33 | Fragments, analysis worklists, egress and sensitivity policy, local inference, search | |
| | 34 | Knowledge graph, concepts, knowledge units, contradictions, discovery, dialogue | **G3** alpha `2.0.0a1` |
| 4 Organisation | 35 | Taxonomy, placement, approval policy, ventilation, shared views | |
| 5 Structuring | 36 | Bundles, capitalisation, registers, health check | **G4** beta `2.0.0b1` |
| 6 Delivery | 37 | Local app, embedded runtime, setup wizard, approval relaxations after G4 | |
| | 38 | Right-click menu, machine policy, Windows packages, 2.0 documentation | **G5** release `2.0.0` |

## Repository conventions

- **The code is in the `telcontar/` package** (`core`, `daemon`, `mcp`, `cli`, `web`, `agent`,
  `install`). The 1.x folders (`host/`, `server/`, `config/`) were deleted on 2026-12-06: 1.x pinned
  `mcp<2`, so both could not share one environment. The `telcontar` command is an alias of `tct`.
- **1.x** is in maintenance on the `maint/1.x` branch (from tag `v1.3.0`): security fixes only,
  released as `v1.3.x` tags.
- **2.x pre-releases** go through the normal `develop` → `main` PR and are tagged on `main`. CI marks
  them as prereleases.
- **Validation uses synthetic corpora only**, generated with their ground truth. See
  [Testing & validation](specs/testing-validation.md).
- **The proof-of-concept code** (`spikes/`) is no longer on `develop`. It stays at the tag
  `g0-spikes`; its findings are in the `docs/developer/v2/poc/` pages.

## Gate G0 brief (2026-11-29)

This section is a dated record: what the proofs showed before the maintainer decided. Figures come
from a 2 vCPU Linux container, GitHub runners and synthetic corpora (ADR-22).

| Proof | Result | To confirm |
|---|---|---|
| [POC-1 graph](poc/graph-engine.md) | LadybugDB works; on Windows it needs two OpenSSL DLLs shipped by us, and on Windows ARM64 it has no full-text search. Relate needs no DLL and contains model queries, but it is slower on 3-hop traversals and holds the graph in memory; on ARM64 it needs a wheel built by us | LadybugDB with Relate as plan B (proposed), Relate, or SQLite (faster, no Cypher) |
| [POC-2 MCP SDK](poc/mcp-sdk-v2.md) | SDK 2.3.0 works, with our own code for a few gaps | the workarounds |
| [POC-3 local models](poc/local-inference.md) | entities and PII accurate but slow (0.2 docs/s); document type good in German only | tier 0 optional; entities and PII still local |
| [POC-4 runtime](poc/embedded-runtime.md) | Pydantic AI works (local stub only) | Pydantic AI, without `pydantic-ai-skills` |
| [POC-5 views](poc/view-toolchain.md) | Vite + Preact | built pages committed to git |
| [POC-6 daemon](poc/daemon-ipc.md) | works, except that on Windows a daemon started by the MCP relay dies with its host | WMI launch, another escape, or resume at next start |
| [POC-7 packaging](poc/windows-packaging.md) | unsigned per-user MSI built and tested in CI (132 MB); a standard user is refused where Windows Installer policy blocks unmanaged installs | MSI with the zip as fallback; WiX version |

**Safety findings, and how they were settled:**

- A client without elicitation could apply a plan with the `confirm_token` that the model sees. The
  token alone never approves a plan now: without a form, `plan_apply` answers `approval_required`
  and the user approves outside the model. See [Safety and policy](specs/safety-policy.md#approval).
- The reference MCP Apps host does not declare MCP Apps, so approval in a view has its own token.
- A read-only LadybugDB can still read and write files from Cypher, so a parser lets only listed
  statements through.

**Found on the way:** `lxml` 6.2.0 broke `.docx` extraction. Both `develop` and `maint/1.x` exclude
that version.

### G0 outcome (2026-12-05)

The maintainer ran the acceptance book on a Windows ARM64 laptop and passed the gate (D-13: go). The
full table is in [decisions](decisions.md#gate-g0-decisions-2026-12-05). In short:

- **Graph engine:** Relate by default, LadybugDB as fallback, behind the graph access layer.
- **Platforms:** Windows x64 and ARM64, with an unsigned per-user MSI built with WiX 7.0.1, and the
  zip as fallback.
- **Approval:** without a form, the user approves outside the model. Unattended runs apply a plan
  only under an approval policy.
- **Models:** tier 0 optional; entities and PII local; classification opt-in. The embedded agent is
  Pydantic AI without `pydantic-ai-skills`, with Chat Completions or Responses.
- **Specs and roadmap:** the "Items to amend" of the seven reports are applied, tagged
  **G0 amendment (2026-12-05)**.
