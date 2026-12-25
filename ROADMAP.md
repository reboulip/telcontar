# Roadmap

Finished phases are in [docs/ROADMAP-ARCHIVE.md](docs/ROADMAP-ARCHIVE.md). This file holds the open work: the
phase in progress, then the backlog.

*Conventions:*
- *Specification: [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French). Developer pages: [docs/developer/v2/](docs/developer/v2/index.md) (overview, [decisions](docs/developer/v2/decisions.md), [architecture](docs/developer/v2/architecture.md), `specs/`). **Sprint planners and forecasters: read the spec pages an item cites before planning it.***
- *Each phase is one sprint. It ends with an **acceptance item** that turns its criteria into tests, on synthetic corpora only (ADR-22).*
- *◆ Gates are user validation points: an unchecked `[gate]` item at the end of a phase, with a checklist block. `/dev-pipeline` never implements one; its phase stays active until the user ticks it and fills its Outcome. A gate may amend later items.*

---

## Backlog (not scheduled)

*(Every item has a label that never changes, also when it moves into a phase. The user decides on the [roadmap page](https://claude.ai/artifact/SVP9C3KXhKvjWQE1qAaB7f): see `CLAUDE.md`, "Roadmap page".)*

### Ergonomics

- BL1 · Apply the naming convention to the whole base without a terminal (user request, 2026-12-25): today only `tct rename` does it (`naming.apply`). A small button on the dashboard, such as "Apply the naming convention", shown only when a convention is approved and documents do not follow it (`survey`, `telcontar/core/commands/naming.py`, gives the count); the result says how many files are renamed or left aside, and offers Undo. The assistant gets the same as an MCP tool; ADR-44 says today that no tool is `naming.apply`, so update it.
- BL2 · One tab for the app (Gate G5 second run, R-03): `tct app` and the right-click menu open a new browser tab each time. A program cannot bring a browser tab to the front, and a page cannot either without a click in it. The way is a window of our own (pywebview in the packages, one instance that the next launch reuses).

### Performance

- BL3 · Load the CLI commands on demand (P2) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`): 0.73 s before a command starts, 0.39 s possible. Small.
- BL4 · First `search` of a session takes minutes on `sirh` M (Gates G3 and G4). To measure again: the index work of 2026-12-22 (`search_row`) removed the slow part of an index refill.
- BL5 · The MCP server inside the daemon (P3) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`): `tct mcp` as a light relay (80 MB and 2.3 s a session today). Large, high risk: a Windows proof of concept and an ADR first.
- BL6 · MinHash signatures in Rust (P4) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`), only if they take more than half of a `bundle.candidates` run on a real base (19 % on the synthetic corpus).

### Analysis and organisation

- BL7 · Capitalisation agreement 0.518 on `sirh` M with Claude (Gate G4 second run): contextual and no_value are confused both ways; review the value guidance.
- BL8 · Discovery: one correction round cost 210 tool calls on `sirh` M (Gate G4 first run); bound it.
- BL9 · Semantic search (vector index in the graph engine or sqlite-vec), Q-20.
- BL10 · Continuous feeding: watched drop box with automatic ventilation and a digest of proposals (MEC-17).
- BL11 · Scheduled health check of a base.
- BL12 · Handover file of a base.
- BL13 · Completeness check against a list of expected documents.
- BL14 · Preparation of the final archiving of a base.
- BL15 · Save points: metadata snapshots before and after each structuring operation.
- BL16 · Nested bases composing search, graph and dashboards (MEC-20).
- BL17 · Merging a bundle into a consolidated document (Q-11).
- BL18 · Docling for complex PDFs, tables and OCR.
- BL19 · Local inference tier 1 (small local LLM for extraction and graph population via llama.cpp / Ollama / LM Studio) — scope cut from 2.0, see ADR-14.
- BL20 · Own export and quantisation of the tier-0 models (was AH4b): export, int4/q8 quantisation, fidelity test against fp32, hosting, manifest swap with a new producer string, threshold re-fit on S.
- BL21 · Jev (TypeSafe) as an optional classifier stage if a server-side endpoint is ever accepted (Q-05, Q-13).

### Windows and installation

- BL22 · Windows ARM64, `relate-db`: no `win_arm64` wheel on PyPI, so a plain install fails there (alpha: the procedure is on the installation page). Wait for the upstream wheel, else build it and ship it in or beside the bundle (AM3) (user decision, Gate G3).
- BL23 · Code signing of Windows builds through SignPath Foundation, and the MSIX package with it. The application was refused on 2026-11-29: the project is not yet adopted widely enough. Apply again when adoption has grown; the steps are in the SignPath setup checklist of `specs/integration-deployment.md` (ADR-20, Q-17).
- BL24 · Windows 11 modern right-click menu (Gate G5 second run, R-03): the entry is under "Show more options". The first level needs an `IExplorerCommand` DLL in a signed MSIX package, so code signing first (ADR-20).
- BL25 · winget manifest for the unsigned Windows package: needs a published stable URL and an external review, so it comes after the 2.0.0 release (moved out of AM3).
- BL26 · MSI per machine if not done.
- BL27 · Windows, other-user refusal of the daemon named pipe: proven at each run of `ci-windows.yml` (a second local account, on Windows Server x64); not repeated on a client PC (Gate G5: one account on the laptop).
- BL28 · Machine policy: an untrusted policy file (owner or folder not an administrator's) is ignored with a note in Settings, not fatal. Failing closed instead would let any other user of a shared machine stop telcontar for everyone by planting a file: decide only if an audit asks (review leftover of Phase 38, 2026-12-20).
- BL29 · Machine policy on Windows: the key last-write stamp of the policy registry key, the folder-owner check and the registry-subkey refusal are written but run only in the next Windows CI run (review leftover of Phase 38, 2026-12-20).
- BL30 · Windows ARM64: LadybugDB has no extensions for `win_arm64` (upstream issue LadybugDB#560); revisit LadybugDB there when they appear (D-14).

### Integrations

- BL31 · MCP forms in Claude Desktop (Gate G4 second run, R-04): the only form tried failed; find why (Claude Desktop's `mcp-server-telcontar.log`, not collected at Gate G7). Trust writes outside the views (`graph_upsert` validated, `placement_set` human, `doc_set_metadata` human, `bundle_upsert` validated, `contradiction_resolve`) still depend on forms.
- BL32 · OneNote (issue #80, ADR-43 accepted 2026-12-24): today the user exports sections to Word or PDF. Reading `.one` files is taken up when the occasion comes; the ADR lists what a proof of concept must show first (licence, both storage formats, the reader process on Windows x64 and ARM64). [#80]
- BL33 · Export of metadata into documents (Office custom properties / XMP `tct:` prefix, SharePoint columns) as an approved plan operation.
- BL34 · Remote sources through their MCP servers (MediaWiki, EDMS), read-only first — annex C, ADR-19.
- BL35 · Mistral Vibe Work (Gate G5 second run, R-02): it takes remote MCP servers only (HTTPS). It would need an HTTP transport, authentication and a public address for a server that reads local files: an ADR on the "all local" principle first.

### Quality, tests and docs

- BL36 · Two slow tests fail (seen on 2026-12-24, before Phase 39 too): `test_the_discovery_samples_covers_and_survives_a_restart[M]` counts 1,989 documents where it allows 1,940; `test_twenty_starts_stay_near_the_budget` has a median of 2.2 to 2.5 s for 2 s in the dev container.
- BL37 · Not checked at Gate G7 (the user skipped the run, 2026-12-25): in Claude Desktop, how often reading a base asks for approval (#94) and one review view for a filing in several batches (#96); on a real base, the names and the registers after `tct ventilate`. The screenshots `dashboard.png`, `dialogue.png` and `plan.png` of the docs show the screens of 2.1.
- BL38 · Not checked at Gate G6 (the user skipped the run, 2026-12-24): with a real provider, the time and the refusals with `[runtime] parallel` 1 and 4 (AN12), and the assistant's answers on the app and on a profile (AN5, AN7); on a Windows PC, the folder dialog in front of the browser, the Explorer menu offered by the setup, a base in a protected folder.
- BL39 · Tests that need the user's approval to change: `test_the_app_wizard_applies_the_plan_it_showed_and_keeps_the_key_out_of_jobs` fails on Windows with `PermissionError` (reads a file the daemon holds); the Phase 38 pruning review lists 7 redundant tests, no coverage loss (review leftover of Phase 38, 2026-12-20).
- BL40 · `sirh` M truth, payroll history years: a document dated 12 November 2026 still says three years while the truth says five replaced three (Gate G4 first run, R-05 Q3); check the generator's dates.
- BL41 · The `mcpb` packer has 6 `npm audit` advisories in its dependencies (build time, our own manifest): review at each `mcpb` release (review leftover of Phase 38, 2026-12-20).
- BL42 · Review of the SDK v2 workarounds (error codes, subscriptions, approval path, startup) at each SDK release; keep the list current (D-02).
- BL43 · Retry `pydantic-ai-skills` if the package is patched and starts on Windows (D-05).
- BL44 · Presentation video of telcontar (Gate G5, R-11): the user gives the instructions later.
