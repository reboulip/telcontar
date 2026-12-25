# Roadmap

Finished phases are in [docs/ROADMAP-ARCHIVE.md](docs/ROADMAP-ARCHIVE.md). This file holds the open work: the
phase in progress, then the backlog.

*Conventions:*
- *Specification: [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French). Developer pages: [docs/developer/v2/](docs/developer/v2/index.md) (overview, [decisions](docs/developer/v2/decisions.md), [architecture](docs/developer/v2/architecture.md), `specs/`). **Sprint planners and forecasters: read the spec pages an item cites before planning it.***
- *Each phase is one sprint. It ends with an **acceptance item** that turns its criteria into tests, on synthetic corpora only (ADR-22).*
- *◆ Gates are user validation points: an unchecked `[gate]` item at the end of a phase, with a checklist block. `/dev-pipeline` never implements one; its phase stays active until the user ticks it and fills its Outcome. A gate may amend later items.*

---

## Phase 41 — One window, local OCR and reliability (2.3.0)

*(Scope and order chosen by the user on the roadmap page, 2026-12-25.)*

- [x] BL1 · Apply the naming convention to the whole base without a terminal (user request, 2026-12-25): today only `tct rename` does it (`naming.apply`). A small button on the dashboard, such as "Apply the naming convention", shown only when a convention is approved and documents do not follow it (`survey`, `telcontar/core/commands/naming.py`, gives the count); the result says how many files are renamed or left aside, and offers Undo. The assistant gets the same as an MCP tool; ADR-44 says today that no tool is `naming.apply`, so update it.
- [x] BL2 · One tab for the app (Gate G5 second run, R-03): `tct app` and the right-click menu open a new browser tab each time. A program cannot bring a browser tab to the front, and a page cannot either without a click in it. The way is a window of our own, one instance that the next launch reuses: Microsoft Edge in app mode, on x64 and ARM64 (user decision, 2026-12-25; the .NET loader of pywebview has no ARM64 build). The shared views that other runtimes show (MCP Apps, `ui://tct/...`) and the review links must work as before: the window is only another place for the pages of the daemon. (user comment, 2026-12-25)
- [x] BL4 · First `search` of a session takes minutes on `sirh` M (Gates G3 and G4). Measure again first: the index work of 2026-12-22 (`search_row`) removed the slow part of an index refill. Measured on 2026-12-25 on `sirh` M, in a new session: first search 0.5 s in the dev container, 0.3 s on Windows x64 and 0.2 s on ARM64 (CI runners). Closed with no more change.
- [x] BL18 · Local OCR for scanned PDFs and images (user decision, 2026-12-25; it replaces Docling, which needs PyTorch): an ONNX model listed in `telcontar/core/inference/models.toml` and downloaded like the other local models, so that `doc.text` gives the text of pages that have no text layer. First a measured comparison on synthetic scanned pages in French, English and German: PP-OCRv5 (Latin) and docTR through OnnxTR; at close quality, the one that is not of Chinese origin. Text, speed, memory, licence, and Windows ARM64 (no dependency without a `win_arm64` wheel). An ADR records the choice. Without the model, today's behaviour stays. Result: PP-OCRv5, because docTR made ten times more mistakes (ADR-45).
- [x] BL45 · Images for a model that sees: a read-only way (MCP and the embedded runtime) to get a page of a PDF, or an image file, as image content (not the pictures inside Office files). It follows the egress and sensitivity policy and is logged like `doc.text`. An image cannot be masked: when a rule masks or blocks, OCR reads it first and it is refused if personal data is found, or if it cannot be checked (no OCR model). (user decision, 2026-12-25) (requires: BL18)
- [x] BL29 · Machine policy on Windows: prove on a real registry, in `ci-windows.yml` and with no manual test, the change stamp, the folder-owner check and the refusal of subkeys. `tests/install/test_review_fixes_p38.py` is not in the files that this workflow runs.
- [x] BL36 · Two slow tests fail (seen on 2026-12-24, before Phase 39 too): `test_the_discovery_samples_covers_and_survives_a_restart[M]` counts 1,989 documents where it allows 1,940; `test_twenty_starts_stay_near_the_budget` has a median of 2.2 to 2.5 s for 2 s in the dev container.
- [x] BL39 · Test changes approved by the user (2026-12-25): `test_the_app_wizard_applies_the_plan_it_showed_and_keeps_the_key_out_of_jobs` fails on Windows with `PermissionError` (reads a file the daemon holds); the Phase 38 pruning review lists 7 redundant tests, no coverage loss (review leftover of Phase 38, 2026-12-20).
- [x] BL40 · `sirh` M truth, payroll history years: a document dated 12 November 2026 still says three years while the truth says five replaced two (Gate G4 first run, R-05 Q3): an ordinary generated decision answered the planted question. The generator no longer draws such a decision, and a unit of a committee document has the date of its meeting.
- [x] AP1 · Phase 41 acceptance: the criteria of the items above as tests, on synthetic corpora, with the fake provider. Take again the screenshots `dashboard.png`, `dialogue.png` and `plan.png` of the docs, which show the screens of 2.1. (requires: BL1, BL2, BL4, BL18, BL45, BL29, BL36, BL39, BL40)
- [ ] AP2 · ◆ Gate G8 — release 2.3.0: light user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G8 — release 2.3.0
>
> - On Windows: the right-click menu and `tct app` open one telcontar window, and a second launch uses the same one.
> - In the app: apply the naming convention to a base, then undo it.
> - A scanned PDF: after the download of the OCR model, its text is found once it is analysed or opened by the assistant.
>
> **Outcome:** *(to fill)*

---

## Backlog (not scheduled)

*(Every item has a label that never changes, also when it moves into a phase. The user decides on the [roadmap page](https://claude.ai/artifact/SVP9C3KXhKvjWQE1qAaB7f): see `CLAUDE.md`, "Roadmap page".)*

### Ergonomics

### Performance

- BL3 · Load the CLI commands on demand (P2) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`): 0.73 s before a command starts, 0.39 s possible. Small.
- BL5 · The MCP server inside the daemon (P3) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`): `tct mcp` as a light relay (80 MB and 2.3 s a session today). Large, high risk: a Windows proof of concept and an ADR first.
- BL6 · MinHash signatures in Rust (P4) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`), only if they take more than half of a `bundle.candidates` run on a real base (19 % on the synthetic corpus).

### Analysis and organisation

- BL7 · Capitalisation agreement 0.518 on `sirh` M with Claude (Gate G4 second run): contextual and no_value are confused both ways; review the value guidance.
- BL9 · Semantic search (vector index in the graph engine or sqlite-vec), Q-20.
- BL10 · Continuous feeding: watched drop box with automatic ventilation and a digest of proposals (MEC-17).
- BL11 · Scheduled health check of a base.
- BL14 · Preparation of the final archiving of a base.
- BL16 · Nested bases composing search, graph and dashboards (MEC-20).
- BL17 · Merging a bundle into a consolidated document (Q-11).
- BL19 · Local inference tier 1 (small local LLM for extraction and graph population via llama.cpp / Ollama / LM Studio) — scope cut from 2.0, see ADR-14.

### Windows and installation

- BL22 · Windows ARM64, install from PyPI only (`uv tool install`): `relate-db` has no `win_arm64` wheel there, so uv builds it and the machine needs the Rust tools (the procedure is on the installation page). The MSI, the zip and the Claude Desktop extension already contain it. Nothing to do but wait for the upstream wheel.
- BL23 · Code signing of Windows builds through SignPath Foundation, and the MSIX package with it. The application was refused on 2026-11-29: the project is not yet adopted widely enough. Apply again when adoption has grown; the steps are in the SignPath setup checklist of `specs/integration-deployment.md` (ADR-20, Q-17).
- BL24 · Windows 11 modern right-click menu (Gate G5 second run, R-03): the entry is under "Show more options". The first level needs an `IExplorerCommand` DLL in a signed MSIX package, so code signing first (ADR-20).
- BL25 · winget manifest for the unsigned Windows package: needs a published stable URL and an external review, so it comes after the 2.0.0 release (moved out of AM3).
- BL28 · Machine policy: an untrusted policy file (owner or folder not an administrator's) is ignored with a note in Settings, not fatal. Failing closed instead would let any other user of a shared machine stop telcontar for everyone by planting a file: decide only if an audit asks (review leftover of Phase 38, 2026-12-20).
- BL30 · Windows ARM64: LadybugDB has no extensions for `win_arm64` (upstream issue LadybugDB#560); revisit LadybugDB there when they appear (D-14).

### Integrations

- BL31 · MCP forms in Claude Desktop (Gate G4 second run, R-04): the only form tried failed; find why (Claude Desktop's `mcp-server-telcontar.log`, not collected at Gate G7). Trust writes outside the views (`graph_upsert` validated, `placement_set` human, `doc_set_metadata` human, `bundle_upsert` validated, `contradiction_resolve`) still depend on forms.
- BL32 · OneNote (issue #80, ADR-43 accepted 2026-12-24): today the user exports sections to Word or PDF. Reading `.one` files is taken up when the occasion comes; the ADR lists what a proof of concept must show first (licence, both storage formats, the reader process on Windows x64 and ARM64). [#80]
- BL34 · Remote sources through their MCP servers (MediaWiki, EDMS), read-only first — annex C, ADR-19.
- BL35 · Mistral Vibe Work (Gate G5 second run, R-02): it takes remote MCP servers only (HTTPS). It would need an HTTP transport, authentication and a public address for a server that reads local files: an ADR on the "all local" principle first. Wait until it supports local MCP servers (user decision, 2026-12-25).

### Quality, tests and docs

- BL43 · Retry `pydantic-ai-skills` if the package is patched and starts on Windows (D-05).
- BL44 · Presentation video of telcontar (Gate G5, R-11): the user gives the instructions later.
