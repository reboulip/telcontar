# Roadmap

Finished phases are in [docs/ROADMAP-ARCHIVE.md](docs/ROADMAP-ARCHIVE.md). This file holds the open work: the
phase in progress, then the backlog.

*Conventions:*
- *Specification: [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French). Developer pages: [docs/developer/v2/](docs/developer/v2/index.md) (overview, [decisions](docs/developer/v2/decisions.md), [architecture](docs/developer/v2/architecture.md), `specs/`). **Sprint planners and forecasters: read the spec pages an item cites before planning it.***
- *Each phase is one sprint. It ends with an **acceptance item** that turns its criteria into tests, on synthetic corpora only (ADR-22).*
- *◆ Gates are user validation points: an unchecked `[gate]` item at the end of a phase, with a checklist block. `/dev-pipeline` never implements one; its phase stays active until the user ticks it and fills its Outcome. A gate may amend later items.*

---

## Phase 43 — Clearer reviews, an app that stays open, provider limits (2.4.0)

*(Scope and order chosen by the user on the roadmap page, 2026-12-30, and on 2026-12-31. Phase 42 was not published: both phases go out together as 2.4.0.)*

- [x] BL58 · Rate limit of the model provider (429): the embedded runtime waits and tries again instead of failing, in a conversation and in an analysis. It follows the delay the provider gives, else a growing one, up to a total limit; the user sees that it waits and can stop it. When the limit is reached, the message names the cause (`model_unavailable`, not `internal`), and what the turn had done stays in the conversation. [#104]
- [x] BL54 · Reviews tab that is clear (user idea, 2026-12-30): (1) "what is still worth keeping" says what it does; (2) each bundle of the list opens its own view, with a way back to the list; (3) the bundles already decided are apart from those that wait. (4) Validating a bundle acts at once (user decision, 2026-12-31): copies go to the trash, old versions to the archive, the screen says what moved and offers Undo. The plan stays internal (journal, undo), as for the renames (ADR-44); every check of the decided plans (ADR-40) stays, and `always` mode still asks. An ADR records it.
- [ ] BL55 · Better logo (user idea, 2026-12-30): the White Tree with more leaves, and the seven gold stars placed with more care than in a row at the top. Two or three drafts, the user picks one; then every copy of it (app, documentation site, favicon, Windows icon).
- [x] BL53 · Reminder to empty the trash (user idea, 2026-12-29; user decision, 2026-12-31: no automatic deletion): the dashboard shows one line when files have been in the trash for more than a number of days, 60 by default, set for each base. The user empties them with a button and a confirmation that gives the number of files. It opens `trash.purge` to the app, for the user only and for old batches only; still no MCP tool. An ADR records it.
- [x] BL52 · Identity sheet that is useful and easy to validate (user idea, 2026-12-29): (1) `README.md` tells people and agents how to use the base, closer to an `AGENTS.md`, and is no longer a dump of what telcontar believes; (2) a section with nothing useful to say is left out; (3) validation in a list like the one of a plan: accept an item with one click, or comment on what is vague so that it is written again. The sheets made before stay readable.
- [x] BL57 · The app does not expire while its window is open (user idea, 2026-12-30): today its session ends after 12 hours, and the daemon stops after 15 minutes without a sign of the page, for example after the computer sleeps. An open window keeps its session and its daemon, also after a sleep; once it is closed, the daemon stops as today.
- [ ] BL56 · Browse the knowledge graph in the app, proof of concept only (user idea, 2026-12-30): search a concept, open it, and go from neighbour to neighbour, on the existing subgraph view (`graph.subgraph`). The user tries it live before the full version is planned. (requires: BL54)
- [ ] AR1 · Acceptance of Phase 43: the criteria of the items above as tests, on synthetic corpora, with the fake provider. (requires: BL58, BL54, BL55, BL53, BL52, BL57, BL56)

---

## Backlog (not scheduled)

*(Every item has a label that never changes, also when it moves into a phase. The user decides on the [roadmap page](https://claude.ai/artifact/SVP9C3KXhKvjWQE1qAaB7f): see `CLAUDE.md`, "Roadmap page".)*

### Ergonomics

### Performance

- BL5 · The MCP server inside the daemon (P3) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`): `tct mcp` as a light relay (80 MB and 2.3 s a session today). Large, high risk: a Windows proof of concept and an ADR first.
- BL6 · MinHash signatures in Rust (P4) (user decision, 2026-12-22; `docs/developer/v2/performance-backlog.md`), only if they take more than half of a `bundle.candidates` run on a real base (19 % on the synthetic corpus).

### Analysis and organisation

- BL9 · Semantic search, Q-20. Studied on 2026-12-27 (`docs/developer/v2/semantic-search.md`): feasible on this machine, not needed today (user decision). Take it up when a real search by words fails.
- BL10 · Continuous feeding: watched drop box with automatic ventilation and a digest of proposals (MEC-17).
- BL14 · Preparation of the final archiving of a base.
- BL17 · Merging a bundle into a consolidated document (Q-11).
- BL19 · Local inference tier 1 (small local LLM for extraction and graph population via llama.cpp / Ollama / LM Studio) — scope cut from 2.0, see ADR-14.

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
