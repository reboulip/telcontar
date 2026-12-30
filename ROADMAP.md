# Roadmap

Finished phases are in [docs/ROADMAP-ARCHIVE.md](docs/ROADMAP-ARCHIVE.md). This file holds the open work: the
phase in progress, then the backlog.

*Conventions:*
- *Specification: [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French). Developer pages: [docs/developer/v2/](docs/developer/v2/index.md) (overview, [decisions](docs/developer/v2/decisions.md), [architecture](docs/developer/v2/architecture.md), `specs/`). **Sprint planners and forecasters: read the spec pages an item cites before planning it.***
- *Each phase is one sprint. It ends with an **acceptance item** that turns its criteria into tests, on synthetic corpora only (ADR-22).*
- *◆ Gates are user validation points: an unchecked `[gate]` item at the end of a phase, with a checklist block. `/dev-pipeline` never implements one; its phase stays active until the user ticks it and fills its Outcome. A gate may amend later items.*

---

## Phase 42 — Manual review, value rules, health check, services, benchmark and logs (2.4.0)

*(User decisions of 2026-12-27 and 2026-12-28, in this order.)*

- [x] BL3 · Load the CLI commands on demand (P2) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`): 0.73 s before a command starts, 0.39 s possible. Small.
- [x] BL46 · Review by hand the documents telcontar could not read well (user idea, 2026-12-26): a dedicated view lists the documents without text or at a low knowledge level (L0 to L2), one at a time. The user opens the file in its own application, reads it, and types the metadata (`doc_set_metadata`, source `human`, which already counts as L4 and outranks a model's reading). Discovery, taxonomy, filing and the health check lead to this view where it helps.
- [x] BL7 · Value of documents: agreement 0.518 on `sirh` M with Claude (Gate G4 second run), contextual and no_value confused both ways. Likely cause (2026-12-27): the skill `tct-capitalise` sends "a draft replaced since" to no_value, while the corpus and the bundles archive an old version. Rule to put in the skill and in the `capitalise_set` description, asked in this order: (1) would someone open it again in ordinary work, or does it prove a commitment or a decision: keep (reference, useful); (2) is its phase over and its result recorded elsewhere in the base, while it still holds details found nowhere else (calculation, old version, exchange): archive (contextual); (3) does it hold nothing of its own (copy, empty file, export that can be made again): trash (no_value). In doubt between 2 and 3, archive; when the result is recorded nowhere, extract it first. The justification names the reason and, for an archive, the document that holds the result. The model proposes, for one document or a group; the user accepts or changes. Measure again on `sirh` M, and check the corpus class of raw meeting notes (no_value today) against the rule.
- [x] BL11 · Health check when the app opens a base: `kb.check` in the background, never blocking the screen. Opening a base starts no scan (user decision, 2026-12-28): the check waits for a scan already running, and runs again after one started from the dashboard. It reads records only: 0.7 to 1.3 s on 2,069 documents (Linux container, 2026-12-27). The dashboard shows one line, only when a finding is new since the last check. Add one finding: documents to read by hand. No schedule and no notification. (requires: BL46)
- [x] BL48 · Edit and remove the API services in Settings (user idea, 2026-12-28): today a service that was added can only be used or checked. The user can change its configuration and remove it.
- [x] BL49 · Benchmark with and without telcontar (user idea, 2026-12-28): measure, on a synthetic corpus, the difference in answer quality, response time and tokens used, on questions to a knowledge base as an agentic workflow would ask them. Two sizes, one small base and one large. Same questions and same model in Claude Code, run by a script (user decision, 2026-12-28: Claude Desktop cannot be scripted and shows no tokens): without telcontar on the messy base (bad names, bad filing, duplicates), then with the telcontar MCP server on the same base once telcontar has cleaned it. The result is objective, whatever it shows; it serves to present the value of the product. A pilot with Sonnet on the small base comes first; the user decides on the rest when its cost is known.
- [x] BL50 · Read and send the logs from the app (user idea, 2026-12-28): an "internal" error in the app says nothing of where the logs are. The error leads to the logs; the user can read them in the app and pass them to the developers. Every internal error is written in the log, without document names or folders.
- [x] BL51 · Search that finds more (user decision, 2026-12-30, after the results of BL49): the scan indexes the text of every document, without a model; the search by words (FTS5, BM25) ignores common word endings; a hit shows the passage around the words, under the egress policy. Then the questions of BL49 again on the cleaned bases.
- [x] AQ1 · Acceptance of Phase 42: the criteria of the items above as tests, on synthetic corpora; the new agreement of BL7 goes to `specs/testing-validation.md`.

---

## Backlog (not scheduled)

*(Every item has a label that never changes, also when it moves into a phase. The user decides on the [roadmap page](https://claude.ai/artifact/SVP9C3KXhKvjWQE1qAaB7f): see `CLAUDE.md`, "Roadmap page".)*

### Ergonomics

### Performance

- BL5 · The MCP server inside the daemon (P3) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`): `tct mcp` as a light relay (80 MB and 2.3 s a session today). Large, high risk: a Windows proof of concept and an ADR first.
- BL6 · MinHash signatures in Rust (P4) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`), only if they take more than half of a `bundle.candidates` run on a real base (19 % on the synthetic corpus).
- BL53 · Emptying of the trash by age, set for each base (user idea, 2026-12-29): what has been in the trash for more than a number of days (60 proposed) is removed, so that it does not grow for ever. To decide first: today only `tct purge` deletes, on the user's command. A policy that deletes by itself changes that rule and needs an ADR; a reminder with one button does not.

### Analysis and organisation

- BL9 · Semantic search, Q-20. Studied on 2026-12-27 (`docs/developer/v2/semantic-search.md`): feasible on this machine, not needed today (user decision). Take it up when a real search by words fails.
- BL10 · Continuous feeding: watched drop box with automatic ventilation and a digest of proposals (MEC-17).
- BL14 · Preparation of the final archiving of a base.
- BL16 · Nested bases composing search, graph and dashboards (MEC-20).
- BL17 · Merging a bundle into a consolidated document (Q-11).
- BL19 · Local inference tier 1 (small local LLM for extraction and graph population via llama.cpp / Ollama / LM Studio) — scope cut from 2.0, see ADR-14.
- BL52 · Identity sheet that is useful and easy to validate (user idea, 2026-12-29): (1) `README.md` tells people and agents how to use the base, closer to an `AGENTS.md`, and is no longer a dump of what telcontar believes; (2) a section with nothing useful to say is left out; (3) validation in a list like the one of a plan: accept an item with one click, or comment on what is vague so that it is written again.

### Windows and installation

- BL22 · Windows ARM64, install from PyPI only (`uv tool install`): `relate-db` has no `win_arm64` wheel there, so uv builds it and the machine needs the Rust tools (the procedure is on the installation page). The MSI, the zip and the Claude Desktop extension already contain it. Nothing to do but wait for the upstream wheel: checked every two weeks, dates on the roadmap page.
- BL23 · Code signing of Windows builds through SignPath Foundation, and the MSIX package with it. The application was refused on 2026-11-29: the project is not yet adopted widely enough. Apply again when adoption has grown; the steps are in the SignPath setup checklist of `specs/integration-deployment.md` (ADR-20, Q-17).
- BL24 · Windows 11 modern right-click menu (Gate G5 second run, R-03): the entry is under "Show more options". The first level needs an `IExplorerCommand` DLL in a signed MSIX package, so code signing first (ADR-20).
- BL25 · winget manifest for the unsigned Windows package: needs a published stable URL and an external review, so it comes after the 2.0.0 release (moved out of AM3).
- BL28 · Machine policy: an untrusted policy file (owner or folder not an administrator's) is ignored with a note in Settings, not fatal. Failing closed instead would let any other user of a shared machine stop telcontar for everyone by planting a file: decide only if an audit asks (review leftover of Phase 38, 2026-12-20).
- BL30 · Windows ARM64: LadybugDB has no extensions for `win_arm64` (upstream issue LadybugDB#560); revisit LadybugDB there when they appear (D-14).

### Integrations

- BL32 · OneNote (issue #80, ADR-43 accepted 2026-12-24): today the user exports sections to Word or PDF. Reading `.one` files is taken up when the occasion comes; the ADR lists what a proof of concept must show first (licence, both storage formats, the reader process on Windows x64 and ARM64). [#80]
- BL34 · Remote sources through their MCP servers (MediaWiki, EDMS), read-only first — annex C, ADR-19.
- BL35 · Mistral Vibe Work (Gate G5 second run, R-02): it takes remote MCP servers only (HTTPS). It would need an HTTP transport, authentication and a public address for a server that reads local files: an ADR on the "all local" principle first. Wait until it supports local MCP servers (user decision, 2026-12-25).

### Quality, tests and docs

- BL43 · Retry `pydantic-ai-skills` if the package is patched and starts on Windows (D-05). It still builds a POSIX-only `LocalWorkspaceBackend` (2.1.3), while Pydantic AI 2.84 has a `WindowsWorkspaceBackend`: checked every two weeks, dates on the roadmap page.
- BL47 · Drop the code for the old MCP protocol (2025-11-25: our `resources/subscribe` handler on a private SDK hook) and its SDK 1.x test client (`tests/mcp/client_v1/`), once the six supported runtimes speak 2026-07-28 to local servers. On 2026-12-27: Claude Code (2.1.292), opencode (2.4.0) and Hermes Agent (1.0.0) do by default; VS Code (1.151.1) and Mistral Vibe (3.2.9) do not; Claude Desktop is not confirmed. Checked every two weeks, dates on the roadmap page.
- BL44 · Presentation video of telcontar (Gate G5, R-11): the user gives the instructions later.
