# Roadmap

Completed phases (1–21) have been moved to
[docs/ROADMAP-ARCHIVE.md](docs/ROADMAP-ARCHIVE.md) to keep this file focused
on open work.

---

> #### ◆ Break 4 — resolved (full user test, 2026-08-09)
>
> - Has the web UI earned enough trust to delete the TUI? There is no rush; carrying it
>   costs almost nothing now that the shared helpers are extracted (Phase 18 S1).
> - Is there a real headless/SSH use case worth keeping the TUI permanently for? (If
>   yes, this phase is cancelled, and the answer is "both, forever" -- a legitimate
>   outcome, not a failure.)
> - Any parity gap that only showed up in daily use?
>
> **Outcome:** retire it. The full user test found the web UI trustworthy enough, raised
> no headless/SSH use case, and the gaps it did find were UX polish (French-language
> feedback, becoming Phase 23 below), not missing parity.

---

## Phase 22 — Retire the TUI

*(Break 4 above resolved: the web UI has earned the TUI's retirement.)*

- [x] W1 · Delete `host/app.py` and `tests/test_app_ui.py`; remove the `--tui` flag.
- [x] W2 · Drop `textual` and `textual-dev` from `pyproject.toml` (note: `textual-dev` transitively provides `textual-serve`, the terminal-in-a-browser fallback — removing it drops that too).
- [x] W3 · Docs sweep — 11 files currently mention Textual/TUI (42 occurrences), heaviest in `docs/user-guide/how-it-works.md`, `docs/getting-started/quickstart.md`, `docs/index.md`; prune the `test-select` scope-table rows for the deleted files.

---

## Phase 23 — Web UI polish from live user testing

*(French-language UX feedback from the full user test that resolved Break 4 above: organize-screen clarity, plan-review polish, corpus browser navigation, and related polish. Session switching (mentioned in that feedback) is deferred to Phase 24 as V7 — it needs its own design pass.)*

- [x] X1 · Keep the target directory visible in the main content area for the whole run (not just before it starts, `host/web/main.py`'s `directory_overview()`), and highlight the selected folder in the sidebar treeview. [#41]
- [x] X2 · Investigate and fix chat text not being selectable/copyable — likely lead: the sidebar-resize drag handler's `document.body.style.userSelect = 'none'` not resetting when a drag ends outside the browser window. [#42]
- [x] X3 · Interleave V16 activity/stage messages chronologically into the conversation thread itself (merge `session.transcript` and `session.activity_log` in `host/web/main.py`), instead of a separate column; `steplog.py`'s per-tool-call step log stays in its own drawer. [#43]
- [x] X4 · Teach `plan_tree_diff` (`host/format.py`) to chain same-file rename+move ops the way `execute_plan` (`server/tools.py`) already does, so each file appears once in the before/after view. [#44]
- [x] X5 · Add a "Reveal in file explorer" action to the plan approval dialog that opens the OS file manager with `plan_ops.json` selected. [#45]
- [x] X6 · Add a label/tooltip to the plan "after" view checkboxes explaining that unchecking excludes that op from execution. [#46]
- [x] X7 · Add vertical connector lines and denser row spacing to all tree views — the sidebar file tree and the plan before/after tree. [#47]
- [x] X8 · Guard the quarantine dir name against agent-proposed taxonomy folder names (case/locale-insensitive) in `server/guards.py`, and steer the taxonomy prompt away from quarantine-adjacent naming. [#48]
- [x] X9 · Add a document preview pane to the organize/run screen, reusing the corpus browser's (V5) detail-pane approach. [#49]
- [x] X10 · Add periodic polling (or a manual refresh) to the corpus browser so it reflects `execute_plan` renames/moves, matching the run page and sidebar tree's existing poll pattern. [#50]
- [x] X11 · Add persistent shell navigation (tabs: Conversation | Corpus | Query | Settings) so users can move freely between views. [#51]
- [x] X12 · In the corpus browser, trigger the document detail pane from a title/row click instead of the selection checkbox; remove the checkbox. [#52]
- [x] X13 · Design and wire in an SVG telcontar logo (White Tree of Gondor + branching roots) matching the gold/silver theme and elvish display face (Phase 19 T8), in the browser tab/header. [#54]
- [x] X14 · Split `docs/developer/modules.md` and `docs/developer/architecture.md` (~880 lines each) into smaller per-area pages and rebuild the `mkdocs.yml` nav — doc-keeper cost scales with page size and both files are touched by nearly every wave. [deferred]

*Once Phase 22 and Phase 23 are both done, telcontar is ready to cut its first official release.*

---

## Phase 24 — Corpus intelligence surfaces and miscellaneous

*(Split out from Phase 21's former Break 3: unlike V4/V5 — which surface data the agent already narrates in the transcript — this is new product surface with no settled design yet. Items use a fresh `Y`-series label — Phase 21 already used `V6`/`V7`/`V10`–`V17` for different, shipped features; see `docs/developer/architecture/web-ui.md`.)*

- [x] Y1 · Knowledge-graph view — `server/graph.py` already builds the graph; currently invisible. Rendering: a ranked-actors table as the primary, sortable surface, with an optional force-directed graph panel behind a toggle (default off); fixed node/edge caps plus a "Top N actors" selector; document/entity/event kind filters, event nodes off by default (naive substring entity↔event matching floods the graph otherwise); node click opens a detail pane (reusing the corpus browser's doc-pane component for document nodes). Own route/nav tab.
- [x] Y2 · Session list/switch/resume view, full scope including cross-restart live resume — persist the session list (target directory, timestamps, status) and enough of each session's LLM history to replay it; add a view to list sessions (grouped by target) and switch between live ones; "Resume" on a dead session re-opens the MCP server subprocess for its target and replays the persisted history into a fresh agent loop, falling back to a read-only transcript view if replay isn't possible. Persist metadata (home index) separately from transcript/history snapshots (per-target `.organizer/`), never LLM-derived corpus text in the home directory. [#53]
- [x] Y3 · Start telcontar in the current working directory by default (not the home folder), keeping the landing-page picker and its "go up a level" controls usable so a different folder can still be chosen; scope the sidebar tree view to the resolved start directory's sub-tree; fall back to the home folder if the cwd is unreadable. [#62]
- [x] Y4 · Fix Azure OpenAI integration `404 Resource Not Found` — align client config with Azure's `AzureOpenAI` pattern (`api_version`, `azure_endpoint`, deployment name as `model`), detecting Azure by an explicit `api_version` or an `*.azure.com` host so existing non-Azure configs are unaffected. [#61]
- [x] Y5 · Add detailed debug logging around LLM endpoint calls (request/response summaries, errors, redacted of keys/content) to aid corporate/Azure troubleshooting; always on, file-only, no flag. [#60]
- [x] Y6 · Quarantine (or fallback: rename with `_empty_` prefix) folders emptied by `execute_plan` moves, per the non-destructive safety rule (`server/guards.py`); disposal policy configurable via an `EMPTY_FOLDER_POLICY` setting (default: quarantine), fully journaled and undoable via `undo_last`. [#57]
- [x] Y7 · Add markdown rendering for chat messages (prompts and LLM output) in the web UI conversation view, sanitized client-side (DOMPurify) and with remote image loads blocked via CSP `img-src`, since assistant turns can echo attacker-planted document text. [#56]
- [x] Y8 · Fix header contrast in dark theme — darken the gold background so the Telcontar logo/title/nav links stay readable. [#55]
- [x] Y9 · Move the document preview pane into the same area as command/step inspection in conversation mode (lower-left), so opening one replaces the other. [#58]

---

## Phase 25 — Reliability, run configuration & session memory

*(Post-release follow-ups from the GH issue backlog. Items use a fresh `Z`-series label.)*

- [x] Z1 · Collapse repeated "Reading documents…" / "Recording documents in memory…" activity-log entries during multi-document batches — `Narrator`/`add_activity` (`host/narration.py`, `host/web/session.py`) only collapse *consecutive* identical phrases, so interleaved batch tool calls (`host/agent.py`) defeat it; collapse by phrase across a batch instead. [#65]
- [x] Z2 · Let an in-flight analysis run recover from a bad LLM config (wrong model name, HTTP 429) without a full telcontar restart — `AgentBridge`/`QuerySession` (`host/web/bridge.py`) build the OpenAI/Azure client once via `make_client` (`host/llm.py`) and hold it for the session's lifetime; add a reload path that re-reads `Settings` (`config/settings.py`) and rebuilds the client mid-session after the user edits config. [#67]
- [x] Z3 · Make the analysis batch size user-settable at run start instead of the hardcoded `_ANALYZER_BATCH_SIZE = 10` (`host/agent.py`) — thread a new `Settings` field through `for_target()` (`config/settings.py`) and expose an input near the steering-instructions starter UI (`host/web/main.py`). [#66]
- [x] Z4 · Change the initial steering-instructions field from `ui.input` to `ui.textarea` in `host/web/main.py`'s starter column, so the first prompt after target-directory selection accepts multi-line detailed instructions. [#68]
- [x] Z5 · Add a persistent per-directory `memory.md` under `.organizer/` (`memory_path` in `config/settings.py`'s `Settings`/`for_target`, resolved via a new `resolve_memory_path()` in `host/paths.py`) holding user instructions and decisions that carry across sessions over the same target directory; fold it into the system/steering prompt build (`host/agent.py`) alongside existing steering-instruction handling. [#64]

---

## Phase 26 — Existing-structure awareness

*(Follow-ups from the GH issue backlog. Single-letter labels A–Z are all used, so items use a fresh `AA`-series label.)*

- [x] AA1 · Make the organize flow aware of an existing directory tree, whether left by an earlier telcontar session or built by hand — detect and assess it before taxonomy design, feed it into the taxonomy prompt (`host/agent.py`), ask the user whether to keep or replace it, and when it is replaced move the old folders to quarantine (`server/guards.py`, `execute_plan`), journaled and undoable. [#70]
- [x] AA2 · Add a headless `telcontar --auto-class` CLI mode (`host/main.py`, no UI, CLI output only) for a target that already has telcontar setup (`.organizer/` plus `INDEX.md`) — analyze new documents, record them in the registry, and move them into the existing directory structure without an approval prompt and without proposing any structure change. [#71]

---

## Phase 27 — LLM compatibility, install docs & folder status

*(Follow-ups from the GH issue backlog.)*

- [x] AB1 · Fix the Azure/OpenAI `400 … Function tools with reasoning_effort are not supported` error on recent models (e.g. `gpt-6-luna`) — add a user-configurable `llm_reasoning_effort` setting (`config/settings.py`, default unset = never sent; select in the web Settings view), and in `host/llm.py`'s `_CompletionsProxy.create` retry once with `reasoning_effort="none"` on the tools rejection (or without the parameter when it is unsupported), sticky per client and logged as a `compat` entry. [#74]
- [x] AB2 · Make a settings change take effect in the live conversation — after "Settings changed — reconnected", the next turn must use the reloaded `Settings` and a rebuilt client: rewrite a superseded `model` kwarg in `host/llm.py`, switch `run_auto_class_cli` to `make_reloading_client`, and stop `save_user_config` leaving a stale plaintext `LLM_API_KEY` behind when the keyring save works. (requires: AB1) [#73]
- [x] AB3 · Docs: recommend `uv tool install telcontar` (PyPI) over `uv tool install git+https://…` as the primary install path (`README.md`, `docs/getting-started/installation.md`). [#75]
- [x] AB4a · Add a red/yellow/green folder-status indicator in the web UI tree view (red: no `.organizer`/registry; yellow: managed but files not yet in the registry; green: up to date) via a new read-only `host/web/folderstatus.py` with lazy, cached, per-root status scans and a legend on the landing page. [#76]
- [x] AB4b · Add a quick "Auto-class" button (landing page, confirm dialog) that brings a yellow folder to green by running the AA2 headless mode as a background web job (`host/autoclass.py` `run_auto_class_for_target` with opt-in `record_in_place`, new `host/web/autoclass_jobs.py`). (requires: AB4a, AB1) [#76]

---

# Telcontar 2.x — the refonte toward 2.0

*(Specification: [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q), French, v0.2, all 32 questions decided. Developer pages: [docs/developer/v2/](docs/developer/v2/index.md) — overview, [decisions](docs/developer/v2/decisions.md), [architecture](docs/developer/v2/architecture.md), and the detailed specs in `docs/developer/v2/specs/`. **Sprint planners and forecasters: read the spec pages an item cites before planning it** — they hold the schemas, rules and acceptance criteria the one-line items below only summarise.)*

*Conventions for Phases 28–38:*
- *Each roadmap phase is one sprint. Spec phases 0–6 map onto Phases 28–38 (see the overview's table). Item text cites requirement IDs (`ARCH-`, `MEC-`, `UC-`, `APP-`, `INT-`, `DEP-`, `Q-`, `ADR-`) and the spec page that details it.*
- *New code goes in the `telcontar/` package; `host/`, `server/`, `config/` are 1.x — frozen until Phase 31 deletes them (ADR-21). 1.x fixes go to `maint/1.x`, not `develop`.*
- *Validation uses the synthetic corpora with ground truth only (ADR-22, `docs/developer/v2/specs/testing-validation.md`). Each phase ends with an **acceptance item** that turns the phase's spec criteria into tests.*
- *◆ Gates are user validation points. Each is an unchecked `[gate]` item at the end of its phase plus a checklist block: `/dev-pipeline` never implements a `[gate]` item, and because it stays unchecked, its phase stays the active milestone — so no sprint starts the next phase until the user ticks the gate and fills its Outcome. A gate may amend later phases' items.*
- *Design choices ADR-24–30 were accepted on 2026-11-28; a sprint planner may still amend one if implementation shows a problem, and records the change on the decisions page.*

---

## Phase 28 — 2.x foundations and proofs of concept (spec phase 0)

*(Spec: `specs/poc-plan.md`, `specs/testing-validation.md`. Before this sprint, outside it: create `maint/1.x` from tag `v1.3.0`, and the maintainer files the SignPath Foundation application — POC-7 needs its outcome (refused for now, 2026-11-29: Windows builds stay unsigned, signing is in the backlog). Spike code goes in `spikes/<poc>/` (never packaged); each POC writes a report page `docs/developer/v2/poc/<poc>.md` and adds it to `mkdocs.yml` nav in the same change.)*

- [x] AC1 · Scaffold the 2.x package beside 1.x: `telcontar/` with `core/`, `cli/`, `daemon/`, `mcp/`, `web/`, `agent/` sub-packages; a `tct` console script printing the version (Typer); `telcontar` added to the wheel packages and to the ruff/mypy/ty paths; `tests/core/`, `tests/contract/`, `tests/journeys/`, `tests/support/` with a `TCT_HOME` autouse isolation fixture; `spikes/` and `benchmarks/` excluded from the wheel. 1.x keeps working unchanged (ADR-21).
- [x] AC2 · Synthetic corpus factory, part 1 — `benchmarks/corpusgen/`: seeded world model, deterministic writers (docx, pptx, xlsx, pdf, md, txt, eml, csv, png), ground-truth manifest + JSON schema, and the `sirh` corpus (French IS/IT project) in sizes S/M/L; S committed under `tests/fixtures/corpora/`, M/L generated into a gitignored cache; byte-identical regeneration test (`specs/testing-validation.md`, ADR-22). (requires: AC1)
- [x] AC3 · Synthetic corpus factory, part 2 — the `household` (English) and `labo` (German/English) corpora; all planted phenomena of the spec table (duplicates, near-duplicates, version families, contradictions, poor fragments, reused slides, Office metadata incl. wrong ones, sensitivity labels, PII, protected/corrupt files, long paths, messy trees); questions with answers and source fragments for `sirh`; `mutate.py` seeded mutation sets with expected file-axis states. (requires: AC2)
- [x] AC4 · POC-1 graph engine — LadybugDB vs DuckDB + DuckPGQ vs SQLite tables on `sirh` M/L projections, journey query set, install on Windows + Linux wheels, rebuild time, p50/p95, disk size, single-writer behaviour; go/no-go per `specs/poc-plan.md`; report `poc/graph-engine.md` (ADR-09, Q-07). (requires: AC3)
- [x] AC5 · POC-2 MCP Python SDK v2 — minimal `MCPServer` with output-schema tool, subscribable resource, translated prompt titles, form elicitation, an MCP App resource, a job-returning long tool, server instructions; driven by SDK v2 and SDK 1.x clients (in a separate venv; 1.x pins `mcp<2`); manual check in Claude Code and opencode by the maintainer; report `poc/mcp-sdk-v2.md` with the SDK's gaps and workarounds (ADR-02). (requires: AC1)
- [x] AC6 · POC-3 tier-0 local inference — GLiNER2.5-multi, GLiNER2.5-multi-Decide / GLiClass, EmbeddingGemma 300M / Qwen3-Embedding 0.6B + a reranker via ONNX Runtime on CPU, on the three S/M corpora (fr/en/de): accuracy, calibration, docs/s, peak RAM, size, licence/origin; go thresholds per spec; report `poc/local-inference.md` with chosen model per task and a non-Chinese alternative (ADR-14, Q-31). (requires: AC3)
- [x] AC7 · POC-4 embedded runtime — Pydantic AI agent on the POC-2 server via its MCP client: tools, prompts, resources, elicitation callback, key from keyring, one OpenAI-compatible provider + optional local endpoint, streaming; dependency weight; report `poc/embedded-runtime.md`; fall back to evaluating fast-agent if a go criterion fails (ADR-15). (requires: AC5)
- [x] AC8 · POC-5 view toolchain — plan-review view built (a) Vite + Preact (Svelte variant optional) single-file and (b) htmx + Alpine.js no-build; each rendered in the ext-apps example host and as a local page through one adapter; report `poc/view-toolchain.md` choosing the stack and the `views/` layout, Node in CI only (Q-16). (requires: AC5)
- [x] AC9 · POC-6 daemon IPC — toy daemon: JSON-RPC over Windows named pipe and Unix socket, start lock, idle stop, `KbClient` used by a CLI and a stdio MCP relay, two concurrent writers to SQLite through the daemon; relay latency, access control (Windows check by the maintainer), client-kill behaviour; report `poc/daemon-ipc.md` (ADR-06, ADR-27).
- [x] AC10 · POC-7 Windows packaging — CI job wrapping the existing PyInstaller output into an MSIX signed with a self-signed test certificate; maintainer installs it on a Windows VM without admin (PATH, a per-user registry verb, clean uninstall); MCPB `binary` server type check; SignPath application date and outcome recorded (step 1 of the SignPath checklist in `specs/integration-deployment.md`); report `poc/windows-packaging.md` with the package-format decision (ADR-20, Q-17).
- [x] AC11 · Phase 28 acceptance — corpus factory tests green (determinism, schema validity, phenomenon counts per manifest); all seven POC pages present in `mkdocs.yml` nav and `mkdocs build --strict` green; `docs/developer/v2/decisions.md` updated with each POC outcome (ADR status → Accepted or amended); a short "Gate G0 brief" section appended to `docs/developer/v2/index.md` summarising decisions for the user. (requires: AC4, AC5, AC6, AC7, AC8, AC9, AC10)
- [x] AC12 · ◆ Gate G0 — decisions recorded: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G0 — decisions recorded
>
> - Read the seven POC reports and the G0 brief. Confirm: graph engine (LadybugDB or plan B), SDK v2 workarounds, tier-0 models and whether tier 0 is recommended per task, embedded runtime framework, view stack, IPC design, how a daemon started by `tct mcp` survives the MCP host on Windows (POC-6, S9). The package format is already decided (2026-11-29): unsigned per-user MSI; MSIX waits for signing.
> - Confirm or amend ADR-24–30 if a POC informed them.
> - Amend items of Phases 29–38 if a decision changed them.
> - Run the maintainer checks listed as pending in the POC reports (Claude Code and opencode with POC-2; real LLM and Windows keyring with POC-4 (run `keystore.py check` first: 1.x uses the same keyring entry); Windows pipe cross-user refusal, or defer to G2, with POC-6; `.mcpb` in Claude Desktop with POC-7 (its MSIX checks are optional until signing is scheduled); Windows installs and laptop figures with POC-1 and POC-3; on a clean Windows PC without developer tools, check that LadybugDB and its `fts` extension load with the bundled OpenSSL DLLs (POC-1); with POC-5, a real MCP Apps client renders the plan view and records a decision, and check that it declares MCP Apps) and record each result in its report.
>
> **Outcome:** Validated on 2026-12-05 by the maintainer (G0 acceptance book, decision D-13: go); ticked and written by Claude Code at the maintainer's explicit request. Graph engine: Relate 1.5.0 by default, LadybugDB 0.23.0 as fallback, behind the graph access layer. Windows: 2.0 ships natively on x64 and ARM64, as an unsigned per-user MSI built with WiX 7.0.1 (zip as fallback). Approval without the form happens outside the model; unattended runs cannot apply a plan until the Phase 35 policy mode. Tier 0 is optional: entities and PII local, classification opt-in. Embedded agent: Pydantic AI without `pydantic-ai-skills`, Chat Completions and Responses selectable per provider, one keyring entry per provider. ADR-24 to ADR-30 confirmed. Deferred: opencode (Phase 32), cross-user pipe refusal on a client machine (gate G2). Details: `docs/developer/v2/decisions.md`, "Gate G0 decisions".

---

## Phase 29 — Repository, scan and document state L0–L1 (spec phase 1, part 1)

*(Spec: `specs/repository.md`, `specs/document-state.md`, `specs/safety-policy.md` (invariants). The CLI does not exist yet: tests drive the core through `InProcessClient`.)*

- [x] AD1 · Core foundations: `KbClient` interface + `InProcessClient` (ADR-27); local-state paths via `platformdirs` under one root overridable by `TCT_HOME` (ADR-26); user `config.toml` loading; structured error type with stable codes (`specs/mcp-surface.md` error list).
- [x] AD2 · Port the 1.x safety primitives into `telcontar.core.safety`, with their tests rewritten against the new API: path confinement (symlink/junction escape refused), no-overwrite collision policy, injection-resistance delimiter (M10), keyring secret store; no import from `server/` or `host/` (ADR-21, `specs/safety-policy.md` invariants 2, 4, 5). **G0 amendment (2026-12-05):** the model key lives in one keyring entry per provider, own to 2.x; the 1.x entry (service `telcontar`, key `llm_api_key`) is only read, never modified or deleted (G0 point 2).
- [x] AD3 · `.tct/` repository layer: `kb_init` (kb.toml schema v1, ULID `kb_id`), `.tctignore` via pathspec (`.tct/` and trash always excluded), JSONL shard writer/reader with last-write-wins, tombstones, atomic compaction, truncated-line recovery and sync-conflict-copy merge (ADR-25, `specs/repository.md` record files). Keep identifiers path-free and file access behind a `Source` interface (ADR-19). (requires: AD1)
- [x] AD4 · Identifiers and document/content records: `doc_id` (ULID lineage) vs `content_id` (sha256), document and content record schemas with per-field provenance (`specs/document-state.md` provenance), version history on modification (ADR-24). (requires: AD3)
- [x] AD5 · SQLite operational state (`state.db`): schema with migrations versioning, inventory tables, FTS5 table created empty, `rebuild` from `.tct/records/` (MEC-02, ADR-07). (requires: AD4)
- [ ] AD6 · Scanner: walk honouring `.tctignore`, size+mtime short-circuit then sha256, file-axis states new/unchanged/modified/moved/missing/duplicate/ignored, L0 records, scan as a resumable job object (job runner in-process for now) (MEC-03). (requires: AD5)
- [ ] AD7 · L1 pre-qualification: deterministic deductions from filename, path, Office core properties and PDF info (title, author, dates), recorded with sources `filename`/`path`/`embedded` and confidences; profile-agnostic until Phase 30's profiles (MEC-03, MEC-04). (requires: AD6)
- [x] AD8 · Base history (MEC-07 part 1): `.tct/journal/history-YYYY-MM.jsonl` writer/reader, events for init, scan, record changes, migration; query API with paging and `since` (the future `tct log` / `kb_log`). (requires: AD3)
- [ ] AD9 · Phase 29 acceptance — on the three S corpora and `sirh` M: init → scan → seeded mutations (`mutate.py`) → rescan gives 100 % file-axis accuracy vs expected states; unchanged rescan hashes nothing; deleting `state.db` then rebuild gives identical state; compaction and crash-recovery property tests; `TCT_HOME` isolation check (`specs/document-state.md` acceptance 1–3). (requires: AD6, AD7, AD8)

---

## Phase 30 — CLI, status, reliability, profiles v2, extraction and 1.x migration (spec phase 1, part 2)

*(Spec: `specs/daemon-cli.md` (CLI), `specs/document-state.md`, `specs/profiles.md`, `specs/migration-1x.md`. The 1.x code still exists in this phase: use it to generate the migration fixture before Phase 31 removes it.)*

- [ ] AE1 · Profiles v2 (MEC-22, Q-32, ADR-12): Markdown + YAML front-matter loader, JSON Schema v1, inheritance (`extends`), translated labels, versioning; built-in `generic` (default) plus the three 1.x profiles converted to `telcontar/profiles/*.md`; `tct profile convert <toml>`; per-base `.tct/profile.md`.
- [ ] AE2 · Reliability (MEC-05): per-field score from source weight × confidence, profile importance, aggregates per folder / type / base; level computation from required fields; `stale` computation from field `basis` (`specs/document-state.md`). (requires: AE1)
- [ ] AE3 · Text extraction port (whole document): markitdown + extract-msg from 1.x `server/extract.py` into `telcontar.core.extraction`, local text cache keyed by `content_id`, `failed` marker with reason on encrypted/corrupt files; fragments come in Phase 33.
- [ ] AE4 · `tct` CLI v1 (Typer + Rich, `--json` everywhere, exit codes per spec): `init`, `scan`, `status` (filters `--path --state --type`, deterministic suggestions), `log`, `show <doc>`, `diff <date|id>`, `rebuild --index`, `stats --json`; all through `KbClient` (in-process for now); one JSON schema shared by `status --json` and the future `kb_status` (`specs/daemon-cli.md`, `specs/document-state.md`). (requires: AE2)
- [ ] AE5 · Root `README.md` identity-sheet renderer with `tct:begin/end` markers, read-back of edits inside markers as `confirmed` / `human`, untouched text outside (MEC-06, Q-12) — data model and renderer only; discovery fills it in Phase 34.
- [ ] AE6 · 1.x fixture: a script that runs the 1.3 server tools (`record_document`, `propose_quarantine` + `execute_plan`, events, memory) on the `sirh` S corpus without an LLM and commits the resulting `.organizer/` + `_quarantine/` under `tests/fixtures/organizer-1x/` — must land before Phase 31 deletes 1.x.
- [ ] AE7 · Migration `.organizer/` → `.tct/` (`tct migrate [--dry-run]`, auto-offer on open): mapping table of `specs/migration-1x.md` (records with `migrated_1x` provenance, entities/relations as proposed, events, memory, legacy logs copied, `_quarantine/` → trash via an approval-gated migration plan stored for Phase 32's plan engine — until then `--dry-run` and the record import only), idempotent, resumable, `.organizer/` renamed not deleted (Q-24, MEC-01). (requires: AE1, AE6) **G0 amendment (2026-12-05):** also a one-time, read-only migration of the 1.x model key: copy it to the 2.x per-provider entry when the user confirms, and leave the 1.x entry untouched (G0 point 2).
- [ ] AE8 · Phase 30 acceptance — CLI end-to-end tests on the three S corpora (golden `status`/`log`/`show` outputs, `--json` schema validation); profile round-trip and inheritance tests; migration tests on the 1.x fixture (all records present, idempotent re-run, interrupted re-run); status benchmark report (`benchmarks/`) for gate G1. (requires: AE4, AE5, AE7)
- [ ] AE9 · ◆ Gate G1 — `tct status` reliable on three synthetic corpora: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G1 — `tct status` reliable on three synthetic corpora
>
> - Run `tct init`, `tct scan`, `tct status`, `tct log`, `tct show`, `tct diff` on `sirh`, `household` and `labo` (S), then on a copy after `mutate.py`. Optionally on a folder of your own.
> - Read `tct migrate --dry-run` on a copy of the 1.x fixture (and optionally on a copy of a real 1.x directory).
> - Judge readability of the status output and suggestions; amend Phase 31+ if needed.
>
> **Outcome:** *(pending)*

---

## Phase 31 — Daemon, MCP SDK v2, 1.x removal and the read surface (spec phase 2, part 1)

*(Spec: `specs/daemon-cli.md`, `specs/mcp-surface.md`. This phase deletes the 1.x code — the `mcp<2` pin blocks SDK v2 — so AF2 runs before AF3.)*

- [ ] AF1 · Daemon (`tct daemon`): on-demand start with start lock, handshake with version/protocol check, per-base writer lock (second daemon gets read-only), idle stop, crash recovery, job runner with checkpoints and resumable jobs, logs without document content; `DaemonClient` over JSON-RPC (named pipe / Unix socket, OS-user ACL); CLI switched to it, `--in-process` kept for tests (ADR-06, ADR-27, ARCH-05). **G0 amendment (2026-12-05):** socket under the data directory, not `$XDG_RUNTIME_DIR`; handshake rule for older and newer clients; Windows launch by WMI with resume at next start as fallback (D-08; prove it on a managed PC in this phase); pipe DACL and client-side owner check; the daemon takes its directories as arguments (a WMI launch inherits no environment) (POC-6).
- [ ] AF2 · Remove 1.x: delete `host/`, `server/`, `config/`, the 1.x tests, `profiles/*.toml` (converted copies live in `telcontar/profiles/`), NiceGUI/openai/plyer dependencies and the old entry points; `telcontar` becomes an alias of `tct` with a one-line notice; bump `mcp` to SDK v2; mark the 1.x user/developer doc pages with an admonition pointing to `maint/1.x` (full docs rewrite in Phase 38); prune `/test-select` scope references to deleted paths (ADR-21). (requires: AF1)
- [ ] AF3 · `tct mcp` stdio facade on SDK v2: relays to the daemon, no own state, reconnects after a daemon restart, startup < 1.5 s; server instructions (INT-05, < 400 tokens, en/fr/de); annotations and output schemas on every tool; structured errors with stable codes; explicit state ids (ARCH-02, ARCH-04, ARCH-06). (requires: AF2) **G0 amendment (2026-12-05):** startup budget test; import nothing heavy before the first response; measure the worst run, not the median; connect lazily; resend only read-only methods after a lost connection (POC-2, POC-6).
- [ ] AF4 · Read surface: tools `kb_init`, `kb_scan` (job), `kb_status`, `kb_log`, `doc_list`, `doc_get`, `doc_text` (whole text for now, through the egress log); resources `tct://kb/status` (subscribable), `kb/log`, `doc/{id}`, `doc/{id}/text`, `job/{id}`; pagination (`specs/mcp-surface.md`). (requires: AF3) **G0 amendment (2026-12-05):** notify both subscription eras (`resources/subscribe` on 2025-11-25, `listen` on 2026-07-28); test the private subscribe hook on every SDK bump (POC-2).
- [ ] AF5 · Jobs over MCP: `job_status`, `job_cancel`, the `task_capable` flag on long tools so they switch to the Tasks extension when the SDK supports it; progress reporting. (requires: AF3)
- [ ] AF6 · File watching (MEC-17 part): `watchdog` in the daemon, debounced, marks inventory dirty, notifies `kb/status` subscribers, schedules an incremental scan when `auto_scan` is on. (requires: AF4) **G0 amendment (2026-12-05):** notify both subscription eras, as AF4.
- [ ] AF7 · Phase 31 acceptance — contract suite (SDK v2 client; SDK 1.x client from a separate venv for back-compat): annotations, schemas, pagination, error codes, resource subscription; daemon concurrency tests (two CLIs + one `tct mcp` on one base), client-kill-during-scan, daemon-kill-during-job resume, idle stop; coverage gate (core ≥ 90 %, overall ≥ 85 %) wired into CI (`specs/daemon-cli.md` and `specs/mcp-surface.md` acceptance). (requires: AF4, AF5, AF6) **G0 amendment (2026-12-05):** contract tests for S2, S5, S6 and S10 on both OSes; a Windows test that closes a kill-on-close job and expects the daemon to live; crash-recovery tests must not depend on a daemon owned by an MCP host on Windows (POC-6).
- [ ] AF8 · POC clean-up 1/6 — POC-6 daemon spike (2026-12-05): create the annotated tag `g0-spikes` on the last commit that holds every spike (the reports link their code to it); move `spikes/daemon-ipc/probe_pipe.ps1` to `scripts/windows/` (the gate G2 pipe check uses it); check that the AF7 contract tests cover scenarios S2, S5, S6, S8, S9 and S10 of the POC (the WMI launch probe becomes a Windows contract test); delete `spikes/daemon-ipc/` and `.github/workflows/poc-daemon-ipc.yml`; in the POC-6 report, point the code links and the "Reproduce" section at the tag; `mkdocs build --strict` green. (requires: AF7)
- [ ] AF9 · CI on Windows ARM64 (D-14): add a `windows-11-arm` job beside the x64 Windows job, running the 2.x test suite and a `tct` smoke test; it can only work once 1.x is gone, because `onnxruntime` 1.20.1 and `httptools` 0.8.0 (1.x dependencies) have no `win_arm64` wheel; fix any dependency that has no ARM64 wheel (`cryptography` needs 51 or later). (requires: AF2)

---

## Phase 32 — Plans, approval, write tools, prompts, skills and runtime install (spec phase 2, part 2)

*(Spec: `specs/safety-policy.md`, `specs/mcp-surface.md`, `specs/integration-deployment.md`, `specs/workflows.md` (health check slice).)*

- [ ] AG1 · Plan model and preview: `plan_create`, `plan_add_ops` with the typed ops (move, rename, mkdir, trash, quarantine, archive, write_file, set_category) referencing `doc_id`s, plan lifecycle states, `plan_preview` diff + checks (collisions, 260/400 path length, pathvalidate names, emptied folders, quarantined/excluded docs) and a `confirm_token` (`specs/safety-policy.md`).
- [ ] AG2 · Plan execution and recovery: `plan_apply` (destructive annotation, idempotent, continues a partial apply), per-plan undo journal, records re-homed, trash into `.tct/bin/<batch>/` with manifest; user-only CLI `tct undo`, `tct restore`, `tct purge`; CI static check that no deletion API is called outside the purge module (MEC-18, Q-10, ADR-10). (requires: AG1)
- [ ] AG3 · Approval: `APPROVAL_MODE` enforced server-side (`always`, `destructive_only` matching its doc at last, `never`; `policy` reserved for Phase 35 — ADR-30), approval paths elicitation → two-step fallback with `confirm_token`; declined/cancelled elicitation leaves the plan pending; finish AE7's `_quarantine/` → trash migration plan (ADR-11, ARCH-03). (requires: AG2) **G0 amendment (2026-12-05):** ask through `Resolve(...)`; a client `cancel` leaves the plan pending; the `confirm_token` the model sees never applies a plan: without the form, approval happens outside the model, in `tct` or the local app (D-03). Unattended runs (scheduled tasks, headless clients that auto-cancel) cannot apply a plan until Phase 35's policy mode decides (see AJ2).
- [ ] AG4 · Write tools: `doc_set_metadata` (profile validation, provenance required, evidence rule, human fields never overwritten by a model), `doc_set_state` (validate, exclude, stale, quarantine marker), `note_save` (`.tct/notes/`, `memory.md`), resource `tct://kb/memory` (MEC-04, MEC-15, Q-21).
- [ ] AG5 · Prompts and skills packaging: the seven prompt ids with en/fr/de titles, descriptions and texts (ADR-29), language selection at server start; `skills/` in Agent Skills format with scripts calling `tct … --json`; skill `tct-check` duplicate-cleanup slice (exact duplicates → trash plan for non-canonical copies) as the first end-to-end journey (`specs/workflows.md` health check). (requires: AG3, AG4)
- [ ] AG6 · `tct install` / `uninstall` / `--list` for Claude Code, Claude Desktop, opencode, VS Code, Hermes, Mistral Vibe Code: merge-preserving config writers with backups, skills export, deny-rule proposals where supported, install manifest for exact uninstall; Claude plugin folder + GitHub marketplace layout (INT-01, INT-02, INT-04). (requires: AG5)
- [ ] AG7 · Phase 32 acceptance — scripted runtime (`tests/support/scripted_runtime.py`, first version) runs the duplicate-cleanup journey on `sirh` S three ways (elicitation accepted / declined / unsupported → two-step), then `tct undo` restores byte-for-byte; property test apply+undo on random plans; approval-mode matrix; `tct install`/`uninstall` golden-file round trip per runtime; gate G2 checklist written into the gate block (`specs/safety-policy.md`, `specs/mcp-surface.md`, `specs/integration-deployment.md` acceptance). (requires: AG5, AG6) **G0 amendment (2026-12-05):** the third case is "no elicitation: the plan stays pending until approved in `tct` or the app" (D-03), not a two-step approval through the model; add the cases "client auto-cancels" (plan stays pending) and "unattended run" (cannot apply, until Phase 35).
- [ ] AG8 · ◆ Gate G2 — one journey end to end in two runtimes: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G2 — one journey end to end in two runtimes
>
> - `tct install claude-code` and `tct install opencode`; in each, run the `check` prompt on a copy of `sirh` S: duplicates found, trash plan previewed, approved by elicitation (and once through the approval in `tct` or the app, for a client without the form), applied; then `tct undo` from a terminal.
> - On Windows: check the named pipe refuses another OS user; check `tct install` on the Windows config paths.
> - Note friction in prompts, instructions and tool descriptions; amend Phases 33+ if needed.
>
> **Outcome:** *(pending)*

---

## Phase 33 — Fragments, analysis pipeline, tier-0 local inference, search (spec phase 3, part 1)

*(Spec: `specs/knowledge-model.md` (fragments), `specs/mcp-surface.md` (analysis contract), `specs/local-inference.md`, `specs/safety-policy.md` (egress, sensitivity), `specs/document-state.md` (L2–L3, budget).)*

- [ ] AH1 · Fragmenter per format (pptx slide, pdf page, docx/md/html section, xlsx sheet/row blocks, eml/msg message, text blocks), poor-fragment merge (< 30 tokens → next), fragment ids and text hashes, token counts; `doc_text` by fragment or range, full read never truncated (MEC-19, Q-30, ADR-16). **G0 amendment (2026-12-05):** add a `.docx` extraction test on a fresh dependency resolution (the `lxml` 6.2.0 break, POC-3).
- [ ] AH2 · Egress and sensitivity in `doc_text`: egress decision + log per fragment, `allowlist_dirs`, local-only mode; Purview label reading, PII detection (regex now, tier 0 when installed), allow/mask/block per class, default off (DEP-03, MEC-16, Q-26). (requires: AH1) **G0 amendment (2026-12-05):** PII = regex for email, phone and IBAN, plus the model for persons (POC-3).
- [ ] AH3 · Budget ledger and estimates: token estimation per fragment, bundled price table, per-base cap, estimate returned before bulk work, ledger entries per operation/document (MEC-12, APP-05). (requires: AH1)
- [ ] AH4 · `telcontar[local]` tier 0: ONNX Runtime inference for the models chosen at G0, `tct models list|pull|verify` with hardware check, hashes, mirror setting, licence/origin display; global per-task routing in user config with fallback to `runtime` when a model is missing (ADR-14, Q-31, `specs/local-inference.md`). **G0 amendment (2026-12-05):** models as chosen in POC-3 (GLiNER2.5 multi int4 for entities and PII; multi-Decide q8 only for opt-in classification); our own export and quantisation with a fidelity test against fp32; `onnxruntime` and `tokenizers` only (no `gliner2`, no PyTorch); `tct models` shows hardware check, size, measured speed, quality, licence and origin so the user decides (D-04); native wheels on Windows ARM64.
- [ ] AH5 · `analyze` tool and worklists (ADR-28): local stages per routing, cost estimate and cap check, worklist batches sized for the runtime context, progress tracking for resume, read-once guarantee per `basis`; L2/L3 level transitions and `stale`/`failed` markers. (requires: AH3, AH4) **G0 amendment (2026-12-05):** routing defaults: entities and PII local, prequalification and classification through the runtime; classification by tier 0 is opt-in only, with its measured quality shown (G0 point 3); cost estimates count minutes of local CPU time.
- [ ] AH6 · Skill `tct-analyse-document` (skim L2 / full L3) using `analyze` → `doc_text` → `doc_set_metadata`, with the profile schema as a referenced resource; `tct analyze --reproduce-by <producer>` path for re-producing one producer's fields. (requires: AH5)
- [ ] AH7 · Search: FTS5 index over content records, fragment text (from cache) and notes; BM25 ranking; `search` tool; index maintained incrementally and rebuilt by `tct rebuild --index`. (requires: AH1)
- [ ] AH8 · Phase 33 acceptance — fragment counts vs manifest on all formats; scripted runtime analyses `sirh` S to L3 and `household` S to L2; re-running analysis on an unchanged corpus sends zero fragments; modifying one slide re-analyses one fragment; local-only mode blocks every fragment; tier-0 benchmark report (accuracy, calibration, docs/s, RAM) on the three corpora (`specs/local-inference.md` acceptance). (requires: AH2, AH6, AH7) **G0 amendment (2026-12-05):** tier-0 acceptance uses measured floors instead of 5 docs/s and per-language classification thresholds: entities and PII at least 0.2 docs/s at 1,000 tokens on 2 vCPU (POC-3); no throughput floor for opt-in classification, which reports its accuracy (G0 point 3).
- [ ] AH9 · POC clean-up 2/6 — POC-3 local-inference spike: check that `models.toml` (revisions and SHA-256) and the port of the `gliner2` prompt and decoding live in `telcontar/` (AH4), and the speed and quality harness in `benchmarks/`; delete `spikes/local-inference/`; in the POC-3 report, point the code links and "Reproduce" at the tag `g0-spikes`; `mkdocs build --strict` green. (requires: AH8)

---

## Phase 34 — Knowledge graph, concepts, knowledge units, discovery and dialogue (spec phase 3, part 2)

*(Spec: `specs/knowledge-model.md`, `specs/workflows.md` (UC-DEC, UC-DIA), `specs/repository.md` (identity sheet).)*

- [ ] AI1 · Graph access layer + engine chosen at G0 (pinned version): node/relation schema of the core ontology with relation properties (source, producer, confidence, evidence, validity, status), projection from `.tct/records/graph/` and `ku/`, `rebuild` job, `tct rebuild --graph` (MEC-08, MEC-09, ADR-09). **G0 amendment (2026-12-05):** engine decided at G0 (D-01): **Relate 1.5.0 by default, LadybugDB 0.23.0 as fallback**, both behind the graph access layer with one contract test suite; pin `relate-db` (wheel built by us for `win_arm64`, see AM3) and `ladybug` (vendored `fts` pinned by SHA-256, only where LadybugDB publishes it; none for `win_arm64`); bulk load with the full CSV dialect and a value check; rebuild on version change; all graph calls of a base on one engine thread; `graph_query` passes an `EXPLAIN` check (Relate); only the daemon opens the database; add `DECIDED_BY` to the ontology; run the POC-1 spike again for both engines on Windows before pinning.
- [ ] AI2 · `graph_upsert` and `graph_query`: write path through records then projection; read-only bounded Cypher (write clauses rejected by parsing, row/time/depth limits) returning rows + traversed subgraph + per-source paths (MEC-08, `specs/knowledge-model.md`). (requires: AI1) **G0 amendment (2026-12-05):** allow-list parser (single statement, reading clauses only) for both engines; the 50-string fuzz list adds `LOAD`, `COPY`, `EXPORT`, `IMPORT`, `INSTALL`, `LOAD EXTENSION`, `ATTACH`, `CALL` and stacked statements; Relate also through its read-only handle and `EXPLAIN` check (POC-1).
- [ ] AI3 · Concepts and entities: SKOS concepts with lifecycle proposed/validated/merged/rejected, profile domain concept types, glossary resource `tct://kb/glossary`, entity resolution (RapidFuzz candidates + model + human, reversible merges); import of migrated 1.x entities/events (MEC-10, MEC-07 part 2). (requires: AI2)
- [ ] AI4 · Knowledge units and contradictions: common typology + profile extension, `ku_upsert`, validity, contradiction records with user-only resolution and justification (MEC-11, Q-08, Q-29). (requires: AI2)
- [ ] AI5 · Discovery journey UC-DEC: prompt `discover`, skill `tct-discover`, resumable discovery session, `tct sample` (10 % capped at 30 per round, reasons recorded), hypotheses with status/confidence/evidence, stop criterion, elicitation for confirmations, identity sheet filled and rendered to `README.md`, resource `tct://kb/readme` (Q-27, MEC-06). (requires: AI3)
- [ ] AI6 · Dialogue journey UC-DIA: prompt `ask`, skill `tct-dialogue`, graph-first retrieval with FTS entry points, superseded documents never cited as current, sourced answers, persistence via `note_save` and corrections as relations, path-list / Mermaid fallback for the subgraph (ADR-13, Q-20, Q-21). (requires: AI3, AI4) **G0 amendment (2026-12-05):** accent-insensitive entry points: Relate folds accents in its full-text index; for the LadybugDB fallback use folded text in the graph index, or FTS5 from `state.db`.
- [ ] AI7 · Phase 34 acceptance — graph rebuilt == graph built incrementally; `graph_query` write-rejection fuzz list; scripted discovery on `sirh` M (sheet matches world model, ≤ 30 docs/round, ≤ 3 rounds, resume after daemon restart); scripted dialogue on the `sirh` question set (≥ 90 % correct, ≥ 90 % source match, 0 superseded citations); graph benchmark report (`specs/workflows.md`, `specs/knowledge-model.md` acceptance). (requires: AI5, AI6) **G0 amendment (2026-12-05):** compare property values, including empty versus missing; run on both engines. **G0 amendment (2026-12-05):** the benchmark report includes the memory of both engines (Relate holds the whole graph: 1.2 GB on L in POC-1) and sets a budget.
- [ ] AI9 · POC clean-up 3/6 — POC-1 graph-engine spike, first part: port the projection, the nine journey queries and the contract checks (read-only boundary, accents, `EXPLAIN`, bulk-load value check) into `tests/` and `benchmarks/`; delete the adapters, `bench.py`, `findings.py`, `concurrency.py`, `offline.py`, `wheels.py` and `poc-graph-engine.yml`. **Keep** `relate_check*`, `relate_checks.py`, `dll_check.py`, `spikes/g0-kit/` and `poc-win-arm64.yml` until AM10: AM3 reuses the wheel build and the clean-PC kit. Point the POC-1 report links at the tag `g0-spikes`. (requires: AI7)
- [ ] AI8 · ◆ Gate G3 — Alpha 2.0.0a1: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G3 — Alpha 2.0.0a1 (discovery and dialogue end to end)
>
> - Run `discover` then `ask` in Claude Code and one other runtime on `sirh` M; read the identity sheet, answers and cited sources; try a correction ("this document is obsolete").
> - Review the benchmark reports.
> - If satisfied: `/release` as `2.0.0a1` (develop → main PR, tag, prerelease).
>
> **Outcome:** *(pending)*

---

## Phase 35 — Organisation: taxonomy, policy approval, ventilation and review apps (spec phase 4)

*(Spec: `specs/workflows.md` (UC-PDC, UC-VEN), `specs/safety-policy.md` (policy), `specs/app-runtime.md` (shared views), `specs/mcp-surface.md` (MCP Apps). View stack per G0.)*

- [ ] AJ1 · Taxonomy model: versioned YAML in `.tct/taxonomy/` (categories, definitions, inclusion/exclusion, examples, conventions, status draft/validated/applied), profile templates (Q-23), `taxonomy_save`, resource `tct://kb/taxonomy`, placements with confidence, plan-vs-disk gaps; physical by default, virtual via `set_category` (Q-09, MEC-14).
- [ ] AJ2 · Policy (MEC-21, ADR-11): versioned `.tct/policy/policy-vN.yaml`, `policy_propose` tool, user-only approval (`tct policy show|approve|revoke`, elicitation answered by the user), op-level conformance in `plan_preview`, `APPROVAL_MODE=policy` with control sample (ADR-30). (requires: AJ1) **G0 amendment (2026-12-05):** decide here whether unattended runs may apply a plan under an approved policy (G0 point 4); until then they cannot.
- [ ] AJ3 · Taxonomy journey UC-PDC: prompt `taxonomy`, skill `tct-taxonomy`, level-by-level proposal/validation, simulation (distribution, unclassifiable share, path checks), plan generation; elicitation fallback per level. (requires: AJ1)
- [ ] AJ4 · Ventilation UC-VEN: `placement_suggest` (rules, neighbours, tier-0 hierarchical classifier with beam), LLM stage via `analyze` worklists, human stage batch, calibration on validated documents (`tct ventiler --calibrate`), `tct ventiler` autonomous inside the approved policy with report and undo; prompt `ventilate`, skill `tct-ventilate` (Q-14). (requires: AJ2)
- [ ] AJ5 · Shared-views infrastructure: `views/` toolchain from POC-5, adapter (ext-apps bridge vs daemon HTTP API), daemon local HTTP server (127.0.0.1, random port, token, `Origin` check, lazy start), `ui://tct/*` resources, local-link fallback in tool results, i18n catalogue for views (APP-02, DEP-02). **G0 amendment (2026-12-05):** adopt the POC-5 layout; CI staleness check and Node job; serve the daemon page without `eval`; test every view in a browser under that policy; give each view its own decision token in the result `_meta` (not in the structured content) and use the `visibility` hint, not only the client's declared capabilities. Claude Desktop declares MCP Apps but no elicitation (G0 book R-08): its plan approval goes through the view; hosts that declare neither approve in `tct` or the app (D-03, D-06).
- [ ] AJ6 · Review views: plan review / policy approval (`ui://tct/plan`), taxonomy tree editor with drag and drop and counts (`ui://tct/taxonomy`), batch review (`ui://tct/review`) for ventilation stage 5; component tests in both adapters. (requires: AJ5) **G0 amendment (2026-12-05):** add a plan amendment operation for drag-and-drop edits and a keyboard path; keep the server-side filter for app-only tools.
- [ ] AJ7 · Phase 35 acceptance — taxonomy AMI ≥ 0.8 vs latent categories on the three corpora; simulated distribution == applied; ventilation ≥ 90 % accuracy with calibrated thresholds and ≥ 60 % decided by stages 1–3 with tier 0; policy auto-apply honours thresholds and the control sample; apply + undo byte-for-byte; HTTP token/Origin refusal tests; ventilation benchmark report. (requires: AJ3, AJ4, AJ6)
- [ ] AJ8 · POC clean-up 4/6 — POC-5 view-toolchain spike: check that `views/`, its CI staleness check and the Node job (AJ5) replace it, and that the CSP/no-`eval` browser test of the daemon page exists; delete `spikes/view-toolchain/`; in the POC-5 report, point the code links and "Reproduce" at the tag `g0-spikes`. (requires: AJ7)

---

## Phase 36 — Structuring: bundles, capitalisation, derived registers, health check (spec phase 5)

*(Spec: `specs/workflows.md` (UC-BUN, UC-CAP, health check), `specs/knowledge-model.md` (relations, contradictions).)*

- [ ] AK1 · `bundle_candidates` job: exact duplicates, near-duplicates (datasketch MinHash/LSH on fragment text), name families (RapidFuzz), graph communities, optional tier-0 embedding/reranker pre-sort. **G0 amendment (2026-12-05):** graph communities run as a job through `networkx`.
- [ ] AK2 · Bundles UC-BUN: bundle records and `bundle_upsert`, typed document relations with evidence (duplicate, version of, supersedes, complements, contradicts), member roles, bundle sheet, contradiction arbitration by elicitation, actions by plan; resource `tct://bundle/{id}`; prompt `bundles`, skill `tct-bundles`; bundle comparison view `ui://tct/bundle` (Q-11 merge stays out). (requires: AK1)
- [ ] AK3 · Capitalisation UC-CAP: profile criteria, KU extraction or targeted analysis, value score with justification, four dispositions (Q-28), batch validation in `ui://tct/review`, plan (archive after extraction, trash no-value); prompt `capitalise`, skill `tct-capitalise`.
- [ ] AK4 · Derived registers on demand: decisions log, glossary, actors directory, chronology — Markdown exports into `.tct/notes/registers/` (or a chosen folder by plan), regenerable; plus on-demand `INDEX.md`/`manifest.json` exports replacing 1.x systematic outputs. (requires: AK2)
- [ ] AK5 · Health check `tct check` / prompt `check`, full version: superseded docs in reference zones, open contradictions, docs outside plan, long paths, non-conforming names, low-reliability zones, each finding linked to its journey. (requires: AK2)
- [ ] AK6 · Phase 36 acceptance — bundles: 100 % exact duplicates, pairwise relation F1 ≥ 0.85 at 10 % scripted error, all planted contradictions surfaced; capitalisation agreement ≥ 80 % and no in-force-decision holder proposed for trash; a scripted "beta scenario" runs all six journeys in sequence on `sirh` M; bundles benchmark report. (requires: AK3, AK4, AK5)
- [ ] AK7 · ◆ Gate G4 — Beta 2.0.0b1: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G4 — Beta 2.0.0b1 (the six journeys complete)
>
> - Run the six journeys on `sirh` M and one other corpus in a supported runtime, including taxonomy apply + full undo, ventilation inside a policy, bundles and capitalisation reviews in the views.
> - Review all benchmark reports; decide the embedded runtime's 2.0 scope is still the minimal one (or widen it).
> - If satisfied: `/release` as `2.0.0b1`.
>
> **Outcome:** *(pending)*

---

## Phase 37 — Local app, embedded runtime and setup wizard (spec phase 6, part 1)

*(Spec: `specs/app-runtime.md`, `specs/integration-deployment.md` (wizard), `specs/profiles.md` (editor).)*

- [ ] AL1 · App shell: `tct app` (browser, or pywebview window where installed), navigation over the seven screens, first-run language choice, en/fr/de catalogues with a CI missing-key check (APP-01, APP-06, Q-25). **G0 amendment (2026-12-05):** the en/fr/de catalogues live in `views/shared/strings/` and are inlined at build time.
- [ ] AL2 · Remaining screens: known bases and initialisation; dashboard (status, reliability map with d3-hierarchy, suggestions) also as `ui://tct/dashboard`; journal and undo (user-only actions); settings (embedded runtime provider/model, routing, egress, language, profile editor generated from the schema + Markdown body) (APP-01, APP-03–05, MEC-22). (requires: AL1)
- [ ] AL3 · Embedded runtime (Pydantic AI, or the G0 alternative) in the daemon: restricted to the telcontar server, key in keyring, ported `reasoning_effort` retry, drives the same skills; 2.0 scope = bulk analysis (`tct analyze`), ventilation LLM stage (`tct ventiler`), right-click actions, scheduled tasks; cost estimate and job report (ADR-05, ADR-15). **G0 amendment (2026-12-05):** Pydantic AI core without `pydantic-ai-skills` (D-05): skills through the core deferred capability; handler always registered, URL elicitation refused, `tool_error_behavior='failed'`, instructions on, exact-tool-set test, version pins with contract tests on each bump. **Both Chat Completions (default) and the Responses API, selectable per provider** (G0 point 1). Keys: one keyring entry per provider, own to 2.x; the 1.x entry (service `telcontar`, key `llm_api_key`) is read once to migrate and never modified (G0 point 2). The runtime never approves through the model.
- [ ] AL4 · Subgraph view `ui://tct/subgraph` (Cytoscape.js or Sigma.js), read-only v1, opened from dialogue answers, click opens the record/fragment (specification 6.6).
- [ ] AL5 · Setup wizard `tct setup` + app first screen: language, runtime detection and install with deny rules, model access, optional tier 0 with hardware check and pull, first base with discovery cost estimate, final check; before applying, the wizard lists every system change it will make (config files, registry verbs, downloads) and records them in the install manifest used by uninstall (also a SignPath "announce system changes" condition, needed if signing is applied for again); answer-file silent mode (INT-06). (requires: AL3) **G0 amendment (2026-12-05):** before any download the wizard shows, for each tier-0 model, the hardware check, size, measured speed, quality, licence and origin, so the user decides (D-04); it adapts the optional parts to the machine; one package per architecture (D-14).
- [ ] AL6 · Phase 37 acceptance — view component tests in both adapters for all views; embedded runtime with a fake provider completes headless ventilation and analysis on `sirh` S with cost reports; wizard idempotency (re-run changes nothing) and answer-file run in CI; language switch covers UI, prompts and instructions (`specs/app-runtime.md` acceptance). (requires: AL2, AL4, AL5) **G0 amendment (2026-12-05):** the fake provider can start from the POC-4 stub.
- [ ] AL7 · POC clean-up 5/6 — POC-2 MCP SDK and POC-4 embedded-runtime spikes (the second runs the first's server): move the stub endpoint (`stub_llm.py`), the scripted checks that still matter and the fake provider to `tests/support/`; check that the AF7 contract suite and the AG7 scripted runtime cover what `drive_v1.py`, `drive_v2.py` and `runtime-configs/` checked; delete `spikes/mcp-sdk-v2/` and `spikes/embedded-runtime/`; point the POC-2 and POC-4 report links at the tag `g0-spikes`. (requires: AL6)

---

## Phase 38 — Windows integration, enterprise, packages and 2.0 docs (spec phase 6, part 2)

*(Spec: `specs/integration-deployment.md`, `specs/safety-policy.md` (enterprise policy, egress). Package format per G0. Windows builds ship unsigned; code signing is in the backlog.)*

- [ ] AM1 · Windows right-click option A: HKCU verbs for folders and folder background, submenu "Telcontar" with the four actions (Q-18), `tct install explorer` / `uninstall explorer`.
- [ ] AM2 · Enterprise policy (DEP-04): machine policy file and `HKLM\Software\Policies\telcontar` keys, precedence machine > user > base, locked values shown as locked in the app and refused in CLI/MCP.
- [ ] AM3 · Unsigned Windows packages in the existing release workflow: a per-user MSI (no admin) built with WiX around the PyInstaller bundle, and the zip kept beside it; no MSIX before signing, because an unsigned MSIX with executables needs admin rights; check the WiX version's licence terms (Open Source Maintenance Fee) before adopting it; keep the bundle small (one copy of the Python archive for the two executables, no 1.x dependencies) and record the MSI size; `.sha256` and build provenance attestation for every artifact; installation page and release notes explain the SmartScreen warning and how to verify a download; winget manifest if winget accepts the unsigned package (check first); MCPB extension for Claude Desktop with `binary` server type (DEP-01, ADR-20, Q-17). **G0 amendment (2026-12-05):** WiX 7.0.1 pinned, with the `wix7` EULA accepted in the workflow (D-09; the project is personal and open source); MSI and zip for **x64 and ARM64** (D-14): a Windows ARM64 build on the `windows-11-arm` runner, a `relate-db` wheel built from the pinned sdist in the release workflow (about 6 min, SHA-256 pinned) because PyPI has none for `win_arm64`, package tests on both architectures; the package carries the `fts` extension and OpenSSL DLLs only where the LadybugDB fallback ships (not on ARM64); the build collects `pydantic_ai` and `fastmcp`; the zip stays beside the MSI and the 1625 refusal is documented (D-10); leave the windowed executable and the web UI files out of the MCPB if its size matters; the installation page covers the Claude Desktop extension steps, the SmartScreen warning and Defender's first-run scan; skills ship as files installed by `tct install` or the wizard.
- [ ] AM4 · Supply chain: CycloneDX SBOM attached to releases, `pip-audit` in CI with an exceptions file, provenance attestations kept for every artifact (DEP-01). (requires: AM3) **G0 amendment (2026-12-05):** the SBOM covers both Windows architectures and both graph engines (`relate-db` built from the pinned sdist, LadybugDB where shipped).
- [ ] AM5 · Validation dossier (DEP-06): extend `docs/developer/security-model.md` to the 2.x trust boundaries, flows, data processed and threat model; mark closed/changed 1.x findings per that page's rules.
- [ ] AM6 · Documentation for 2.0: rewrite README, getting started, user guide (journeys, runtimes, approval and policy, local inference), MCP tools reference for the 2.x catalogue, profile schema reference v2; move 1.x-only pages out of the nav (they live on `maint/1.x`); `mkdocs build --strict` green.
- [ ] AM7 · Complete uninstall (also a SignPath Foundation condition for end-user software; see the "Uninstall and system changes" section of `specs/integration-deployment.md`): `tct uninstall --all` stops the daemon and removes everything telcontar installed outside the user's documents — runtime MCP entries and skills (from the install manifest), Explorer verbs, scheduled tasks, the keyring entry, and, after confirmation (default: keep), the local data dir (indexes, caches, downloaded models) and user config; it never touches documents, `.tct/` folders or the trash, and prints how to remove a base's `.tct/` by hand; an installer's uninstall, when the package format has one, runs or documents the same cleanup so no residue stays in user config files (runtime configs, HKCU verbs); a Windows "Apps" entry exists for every installer format; user docs get an "Uninstall" section. (requires: AM1, AM3) **G0 amendment (2026-12-05):** uninstall stops the daemon and removes the `/tmp` fallback socket directory; the settings screen and user docs require "Remove integrations" before the package is removed.
- [ ] AM8 · Phase 38 acceptance — release dry run on a `v2.0.0rc1`-style tag in a fork or with publishing disabled (wheel, sdist, Windows package, SBOM, attestations); enterprise-policy lock tests; `tct install explorer` round trip; `tct install` of every runtime + explorer then `tct uninstall --all` leaves config files byte-identical and no telcontar entry in HKCU or the user data dir (when removal is confirmed); final test-suite pruning review (no redundant unit tests, journey scenarios cover the six journeys, coverage gates held); gate G5 checklist completed in the gate block. (requires: AM1, AM2, AM4, AM5, AM6, AM7) **G0 amendment (2026-12-05):** the dry run builds and tests the Windows x64 and ARM64 packages (D-14); the MSI is built with WiX 7.0.1.
- [ ] AM10 · POC clean-up 6/6 — last spikes and scaffolding: delete `spikes/windows-packaging/`, `spikes/g0-kit/`, the rest of `spikes/graph-engine/`, `spikes/README.md` and the empty `spikes/` folder; delete `poc-windows-packaging.yml`, `poc-g0-dryrun.yml`, `poc-win-arm64.yml`; drop `/spikes` from the sdist exclude in `pyproject.toml` and from the wheel check in `ci.yml`; every POC report keeps its figures and now cites the tag `g0-spikes` for code; `mkdocs build --strict` green; then ask the maintainer whether to delete the merged `feat/relate-win-arm64` and `feat/msi-wix7` branches. (requires: AM3, AM8)
- [ ] AM9 · ◆ Gate G5 — release 2.0.0: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G5 — release 2.0.0
>
> - On a clean Windows 11 VM (x64, and ARM64 if you have one: Windows Sandbox on your ARM64 laptop counts): install the unsigned MSI without admin (a SmartScreen warning is expected); right-click submenu works; `tct setup` completes and lists every system change before making it; Claude Code and one other runtime see the server; an enterprise policy file locks approval mode and egress; uninstall (package uninstall and `tct uninstall --all`) leaves no telcontar entry in runtime configs, HKCU or the user data dir, and leaves the documents and `.tct/` untouched.
> - Read the 2.0 docs end to end.
> - If satisfied: `/release` as `2.0.0`.
>
> **Outcome:** *(pending)*

---

## After 2.0 — backlog (not scheduled)

*(From the specification's sections 6.7, 11, annex C and the register. Move an item into a numbered phase to schedule it.)*

- Code signing of Windows builds through SignPath Foundation, and the MSIX package with it. The application was refused on 2026-11-29: the project is not yet adopted widely enough. Apply again when adoption has grown; the steps are in the SignPath setup checklist of `specs/integration-deployment.md` (ADR-20, Q-17).
- Review of the SDK v2 workarounds (error codes, subscriptions, approval path, startup) at each SDK release; keep the list current (D-02).
- Retry `pydantic-ai-skills` if the package is patched and starts on Windows (D-05).
- Windows ARM64: LadybugDB has no extensions for `win_arm64` (upstream issue LadybugDB#560); revisit LadybugDB there when they appear (D-14).
- Local inference tier 1 (small local LLM for extraction and graph population via llama.cpp / Ollama / LM Studio) — scope cut from 2.0, see ADR-14.
- Semantic search (vector index in the graph engine or sqlite-vec), Q-20.
- Full dialogue in the app through the embedded runtime (app option C), Q-15.
- Continuous feeding: watched drop box with automatic ventilation and a digest of proposals (MEC-17).
- Scheduled health check; handover file; expected-documents completeness check; final-archiving preparation; save points (metadata snapshots before/after each structuring operation).
- Nested bases composing search, graph and dashboards (MEC-20).
- Merging a bundle into a consolidated document (Q-11).
- Windows 11 modern context menu (IExplorerCommand + package identity), MSI per machine if not done.
- Export of metadata into documents (Office custom properties / XMP `tct:` prefix, SharePoint columns) as an approved plan operation.
- Docling for complex PDFs, tables and OCR.
- Remote sources through their MCP servers (MediaWiki, EDMS), read-only first — annex C, ADR-19.
- Jev (TypeSafe) as an optional classifier stage if a server-side endpoint is ever accepted (Q-05, Q-13).
