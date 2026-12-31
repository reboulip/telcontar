# Architecture decisions (2.x)

This page records why telcontar 2.x is built the way it is. For how it works today, read
[Architecture](architecture.md) and the specs.

**How to read a record.** An ADR gives the context, the decision, the options set aside and the
consequences, as they were on the day of the decision. The dated outcomes that follow say what
changed since. When they differ, the latest one counts.

| Status | Meaning |
|---|---|
| **Accepted** | decided by the product owner |
| **Conditional** | accepted, subject to a proof or a pending check |
| **Amended** | changed after the first decision |

An outcome of Phase 0 marked "provisional" was confirmed or changed at gate G0, below. The numbers
`Q-nn` are those of the register (section 12) of the
[French specification](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q). All 32 questions were
decided on 2026-11-28.

---

## Gate G0 decisions (2026-12-05)

The maintainer answered the G0 acceptance book between 2026-12-02 and 2026-12-05, and **validated the
gate on 2026-12-05 (D-13: go)**. The ADRs below carry the details.

| Book | Subject | Decision |
|---|---|---|
| D-01 | Graph engine | **Relate 1.5.0 by default, LadybugDB 0.23.0 as fallback**, both behind the graph access layer with one contract test suite; SQLite tables as last resort. Both are measured again before AI1 pins them. |
| D-02 | MCP SDK v2 | Accept the workarounds; keep them as a backlog to review at each SDK release. |
| D-03 | Approval without a form | Approval outside the model, in `tct` or the local app. The model-visible `confirm_token` never applies a plan. |
| D-04 | Tier 0 | Optional extra; entities and PII local; classification and prequalification through the runtime. The wizard shows hardware check, size, speed, quality, licence and origin so the user decides. |
| D-05 | Embedded agent | Pydantic AI core, without `pydantic-ai-skills`; revisit if that package is patched and starts on Windows. |
| D-06 | Views | Vite and Preact, with a decision token of the view's own. |
| D-07 | Daemon channel | Accept the GitHub proof; a client machine at G2. |
| D-08 | Daemon survival on Windows | WMI launch, with resume at next start as fallback; prove it on a managed PC (moved from Phase 31 to Gate G2; the launch is built in Phase 31). |
| D-09 | MSI tool | WiX 7.0.1, `wix7` EULA accepted in the workflow (personal, open-source project). |
| D-10 | MSI refused by policy | MSI, with the zip as fallback and the 1625 refusal documented. |
| D-11 | ADR-24 to ADR-30 | Confirmed. ADR-28 clarified: without local inference, the client runtime does the analysis; with no client, the embedded runtime does. |
| D-12 | Items to amend | Applied to the roadmap and specs, with the four points below. |
| D-13 | Gate G0 verdict | Validated (go), 2026-12-05. |
| D-14 | Windows ARM64 | 2.0 ships natively on ARM64 as well as x64, one package per architecture. |
| Point 1 | Model API | Chat Completions (default) and Responses, selectable per provider. |
| Point 2 | Model key | One keyring entry per provider, own to 2.x; the 1.x entry is read once to migrate and never modified. |
| Point 3 | Tier-0 classification | Opt-in, never the default; Phase 33 checks measured floors instead of 5 docs/s. |
| Point 4 | Unattended approval | Decided by the user in Phase 35: an unattended run may apply a plan when every operation conforms to a policy the user approved; deviations and below-threshold cases wait for a person ([ADR-39](#adr-39-unattended-runs-may-apply-a-plan-that-conforms-to-the-approved-policy)). |
| Point 5 | Browser links of the views | Decided by the user in Phase 35 (2026-12-12): keep as is. The links of the policy, taxonomy and review pages can act as the user, like the plan link. Accepted risk, stated in the [security model](../security-model.md), section 8. |

**Windows ARM64 (D-14).** The release workflow builds the `relate-db` wheel. `ci-windows.yml` runs the
suites on `windows-latest` and `windows-11-arm`. `[tool.uv] required-environments` (Windows ARM64, Python
below 3.15) makes `uv.lock` hold an `onnxruntime` with a `win_arm64` wheel (1.32).

**Findings of the checks:**

- Claude Desktop declares MCP Apps but no elicitation. Claude Code declares elicitation but no MCP Apps.
- An x64 `uv` creates an x64 Python on Windows ARM64, and the emulation makes classification 6 times
  slower ([report](poc/local-inference.md)).
- Windows Defender scans an unsigned executable on its first run.

---

## Structural decisions

### ADR-01 — One core, three facades (ARCH-01)

**Status:** Accepted.
**Context.** In 1.x the business orchestration lives in `host/agent.py` (2,564 lines): pre-pass,
cost gate, analyzer, digest, ORGANIZE loop, `ask_user`, plan-completion guard. A third-party
runtime that connects to the MCP server sees 45 tools and none of these guarantees.
**Decision.** A single Python library (`telcontar.core`) holds all logic. The MCP server, the
`tct` CLI and the local web app are facades with no business logic.
**Consequences.** Every guarantee (read-once, plan approval, never delete, egress policy) is
enforced in the core and therefore holds for every client. Facades are thin and are tested
through contract tests, not by re-testing logic.

### ADR-02 — MCP revision 2026-07-28 via the Python SDK v2 (ARCH-02, ARCH-04, ARCH-06)

**Status:** Accepted (SDK capabilities verified in Phase 0, POC-2).
**Context.** 1.x uses SDK 1.28, older than the stateless 2026-07-28 revision. That revision
deprecates sampling, roots and logging, and has no protocol session.
**Decision.** The server uses the official SDK v2 (`MCPServer`). Every piece of conversational
state (plan, job, discovery session) is an explicit identifier passed back by the model. No
sampling, roots or protocol logging; the server logs locally.
**Consequences.** Server-side state lives in the knowledge base, never in a connection. The SDK
v2 also serves older clients. Because 1.x pins `mcp<2`, the 1.x code is removed when the SDK is
bumped (ADR-21).

**Phase 31 outcome (2026-12-06):** the SDK is pinned `mcp>=2.3,<2.4` and the 1.x code is removed
(ADR-21). The read surface (AF4) follows the POC-2 workarounds: the 2026-07-28 `subscriptions/listen`
is served by the SDK, and the 2025-11-25 `resources/subscribe` handlers are registered through the
private `_lowlevel_server.add_request_handler` hook, which `tests/mcp` checks first on every SDK
bump. The `kb` resources are one template, `tct://kb/{view}`, because the SDK injects a `Context`
only into templates and the facade needs it for the client name and the listen bus.
Since 2026-12-27 the pin is `mcp>=2.4,<2.5`.

**Phase 0 outcome (POC-2, 2026-11-28, provisional):** go with workarounds
([report](poc/mcp-sdk-v2.md)). `mcp` 2.3.0 covers tools with output schemas, resources and
subscription, translated prompts, form elicitation and MCP Apps, for 2026-07-28 and 2025-11-25
clients, including SDK 1.28. It has no Tasks runtime and no Skills extension: telcontar keeps job
tools and file-installed skills. Approval goes through `Resolve(...)`; older clients need our own
`resources/subscribe` handler (private SDK API, covered by contract tests); errors are returned as
`CallToolResult(is_error=True)`; app-only tools are filtered in the server. The SDK is pinned to a
minor version. Importing it costs about 0.9 s, so the 1.5 s startup budget had little room: gate G2 (2026-12-08) amended it to a median under 2 s and a worst run under 3 s. The
Claude Code and opencode checks are pending.

### ADR-03 — Graceful degradation: tools and prompts are the floor (ARCH-03)

**Status:** Accepted.
**Context.** Every MCP client supports tools and prompts; support for resources, elicitation,
MCP Apps, tasks and skills varies by runtime (specification section 8).
**Decision.** Every journey completes with tools and prompts alone. Resources, elicitation, MCP
Apps, tasks and skills improve the experience when the client declares them.
**Consequences.** No logic may live only in an MCP App or only in a skill. Each primitive has a
documented fallback (see [MCP surface](specs/mcp-surface.md#fallbacks)). Plan approval was to fall
back to the host's native confirmation of `plan_apply`; gate G0 (D-03) replaced this by an approval
outside the model, in `tct` or the app.

### ADR-04 — Short technical tool catalogue; procedures in skills (ARCH-07)

**Status:** Accepted.
**Decision.** About 25 atomic, technical tools replace the 45 mixed tools of 1.x. Reading goes
through resources; procedures (the journeys) go through skills and prompts shipped with the
server. Deterministic skill scripts call the CLI (`tct stats --json`, `tct sample`) instead of
duplicating code.
**Consequences.** `propose_*` (10 tools) collapse into one typed `plan_add_ops`. Business macros
(`write_summary`, `build_graph`, `find_duplicates`) become skills over atomic tools. Undo stays a
user-only action (CLI, app), never an agent tool.

### ADR-05 — Who reasons: the client runtime, plus local inference; no key on the server (Q-05)

**Status:** Accepted.
**Context.** Sampling is deprecated, so the server cannot borrow the client's model. Options were
runtime only, server only (1.x style endpoint), or mixed.
**Decision.** An LLM is always reached through a **client runtime**, and the key always stays on
the client side. Two paths: (1) an existing runtime (Claude Code, opencode, Vibe…) which manages
its own model access; (2) without one, telcontar's **embedded runtime** (Pydantic AI, ADR-15),
which keeps its key in the OS keyring. The MCP server itself holds no model key. Low-cost bulk
work (pre-qualification, classification, entities) goes to **local inference** (ADR-14). A
server-side endpoint, jev included, is set aside for now.
**Consequences.** Outside an existing runtime (CLI, right-click, app, scheduled tasks) the
embedded runtime reaches the LLM. Interactive and deep analysis run in the runtime, in batches
and jobs so they do not saturate its context. Jev (TypeSafe) is parked (Q-13 moot).

**Gate G4 outcome (2026-12-18):** the embedded runtime's providers are **OpenAI-compatible endpoints
only** (Chat Completions by default, the Responses API per provider, Azure OpenAI with
`api_version`); the other providers Pydantic AI supports natively are not offered. Its scope is
widened, see ADR-15. Implemented in Phase 37 (AL3a, `telcontar/agent/`): the key stays in the OS
keyring, the provider commands are user-only and a `base_url` is https or http to this machine.

### ADR-06 — A local daemon owns the knowledge bases (Q-06, ARCH-05)

**Status:** Accepted.
**Context.** The graph engine (like SQLite in write mode) accepts one writer per base, and several
clients may want the same base at once (a runtime, the app, the right-click, a scheduled task).
**Decision.** An on-demand local daemon (`tct daemon`). The first client starts it; it owns the
bases and stops after inactivity. `tct mcp` (stdio), the CLI and the app connect to it through a
local named channel (named pipe on Windows, Unix socket elsewhere). A permanent Windows service
is rejected (admin rights, heavier cyber review).
**Consequences.** One writer, durable jobs that survive the client, file watching and the
embedded runtime in one place. Cost: a process lifecycle to handle (start, idle stop, upgrade,
crash). See [Daemon & CLI](specs/daemon-cli.md).

**Gate G2 outcome (2026-12-08):** on Windows ARM64 (laptop) and x86 (managed work PC) the detached
launch works (3.3 s and 9.7 s to answer; the daemon runs in a job object and stops cleanly), and
`tests/daemon/test_windows.py` with `tests/mcp/test_phase32_acceptance.py` pass (11 tests) on both.
Not verified on any real Windows host: the refusal of another OS user at the named pipe (needs a
second account; the managed PC does not allow one), covered by `ci-windows.yml` only.

**Phase 0 outcome (POC-6, 2026-11-29, provisional):** go with workarounds
([report](poc/daemon-ipc.md)). The on-demand daemon works on Linux and Windows: one daemon under
concurrent starts, one SQLite writer for two CLIs and an MCP relay, idle stop, crash recovery.
Open failure: on Windows the MCP SDK's job object kills a daemon started by `tct mcp` when the host
exits. Phase 31 must either start the daemon outside the job (a WMI launch survived in CI; not
tested with endpoint protection or the unsigned packaged build) or accept resume-on-next-start. The
cross-user pipe check is pending.

**Phase 31 outcome (AF1, 2026-12-06):** the daemon is built (`telcontar/daemon/`). The socket lives
under the data folder (`<home>/daemon/daemon.sock`, with a `/tmp/telcontar-<uid>/` fallback over
100 bytes), never under `$XDG_RUNTIME_DIR`. On Windows the launch order is: plain detached when not
in a Job Object, break away, then WMI, then inside the job (the jobs then resume at the next start).
The WMI path is ported from the POC-6 spike but is not run in the Linux container; the managed-PC
proof moves to Gate G2 (D-08; `tests/daemon/test_windows.py` runs on `ci-windows.yml`). A stale
socket is replaced by binding beside it and renaming over it, because telcontar calls no deletion
API (MEC-18). A cross-user check exists on both platforms (`SO_PEERCRED`, and the process-token
check on the pipe); the manual check on Windows stays at Gate G2. File watching uses `watchfiles`,
not `watchdog` (user decision, 2026-12-06: a `win_arm64` wheel in the lock, and no noise from read
events); the daemon runs one watcher per open base and scans a changed base on its own unless the
base's `kb.toml` sets `auto_scan = false` (see [Daemon & CLI](specs/daemon-cli.md#file-watching-mec-17)).

### ADR-07 — Text files in `.tct/` are the source of truth (Q-03)

**Status:** Accepted.
**Context.** Options were SQLite with text exports, text files with derived indexes, or the graph
engine alone.
**Decision.** Records, knowledge units, taxonomies and the journal are **text files in `.tct/`**
(JSONL and YAML). Locally, **SQLite** holds operational state and the full-text index (FTS5);
**the graph engine** (LadybugDB, ADR-09) holds the graph and vectors. Both are rebuildable from
`.tct/`.
**Consequences.** The engines stay replaceable; a colleague who opens the directory rebuilds
indexes without paying for analysis again. The core must write text records atomically and keep
them sync-friendly (see [Repository](specs/repository.md)).

### ADR-08 — Hybrid state location; portable mode (Q-04)

**Status:** Accepted.
**Decision.** Shareable, expensive results travel with the directory in `.tct/` (text). Open
databases (state.db, graph, caches) stay in a per-user local folder. A `portable` setting in
`kb.toml` puts local state in `.tct/local/` (excluded from sharing) for non-synced locations (local
disk, USB key); it is refused on OneDrive, SharePoint, Dropbox and network shares. Costly
embeddings, if ever shared, travel as closed Parquet files under `records/`, never as an open
database.
**Consequences.** No open binary database is ever exposed to sync conflicts; one writer per base
holds even when colleagues share the folder.

### ADR-09 — LadybugDB as the graph engine, as a rebuildable projection (Q-07, MEC-08)

**Status:** Amended at gate G0 (2026-12-05): **Relate is the default engine, LadybugDB the fallback**,
SQLite tables the last resort. The text below is the original decision, which was conditional on
POC-1; the outcomes after it tell how it changed.
**Context.** LadybugDB is the MIT-licensed community fork of Kuzu (embedded property graph,
Cypher, full-text and vector indexes, graph algorithms). It is young, mostly carried by one
maintainer, still 0.x (migrations by export/import), and single-writer.
**Decision.** Use it behind a core **graph access layer** that isolates the engine, with a pinned
version, as a projection rebuilt from `.tct/records/`.
**Consequences.** Replacing the engine costs one adapter, not a data migration.

**Phase 0 outcome (POC-1, 2026-11-29, provisional):** go with workarounds
([report](poc/graph-engine.md)). `ladybug` pinned to 0.23.0, its `fts` extension vendored and pinned
by SHA-256. On `sirh` M (Linux, 2 vCPU) the rebuild takes 4 s and the worst journey query p95 is
57 ms. Algorithms run in `networkx` (the native `algo` extension does not load). Only the daemon
opens the database. A read-only database is not a security boundary: `graph_query` accepts
allow-listed Cypher only. On Windows the wheel loads only when `libssl-3-x64.dll` and
`libcrypto-3-x64.dll` sit beside it, so the package carries OpenSSL 3 and owns its updates.
**Plan B is now SQLite node and edge tables** (not DuckDB + DuckPGQ): faster on most queries, built
in and offline, but no Cypher. Upgrades change the pin and rebuild from `.tct/records/`.

**Follow-up (2026-12-03, proposed):** Relate 1.5.0 (Neo4j Labs, Apache-2.0) was measured the same
way ([report](poc/graph-engine.md#follow-up-relate-2026-12-03)). It loads without extra DLLs, has
built-in full text with accent folding, and its read-only handle and `EXPLAIN` contain
model-written Cypher; it loads as installed and frozen on the Windows runner. On `sirh` M its 3-hop
neighbourhood p95 is 346 ms on the Linux host (criterion 300 ms) and 231 ms on the Windows runner;
it holds the whole graph in memory (1.2 GB for L); it is three weeks old. Proposed: Relate replaces
SQLite as plan B, because it keeps the Cypher contract; SQLite tables stay the last resort. Both
engines are checked again before AI1 pins one.

**Follow-up (2026-12-05, Windows ARM64):** LadybugDB publishes no extension for `win_arm64`, so
it has no full-text search there. Relate has no `win_arm64` wheel on PyPI; its sdist builds in CI
and passes natively ([report](poc/graph-engine.md#windows-arm64-2026-12-05)). An x64 build runs on
ARM64 through Windows emulation. Whether 2.0 ships a native ARM64 build is decision D-14 of the G0
book; a native build with LadybugDB is not possible today.

**G0 outcome (2026-12-05):** decided D-01. **Relate 1.5.0 is the default engine and LadybugDB 0.23.0
the fallback**, both behind the graph access layer with one contract test suite, because Relate
needs no DLL, folds accents, contains model-written Cypher and runs natively on Windows ARM64, where
LadybugDB has no full text. On the maintainer's ARM64 laptop, `sirh` M gives a 3-hop p95 of 160 ms
(criterion 300 ms) and a rebuild of 6 to 10 s. Windows Sandbox confirms both frozen checks. Native ARM64 (D-14)
needs a `relate-db` wheel built by us from the pinned sdist. The graph stays a projection
rebuilt from `.tct/records/`, so swapping engines costs an adapter. AI1 pins both and measures
both again on Windows before it does.

**Update (2026-12-27):** Relate 1.7.0 and LadybugDB 0.24.1 are pinned.

### ADR-10 — Trash and quarantine are distinct (Q-10, MEC-18)

**Status:** Accepted. [ADR-47](#adr-47-the-app-may-empty-old-trash) amends it: the app may purge old batches.
**Decision.** The **trash** is `.tct/bin/`: an approved plan moves discarded files there (each batch
keeps original paths for exact restore). Only **purge**, a user-only and journaled action, deletes.
**Quarantine** becomes a marker on a document record (to re-analyse, or awaiting a human decision,
with a reason); the file does not move. "Never delete" stays absolute for the agent.
**Why `.tct/bin/`.** One hidden folder at the root, already excluded from scans and indexes, that
travels with the directory (a colleague can restore). `.bin/` is generic and may already exist;
`.tct-bin/` adds a second root folder for no gain (on one volume, trashing is a rename either way).

### ADR-11 — Approval by policy (MEC-21, Q-14)

**Status:** Accepted.
**Decision.** The user approves **principles**, not each operation: target structure (taxonomy),
decision criteria (trash, quarantine, archive), naming convention, confidence thresholds. Plans
that conform to the approved, versioned policy run without line-by-line review; deviations, cases
below threshold and a control sample surface for review. Everything stays journaled and undoable.
Ventilation may run unattended inside an approved policy.
**Consequences.** `APPROVAL_MODE` remains and is enforced by the server; `destructive_only` finally
matches its documentation (read-only and non-destructive ops run freely).

### ADR-12 — Domain profiles in Markdown with YAML front matter (MEC-22, Q-32, Q-23)

**Status:** Accepted.
**Decision.** A profile is a Markdown file: a schema-validated YAML header (types, roles, fields,
naming, KU types, capitalisation criteria, expected documents, taxonomy templates) plus free-text
rules that guide the model. A generic profile is the default; the three 1.x profiles are kept and
converted; each base may override its profile; the app edits profiles.

### ADR-13 — Graph-first dialogue; semantic search after 2.0 (Q-20)

**Status:** Accepted.
**Decision.** Dialogue resolves a request to graph nodes (concepts and aliases, actors,
organisations, events, categories) and navigates relations down to knowledge units, fragments and
documents. Full-text search (SQLite FTS5) only finds entry points and fills gaps; full text is
read last. Semantic search is an option after 2.0.

### ADR-14 — Local inference as an optional extra (`telcontar[local]`) (Q-31)

**Status:** Accepted (model choices validated in Phase 0, POC-3).
**Decision.** Tier 0 (CPU, no LLM: GLiNER2-family entity/PII extraction, zero-shot classifiers,
multilingual embeddings and a reranker, run by ONNX Runtime, about 1 GB) is optional but
recommended. Tier 1 (a small local LLM via llama.cpp, Ollama or LM Studio, for extraction and graph
population) is optional; the roadmap schedules it after 2.0 (scope cut accepted on 2026-11-28 —
the 2.0 critical path does not need it). Without local inference, the fallback is LLM analysis through the runtime (costlier,
lighter in dependencies). Routing is a **global, permanent per-task-type setting** (local vs
runtime), never decided document by document. Weights are downloaded by `tct models pull` after a
hardware check, with verified hashes and an optional internal mirror; licence and origin are shown,
with a non-Chinese alternative at each tier.

**Phase 0 outcome (POC-3, 2026-11-29, provisional):** go with workarounds
([report](poc/local-inference.md)). Tier 0 stays optional and is not preselected. Models: GLiNER2.5
multi (entities, PII) and GLiNER2.5 multi-Decide (classification), quantised ONNX, both Apache-2.0
and non-Chinese. Default routing: `entities` and `pii` local as a background job when the extra is
installed; `prequalify` and `classify` runtime; `pair_presort` lexical (MinHash) with no model. No
reranker in 2.0. No model reaches 5 documents/s on 2 vCPU. All quality figures are synthetic
(ADR-22). Keeping entities and PII local despite the speed failure needs confirmation at gate G0.

**G0 outcome (2026-12-05):** confirmed (D-04). Tier 0 is optional; entities and PII run local as a
background job. Classification is opt-in and never the default, and Phase 33 checks measured floors
(entities and PII at least 0.2 docs/s on 2 vCPU) instead of 5 docs/s. The wizard shows hardware
check, size, speed, quality, licence and origin before any download. The maintainer's Snapdragon X
laptop measures 0.54 docs/s (entities) natively and a sixth of the classification speed under x64
emulation, so native ARM64 builds matter.

### ADR-15 — Local web app plus a minimal embedded runtime (Q-15, Q-16)

**Status:** Accepted; the embedded runtime's scope beyond the 2.0 minimum was to be decided after
first user feedback, and Gate G4 widened it (see its outcome below).
**Decision.** App form B: a light local web app served by the daemon, opened in the browser or a
pywebview window. Its views are also the MCP Apps (one code base). The embedded runtime is built
on **Pydantic AI** (fast-agent watched as an alternative); its 2.0 scope is bulk analysis,
ventilation, right-click and scheduled tasks. Full dialogue in the app is decided after 2.0
feedback. The view toolchain may use a JavaScript build chain (Node a priori); the exact stack is
chosen by Phase 0 POC-5.
**Rejected.** Embedding opencode, Goose or Hermes (heavy binaries, moving APIs, code agents with a
shell to restrain); writing our own agent loop (the 1.x maintenance trap); keeping NiceGUI
(nothing reusable as MCP Apps).

**Amendment (2026-12-25):** pywebview is not used: its .NET loader has no ARM64 build (clr_loader 0.3.1).
On Windows, `tct app` opens one Microsoft Edge window in app mode (`--app`) and the next launch reuses it;
elsewhere, or without Edge, it opens the browser. Code: `telcontar.web.window`.

**Phase 0 outcome (POC-4, 2026-11-29, provisional):** go with workarounds
([report](poc/embedded-runtime.md)). `pydantic-ai-slim[openai,mcp]` 2.77.0 installs with `mcp` 2.3.0
and covers tools, prompts, resources, subscription, form elicitation, streaming and deferred
skills, at about 46 MB added to a minimal core. telcontar ports the `reasoning_effort` retry as a
wrapper model. Skills use the core deferred capability, not `pydantic-ai-skills` (its defaults can
run scripts and read files). The runtime always registers an elicitation handler, is built from an
explicit capability list with a test on the exact tool set, and receives its key and endpoint from
telcontar. A real provider and the Windows keyring are pending. fast-agent was not evaluated.

**Phase 0 outcome (POC-5, 2026-11-29, provisional):** go with workarounds
([report](poc/view-toolchain.md)). Views are built with Vite and Preact into one self-contained
HTML page each. Sources in `views/`; built pages committed under `telcontar/web/views/` and
rebuilt and compared in CI, so Node is needed only to change or test them. The reference MCP Apps
host does not declare MCP Apps in its client capabilities, so app-only tools cannot be protected by
that declaration alone. A real MCP Apps client is pending.

**G0 outcome (2026-12-05):** decisions D-05 and D-06 and four points. Pydantic AI stays, without
`pydantic-ai-skills` (it does not start on Windows; revisit if patched). A real endpoint ran the
skill, streaming and approval, and the Windows keyring check passed. Claude Desktop renders the
view and records a decision, declares MCP Apps and declares no elicitation, so the view carries a
decision token of its own. The runtime speaks Chat Completions by default and the Responses API
where the provider selects it. It keeps one keyring entry per provider, own to 2.x; the 1.x entry
(service `telcontar`, key `llm_api_key`) is read once to migrate and never modified.

**Gate G4 outcome (2026-12-18):** the 2.0 scope of the embedded runtime is widened, by user
decision: every journey of the specs (discovery, dialogue, taxonomy, ventilation, bundles,
capitalisation, health check) runs in it, and it takes in the backlog item "full dialogue in the app
(app option C, Q-15)", so the dialogue is no longer left to feedback after 2.0. Its providers are
OpenAI-compatible endpoints only (ADR-05). Built in three steps: AL3a (the core, Phase 37), AL3b
(headless jobs) and AL3c (the dialogue). AL3a is in `telcontar/agent/`: `pydantic-ai-slim[mcp]`
pinned to 2.82.0 (not the `[openai]` extra, which pulls `tiktoken`, with no win_arm64 wheel), a
contract test on each bump, and the exact tool set tested. Details:
[App & runtime](specs/app-runtime.md#embedded-runtime-adr-05-adr-15).

**Phase 37 outcome, AL3b (2026-12-19):** the headless runs serve a worklist with **one agent run per
document**, not one per batch: a run per batch resent every document read so far with each
request, so the cost grew with the square of the batch, while one run per document keeps each
request to one document's text and the cost linear in the corpus. The code serves the batches
(`worklist.next`), the model gets the journey's skill and only that journey's tools, the user starts
the run (`runtime.serve` is user-only) after an estimate, and the run stops at twice the estimate or
at the base's cap. See [App & runtime](specs/app-runtime.md#headless-runs).

### ADR-16 — Fragments are the unit of knowledge (MEC-19, Q-30)

**Status:** Accepted.
**Decision.** The document stays the unit of identity and action (move, classify, dedupe, trash).
The fragment, cut along the format's native structure (slide, PDF page, titled Word section, Excel
sheet, e-mail in a thread), is the unit of knowledge: mentions, entities and KUs attach to it and
aggregate to the document. Poor fragments (title slide, near-empty page) merge into the next one.

### ADR-17 — Knowledge-unit typology: short common list, extensible per profile (Q-08)

**Status:** Accepted. See [Knowledge model](specs/knowledge-model.md#knowledge-units-mec-11-q-08).

### ADR-18 — Physical classification by default, virtual as an option (Q-09, MEC-14)

**Status:** Accepted.
**Decision.** Applying a taxonomy moves files by default. Virtual organisation (categories and
views without moving files) is an option, recommended where a move breaks links (SharePoint).

### ADR-19 — One user per base, locally; remote sources stay a track (Q-22)

**Status:** Accepted.
**Decision.** No shared multi-user service or SaaS in 2.x. SharePoint and OneDrive are covered by
their file sync. Remote sources without a file view (a MediaWiki, an EDMS behind its own MCP
server) are out of scope but must not be closed off: the core keeps a **source interface** (the
file system is its first implementation), identifiers that do not assume a file path, and plan
operations described independently of the file system (specification annex C).

### ADR-20 — Signing via SignPath Foundation (Q-17)

**Status:** Amended on 2026-11-29: signing is deferred to the backlog; Windows ships an
unsigned MSI.

**Amendment (2026-11-29).** SignPath Foundation refused the application for now, because the
project is not yet adopted widely enough. Windows artifacts are still produced, but unsigned,
with a `.sha256` file and a build provenance attestation. No other certificate (Certum) is
bought for now. MSIX-first no longer applies: Microsoft supports unsigned MSIX packages for
testing only, and one with executables needs admin rights
([unsigned packages](https://learn.microsoft.com/en-us/windows/msix/package/unsigned-package)).
The maintainer chose an **unsigned MSI** (per user, no admin) around the PyInstaller bundle,
with the zip kept beside it. POC-7 did not test an MSI; Phase 38 does.
Apply again when adoption has grown. The text below is the original decision.

**Decision.** Sign Windows builds through SignPath Foundation (free for OSI open source; signed
from the public repository via GitHub Actions; publisher shown as "SignPath Foundation"; admission
not guaranteed). Fallback: a Certum Open Source certificate (about €69 the first year). Azure
Artifact Signing only accepts individuals in the US and Canada, so it only applies if a legal
entity carries the project. Signing does not bypass SmartScreen reputation building or AppLocker /
WDAC rules; a stable publisher reduces the latter to one IT rule.

**Phase 0 outcome (POC-7, 2026-11-29, provisional):** Windows package format: unsigned per-user MSI
(WiX), zip kept ([report](poc/windows-packaging.md)). The MSI was not tested in Phase 28. The MCPB
`binary` server type accepts the PyInstaller build in CI; Claude Desktop is not yet checked. MSIX
waits for code signing.

**G0 outcome (2026-12-05):** unsigned per-user MSI confirmed, zip kept (D-10). The MSI installs,
updates and uninstalls on the maintainer's laptop; Claude Desktop installs the `.mcpb` (45 tools).
The tool is WiX 7.0.1 (D-09), built in CI with the `wix7` EULA accepted. A non-administrator account
on a client machine is not tested; the zip covers it. Windows ARM64 gets its own package (D-14).

---

## Repository-level decisions (2026-11-28)

### ADR-21 — Branching and code layout during the refonte

**Status:** Accepted.
**Decision.** `develop` carries 2.x. `maint/1.x` is branched from tag `v1.3.0` for security fixes
(`v1.3.x` tags). 2.x pre-releases go `develop` → `main` and are tagged there. New code lives in a
new `telcontar/` package; useful 1.x modules (guards, extraction, egress, credentials) are
**ported** into the core in Phases 29–30; `host/`, `server/`, `config/`, the NiceGUI app and the
1.x test suite were deleted in Phase 31 (2026-12-06), when the MCP SDK v2 replaced `mcp<2`
(`mcp>=2.3,<2.4`). The `telcontar` script stays as an alias of `tct` until 3.0.
**Amended 2026-12-24 (user decision):** the maintenance of 1.x ends and `maint/1.x` goes away (ROADMAP, Gate G6). The
migration of 1.x folders stays in the product.

### ADR-22 — Validation on synthetic corpora with ground truth

**Status:** Accepted.
**Decision.** All milestone checks that the specification phrases as "on real corpora" use
**generated synthetic corpora** with a ground-truth manifest (three domains, three languages, three
sizes). See [Testing & validation](specs/testing-validation.md).
**Consequences.** Reproducible, CI-runnable gates. Known weakness: synthetic text under-represents
real-world mess (scans, odd encodings, real French prose quality); model-quality claims are
therefore labelled "on synthetic corpora" until a user confirms them on real data.

### ADR-23 — English for repository files

**Status:** Accepted. Roadmap, specs and docs are written in English; requirement and question IDs
link back to the French specification.

---

## Design decisions made in the detailed specs

These fill gaps that the specification leaves open. The product owner **accepted ADR-24 to ADR-30 on
2026-11-28**. ADR-31 and ADR-32 came later, in the Phase 29 sprint, and are not covered by that
acceptance. The product owner decided ADR-33 in the Phase 30 sprint. Record any change here.

| ID | Decision | Spec | Implemented in |
|---|---|---|---|
| ADR-24 | Two identifiers: `content_id` = sha256 of the bytes (identity of analysis, as in 1.x) and `doc_id` = a ULID that follows one document's lineage across modifications and moves. Duplicates are several locations sharing one `content_id`. | [Repository](specs/repository.md#identifiers) | Phase 29 |
| ADR-25 | Record files are append-only JSONL **shards**, 256 per sharded kind, last-write-wins per id, compacted atomically; one schema version per line. See below for the shard key. | [Repository](specs/repository.md#record-files) | Phase 29 |
| ADR-26 | Local state under `platformdirs` user data dir (`%LOCALAPPDATA%\telcontar\` on Windows), one folder per base id; overridable by `TCT_HOME` for tests. | [Repository](specs/repository.md#local-state) | Phase 29 |
| ADR-27 | Daemon IPC = JSON-RPC 2.0 over a per-user named pipe / Unix socket. A `KbClient` interface has an in-process implementation (tests) and a daemon implementation (the default). See below for the measures. | [Daemon & CLI](specs/daemon-cli.md) | Phases 28, 29, 31 |
| ADR-28 | `analyze` never calls an LLM itself: it runs local-inference stages and returns a worklist of batches that the runtime (existing or embedded) reasons over and writes back with `doc_set_metadata`. | [MCP surface](specs/mcp-surface.md#analysis-contract) | Phase 33 |
| ADR-29 | Prompt and skill identifiers in English (`discover`, `taxonomy`, `ventilate`, `bundles`, `capitalise`, `ask`, `check`), since English became the default language (Q-25) after the specification listed French ids (`decouvrir`, `plan-classement`, …). Titles stay translated in EN/FR/DE. | [MCP surface](specs/mcp-surface.md#prompts) | Phase 32 |
| ADR-30 | `APPROVAL_MODE` gains a `policy` value implementing MEC-21 (conforming ops auto-approved; deviations, below-threshold cases and a control sample reviewed); `policy_propose` is an MCP tool but approving a policy is user-only. | [Safety & policy](specs/safety-policy.md#approval) | Phase 35 |
| ADR-31 | File-axis state is **derived from stored facts and never stored**; `new`, `modified` and `moved` are relative to the last completed scan. See [ADR-31](#adr-31-file-axis-state-semantics). | [Document state](specs/document-state.md#file-axis) | Phase 29 |
| ADR-32 | L1 pre-qualification writes **location deductions on the document record and embedded deductions on the content record**, one source per field per document. See [ADR-32](#adr-32-l1-pre-qualification-where-deductions-live). | [Document state](specs/document-state.md#knowledge-axis) | Phase 29 |
| ADR-33 | A stored value's `basis.profile_version` holds the **version of the field's definition** in the profile (`fields.<f>.version`), not the profile's own version. See [ADR-33](#adr-33-profile-versions-are-per-field). | [Profiles](specs/profiles.md#rules) | Phase 30 |

**ADR-25, the shard key (clarified 2026-12-05).** Ids are not hex: a ULID starts with its timestamp, and a
fragment id holds a locator. So the shard is the first two hex digits of `sha256(shard_key)`. The key is
the record id, except for a fragment, which follows its content id. Only `doc`, `content`, `fragment`
and `ku` are sharded; the other kinds are one file each.

**ADR-27, the outcomes.**

- *POC-6 (provisional):* one JSON object per line, with stdlib `asyncio` and `pywin32`. The relay adds 1.2
  to 3.1 ms p95 on CI runners, and 5.5 to 7.8 ms on a loaded 2 vCPU host (target: under 5 ms). The Unix
  socket lives under the data directory, not `$XDG_RUNTIME_DIR`.
- *Phase 31 (2026-12-06):* `DaemonClient` is the default client of the CLI. The protocol version is 1, and a
  line is at most 16 MiB. After a lost connection, a read-only method is sent once more; a write raises
  `daemon_unavailable`.

### ADR-31 — File-axis state semantics

**Status:** Decided in the Phase 29 sprint (item AD6, 2026-12-06) and implemented in
`telcontar.core.state`. It was added after ADR-24 to ADR-30 were accepted (2026-11-28); like them, a
later phase may amend it.
**Context.** The file axis (`new`, `unchanged`, `modified`, `moved`, `missing`, `ignored`, plus the
`duplicate` flag) is what `kb.scan`, `doc.list` and, later, `tct status` report. It must read the
same after `state.db` is deleted and rebuilt, and the `counts` of a scan must agree with `doc.list`.
**Decision.**

1. **Derived, never stored.** The records and `state.db` keep raw facts only: `ignored`, the
   `missing` stamp and `last_change` (kind and scan). `state` and `duplicate` are computed at every
   read. Storing a state would put history into `state.db`.
2. **Relative to the last completed scan.** `new`, `modified` and `moved` show only while
   `last_change.scan` is the latest completed scan; after the next scan the document reads
   `unchanged`. A scan is completed when its `scan` history event exists, so a failed or cancelled
   scan has none.
3. **Derivation order**, first match wins: `ignored`, `missing`, the change kind of the latest
   completed scan, `unchanged`. `duplicate` is a separate flag: true for a live document (neither
   missing nor ignored) whose content is shared by at least two live documents.
4. **Classification order**, first match wins, a claimed file or document takes no further part:
   a live document and a file at the same path (exact string, never case-folded) are `unchanged` or,
   if the content differs, `modified`; a missing document whose own path holds an unclaimed file is
   `present` (same content) or `modified`; content moves pair the unclaimed files of one content with
   the unclaimed documents of that content (live ones whose path vanished, and missing ones) in
   three passes, same file name, then same parent folder, then lexical order, with names compared by
   NFC and case folding, and each pair is `moved`; a file still unclaimed is `new`; a live document
   still unclaimed is `missing` (sticky). Documents under an ignored path get no change. A
   protected path (a folder the walk could not read, a nested base, a link, a file that could not
   be hashed) never becomes `missing` and never pairs: not seeing a file proves nothing.
5. **Counts.** The `counts` of a scan are the distribution of the derived states over all documents
   after the scan, plus the derived `duplicate` total. An unchanged rescan reports `unchanged = N`.
   The `scan` event stores the same counts.
6. **A trashed file is `missing` (amended in Phase 32, AG2).** A plan's `trash` op moves the file
   into `.tct/bin/`, so it is gone from its path and the derivation reads it `missing`. No file
   state is added. The document record carries the `trashed` marker (set by the plan, cleared by a
   restore or an undo), which tells a trashed document from one that simply vanished. The marker is
   a knowledge-axis marker, so `doc.list --state` (file-axis states) has no `trashed` filter;
   `kb.status` counts it and `tct status --state trashed` filters on it.

**Known limits, on purpose.** A swap of two names reads as `modified` twice, not as two moves. An
old document whose path now holds a different file reads as `modified`, not as a new file. A
`missing` document whose content reappears anywhere reads as `moved`. All empty files share one
content id, so they are duplicates of each other. Path equality is exact, so the NFC and NFD
spellings of one name pair as a move. A `.tctignore` change between a crash and a resume is not
re-evaluated for the stored change set. A `TctError` in the commit phase fails the job and leaves
the partial effects: those documents read `unchanged` until the next scan.
**Consequences.** Deleting `state.db` and reopening the base, or `kb.rebuild`, gives the same states
and counts, because they come from the records and the history. They also depend on the history:
without the `scan` event, every change reads `unchanged`. ADR-07's "rebuildable from `.tct/`"
covers the projection tables only. The local-only tables of `state.db` (`jobs`, `scan_work`,
`fingerprints`, `fp_untrusted`) are lost when the file is set aside; the next scan then rehashes
every file, and the states stay identical.

### ADR-32 — L1 pre-qualification: where deductions live

**Status:** Decided in the Phase 29 sprint (item AD7, 2026-12-06) and implemented in
`telcontar.core.state.prequal`. Like ADR-31, it was added after ADR-24 to ADR-30 were accepted
(2026-11-28); a later phase may amend it.
**Context.** L1 records what a file's name, folders and own metadata already tell, with no model.
A name depends on where the file is, metadata on its bytes, and ADR-24 says copies share bytes but
not names. The sweep runs at every scan, so it must write nothing when nothing changed, and it must
not make a field flip between two values from one scan to the next.
**Decision.**

1. **Placement.** Deductions from the file name (source `filename`) and from the folder names
   (source `path`) go on the **document** record: each copy keeps its own. Deductions from embedded
   metadata (source `embedded`) go on the **content** record, shared by every document with the
   same bytes (the analysis is shared, ADR-24); `content.embedded` keeps the raw dict. The fields
   are `title`, `author` and `date`, the producer is `tct-prequal@1`, and each `basis` holds the
   current content id (profile, taxonomy and prompt versions are null: profile-agnostic until
   Phase 30).
2. **One source per field per document.** `filename` and `path` weigh the same (0.4) and
   `place_field` replaces on a tie, so two sources writing one field would flip it at every scan.
   The file name wins; a folder title or date is only a fallback when the file name gives none.
3. **Dates** are ISO prefixes (`YYYY`, `YYYY-MM`, `YYYY-MM-DD`). From embedded metadata, the date is
   the date part (UTC) of `created`. A day-first date in a name (`14.03.2026`) is read only when it
   is unambiguous.
4. **Confidence**: `filename` 0.5 for a title and 0.6 for a date; `path` 0.4 and 0.5; `embedded` 0.8
   for a title, 0.7 for an author, 0.8 for a date. When two sources disagree, the source weights
   decide (`embedded` 0.8 beats `filename` 0.4).
5. **Provisional level.** A document is `L1` only when both its document stamp and its content stamp
   carry `tct-prequal@1`, else `L0`. It is computed in `doc.list` from the projection: no column and
   no migration. `PREQUAL_PRODUCER` is bumped whenever the rules change, so that every record counts
   as unstamped and is processed again.
6. **One idempotent sweep** after the commit phase, replayed after a crash. It never touches
   `last_change`, `missing` or the file state. An unchanged rescan writes no record line and opens no
   file.

**Known limits, on purpose.** When a moved document stops matching a name rule, the old deduced
value stays: no field is ever deleted. A human edit lives on the content record, so every copy
sees it, and an embedded deduction that arrives after a human value becomes a proposal. An `.eml`
has no magic number, so it is read by its extension and its headers. Month names in file names are
not read. The size guard only detects a size change between hashing and reading. A cloud-only
file whose content is still unstamped is read, and so downloaded, and nothing releases it
afterwards. Windows, OneDrive and NFC/NFD names are unverified.
**Consequences.** Measured once during the AD7 sprint, not asserted by a test: a first scan of
3,000 files took 18.6 s with the hook and 4.8 s without (about 4.6 ms per document), and an
unchanged rescan took 1.3 s. A reader of a document sees the strongest source of each field
(`merged_fields`), so an embedded title beats a file-name title.

### ADR-33 — Profile versions are per field

**Status:** Decided by the product owner in the Phase 30 sprint (item AE1, 2026-12-06) and
implemented in `telcontar.core.profiles`. A later phase may amend it.
**Context.** The profile spec said a profile change marks affected fields `stale`, but only those
whose definition changed. A single profile-level version cannot say which fields changed, and
bumping it for a harmless edit (an importance tweak) would mark every stored value stale.
**Decision.**

1. **The basis holds the field's version.** `basis.profile_version` of a stored value is the
   `version` of that field's definition (`fields.<f>.version`, an integer, default 1). A person bumps
   it by hand when the *meaning* of the field changes. Changing an importance does not mark values
   stale.
2. **`null` means the profile was not used.** A producer that did not use the profile (the L1
   pre-qualification, ADR-32) stores `null`, and such a value is never profile-stale.
3. **The profile-level `version` is informational.** Nothing compares it with a stored value.
   `Profile.field_version(name)` returns the field's version, or `None` when the profile has no such
   field (a value stored under it is then stale).
4. **Stale reasons are derived at read time, never stored:** `content`, `profile`, `taxonomy`,
   `prompt` and `profile_mismatch`.

**Consequences.** Editing a profile never rewrites stored values. The cost is manual: a meaning
change that nobody versions leaves old values looking current.

### ADR-34 — Analysis: worklist, read-once, budget and local stages

**Status:** Decided in the Phase 33 sprint (items AH3, AH4 and AH5, 2026-12-09) and implemented in
`telcontar.core.commands.analyze`, `telcontar.core.analysis`, `telcontar.core.budget` and
`telcontar.core.inference.routing`. It refines the analysis contract of ADR-28 and the local
inference of ADR-14. A later phase may amend it.
**Context.** The server holds no model key (ADR-05): the client runtime reads the text and writes the
fields. The server must still decide which documents and fragments the runtime reads, never offer
the same text again and again, stop a run that costs too much, and use the local models when they
are there. A document that was edited keeps most of its fragments, so the rule cannot hang on the
content id.
**Decision.**

1. **Read-once.** The basis of a reading is `(doc_id, depth, fragment text_hash)`, kept in the local
   table `offer`. A fragment is offered at most twice (`MAX_OFFERS` = 2). When an item is done (its
   required fields have values at the depth), its fragments are *consumed*: their count is set to
   the maximum, so they are not offered again. The key holds the text hash, not the content id, so an
   edited document is offered only the fragments that changed. The depth is in the key, so `L3`
   after `L2` reads again. An item with no fragment left is `skipped`.
2. **Depth.** `L2` reads an excerpt: the leading fragments up to 2,000 tokens, at least one. `L3`
   reads every fragment. A document is *current at a depth* when each required field of its profile
   has a value that is not stale and whose source level reaches the depth; a `human` value counts for
   both. A value below the depth also counts when its weight (MEC-05: human 1.0, fulltext 0.9,
   embedded 0.8, excerpt 0.7) is at least that of the source a reading at the depth would write
   (`excerpt` at `L2`, `fulltext` at `L3`): such a reading could not replace it, so asking for the
   field would only spend tokens. An `embedded` title is therefore not asked for at `L2` but is
   asked for at `L3`. The `level` of such a document stays `L1` after an `L2` analysis (the level is
   read from the sources), yet a second `L2` run offers nothing; `L3` raises it.
   *Amended after gate G3 (R-06): the status showed 121 of 143 analysed documents at `L1` while the
   worklist had nothing left, and the user could not tell a finished `L2` pass from a half-done one.
   One function, `knowledge.row_level`, now gives both rules: an `embedded` value counts as `L2`, so
   such a document is `L2` after an `L2` analysis.*
3. **One job, one worklist.** `kb.analyze` is a job of kind `analyze` (task-capable). One job does the
   selection, the local stages, the estimate, the cap check and the storing of the worklist. Its id
   is `wl-<job_id>`. It never calls a model. It is resumable at a document boundary: the checkpoint
   holds the selected document ids and the position, and a resumed job keeps its id. `kb.analyze`
   resumes an interrupted analyze job only when the new parameters equal the stored ones; otherwise
   that job is marked failed ("replaced by an analysis with other settings") and a new one starts. `analyze`
   (the MCP tool) without `worklist_id` starts the job; with `worklist_id` it serves the next batch
   through `worklist.next`. The batch size is the `batch_tokens` stored with the worklist, not a
   parameter of the later call. An item has the status `pending`, `offered`, `done`, `skipped` or
   `gone`; `worklist.next` checks every item against the live base before it serves it.
4. **Budget.** The cap is **per run**: `check_cap` compares the estimate of this call with
   `cap_tokens` of `kb.toml [budget]` (0 means no cap) and raises `budget_exceeded`, which fails the
   job. It never reads the ledger. The price table `PRICES` is empty on purpose: no price is bundled
   that nobody verified, so an estimate is in tokens, and `price_usd` is `None`, never 0. The `ledger`
   table records the cost of the local stages for reports only; a cap never reads it.
5. **Local stages.** `route(task, config, home)` says where a task runs, from the user's `[routing]`
   (global and permanent). A task routed `local` whose model or extra is missing falls back to the
   runtime with a warning in the job result, and the job goes on. Local stages send no text anywhere,
   so they write no `egress` row, and local-only mode does not block them. Entities (when routed
   local) write the person sidecar from the whole text; the classifier is opt-in.
6. **Egress is decided twice, logged once.** `analyze` asks `egress.decide` for each document and
   leaves out what the policy would refuse the runtime (`blocked`); it writes no `egress` row. The
   later `doc.text` call applies the policy again and logs its own rows.

**Known limits, on purpose.** `job_running` is checked only when `analyze` starts: a scan may start
during an analyze job, and `worklist.next` then re-checks the items. A `batch_tokens` passed together
with `worklist_id` is ignored. An identical re-produced value is not rewritten (it keeps its time),
so `reproduce_by` serves that item twice and then skips it. A worklist started by a local actor
without `embedded` (`tct analyze` without `--run`, actor `cli`) counts `blocked: 0` under local-only mode,
because `egress.decide` runs for the actor that starts the job (amended 2026-12-24: with `embedded`, so
with `tct analyze --run` and in the app, it runs for the embedded runtime); the MCP runtime that reads the worklist is still refused on each
`doc_text` call, so no text leaks, but the estimate and the counts are optimistic. After a real
daemon kill the ledger can hold the rows of one document twice (they are written before the
checkpoint); the counts, the items and their order are safe, because the checkpoint state is
reloaded from the store. The ledger is for reports only.
**Amendment (2026-12-24, Phase 39).** An offer now counts when the runtime reads the text, not when
the batch is served: a non-local `doc.text` on a served item adds one per (document, depth, text
hash), once per serving, and the item takes the new status `read`. A batch nobody read costs its
documents nothing. Within one worklist an item is still served at most `MAX_OFFERS` times. Items 1
and 3 above read with this change. `state.db` migration 10 removes the offers of documents that no
runtime read.

**Consequences.** A second run over an unchanged base offers nothing and reads nothing. Tests for it
are in `tests/mcp/test_phase33_acceptance.py`. The offer record is local state: after `state.db` is
set aside, the next analysis offers every fragment again.

### ADR-35 — The knowledge graph is a rebuildable projection of the records

**Status:** Decided in the Phase 34 sprint (items AI1 to AI7, 2026-12-10) and implemented in
`telcontar.core.graph`. It builds on [ADR-09](#adr-09-ladybugdb-as-the-graph-engine-as-a-rebuildable-projection-q-07-mec-08)
as amended at G0 (Relate the default engine, LadybugDB the fallback). A later phase may amend it.
**Context.** G0 proved that either engine can hold the graph, with deviations: no full-text index
inside the graph, a bulk loader that loses data silently with wrong options, and a read-only handle
that does not make model-written Cypher safe. The graph must never be the only copy of anything,
must stay readable by a model without letting the model write, and must survive an engine change.
**Decision.**

1. **Records are the truth.** The graph holds nothing the records do not hold. It is rebuilt from
   `.tct/records/` (and the ontology) by `core/graph/projection.py`. The same projection functions
   serve a write and a rebuild, so a graph kept up to date by writes equals a rebuilt one. The
   acceptance test compares both, value by value (a NULL is not an empty string, `0` is not `False`),
   on both engines, and compares the two engines with each other.
2. **Freshness by stamps.** A stamps file lists the size and mtime of every record file the graph was
   built from. A read that finds a stamp changed rebuilds. A write of nodes and relations applies in
   place. A tombstone, a merge, or a change to documents, contents or fragments rebuilds on the next
   read (`GraphStore.invalidate`). The graph folder is local state: deleting it costs a rebuild.
3. **Engine.** Relate is the default (`[graph] engine` in `config.toml`); LadybugDB is opt-in. Pins:
   `relate-db==1.5.0`, `ladybug==0.23.0`. LadybugDB loads by `UNWIND` batches, not by its bulk
   loader. The buffer pool stays 256 MiB: a 128 MiB pool changed nothing in the measured memory.
4. **No full text in the graph.** Entry points come from `state.db` (SQLite FTS5), which indexes
   content, fragments, notes, knowledge units, concepts and entities. The graph answers *how things
   relate*; the search answers *where to start*.
5. **Read-only Cypher.** `graph_query` accepts a checked subset (allow-list of clauses and
   functions, one statement, bounded). The checker, not the engine handle, is the boundary. A fuzz
   list of 59 statements (write clauses, `LOAD`, `COPY`, `CALL`, stacked statements, case and
   whitespace tricks) is refused over MCP on both engines, and the graph is unchanged afterwards.
   The skill's Cypher templates use only the subset both engines run; a test runs each on both and
   compares the rows.
6. **Budgets, measured on `sirh` M** (18 k nodes, 24 k relations; ground truth only, so not like for
   like with the POC-1 figures): rebuild 8.4 s (Relate) and 5.6 s (LadybugDB); p95 under 220 ms on
   every journey query; peak memory 360 MB (Relate) and 648 to 657 MB (LadybugDB). The budget is
   600 MB; it gates Relate. LadybugDB is over it and is reported, not gated.

**Consequences.** `tct rebuild --graph` is always safe. A model's only write path to the graph is
`graph_upsert` and `ku_upsert`, which go through the records (ADR-36). `uv run python -m
benchmarks.run graph` repeats the measures.

### ADR-36 — Who may validate, reject or merge in the graph

**Status:** Decided in the Phase 34 sprint (items AI2 to AI4, 2026-12-10), implemented in
`telcontar.core.commands.graph` and `telcontar.core.commands.ku`. A later phase may amend it.
**Context.** A model writes concepts, entities, relations and knowledge units. The graph is what
later answers rely on, so a model must not be able to give its own work the weight of a decision.
**Decision.**

1. **A model alone** may create and update nodes and relations with status `proposed`, and may merge
   two nodes when its confidence is at least 0.8 and neither node was validated by a person.
2. **A person** (the CLI user, or an MCP form the user answers) is needed for `validated`, for
   `rejected` and for source `human` on `graph_upsert`, for a merge below that confidence, and for a
   merge that touches a node a person validated. Without a person the core raises `approval_required`
   with `data.reason` `person_needed`. A node a person validated is not changed by a model.
3. **Knowledge units.** `ku_upsert` lets a model *reject* a unit it produced, with no form, because a
   rejection removes a claim; it never lets a model *validate*. A correction that replaces a decision
   is written as a `SUPERSEDES` relation with source `human`, after a form the user answers.

**Known gaps.** The two paths differ: `graph_upsert` asks a person for any rejection, `ku_upsert`
does not. The form cannot predict a merge over a node a person validated until the call is made.
Both are listed for gate G3.

### ADR-37 — The identity sheet, the README and the discovery session

**Status:** Decided in the Phase 34 sprint (items AI5 and AI6, 2026-12-10), implemented in
`telcontar.core.sheet`, `telcontar.core.identity` and `telcontar.core.discovery`. A later phase may
amend it. It refines Q-12 and Q-27. [ADR-48](#adr-48-the-identity-sheet-is-for-its-readers) amends it: the
sections, the mark of a hypothesis in the block, and how the user validates.
**Context.** The discovery of a base ends in a short description of it that a person can read and
correct. It must reach the base's `README.md` without ever taking over a file the user wrote.
**Decision.**

1. **The sheet is a record kind.** Each save writes a new version (`v<N>`) with its sections; a
   pointer record `readme` holds the rendered version. Saving the same section text again keeps the
   section's date, so no new version appears. A hypothesis is a section that renders with an
   `_(hypothesis)_` line.
2. **Markers are consent.** Telcontar writes only between `<!-- tct:begin` and `<!-- tct:end` in
   the root `README.md`. It never touches a README without markers and never recreates a deleted one.
   It creates one only when none ever existed. The result of a write is one of `created`, `updated`,
   `unchanged`, `no_markers`, `damaged`, `missing`, `unreadable`, `edited`, `busy`, `none`. The write
   is read back against the rendered version; the temporary file lives under `.tct/tmp`.
   There is no plan to approve: the markers are the approval.
3. **The README is not corpus.** A root README that carries the begin marker is excluded from the
   scan and the watcher.
4. **Sessions.** A discovery session is one record. Each round samples at most
   `min(sample_cap, ceil(sample_ratio × population))` documents (kb.toml `[discovery]`, 0.10 and 30
   by default; clamped), never a document twice, until every zone is read; it survives a restart.
   The stop decision is advice computed from the record (`stop_state`); `close` does not check it.

**Known limits.** A model with file tools can edit the README, and that edit counts as the user's
confirmation (the skill forbids it). `kb.readme` and `discovery.sample` do not check `text_withheld`.
The main-actors check of the discovery acceptance is a copy of the world model: the generator
declares the actors, it does not plant them in the documents.

---

### ADR-38 — The shape of the approval form depends on the client

**Status:** Decided at Gate G3 (2026-12-12), implemented in `telcontar.mcp.server`. It amends the
single field-less form of the Gate G2 rework (AH10).
**Context.** A form with no field is one step in Claude Code. opencode accepts such a form by itself,
without showing it, so a write was journalled as approved by a person who saw nothing.
**Decision.** The client named `claude-code` in `clientInfo` gets the field-less form. Every other
client gets one boolean field, `approve`, true by default, which forces it to show the form. The model
cannot change `clientInfo`.
**Known limits.** A client that fills the default and accepts by itself would still approve. The
opencode behaviour is read from its source and was not re-run after the change.

---

### ADR-39 — Unattended runs may apply a plan that conforms to the approved policy

**Status:** Decided by the user in Phase 35 (2026-12-12), implemented in AJ2. It settles Point 4 of
Gate G0 and refines ADR-11 and ADR-30.
**Context.** Ventilation must be able to run with nobody watching (Q-14), and until this decision
no unattended run could apply a plan.
**Decision.** In the `policy` approval mode, a plan in which every operation conforms to a policy
the user approved, and whose preview has no error, applies without further approval. One deviation
or below-threshold case makes the whole plan wait for a person. The control sample does not block:
it lists operations to check after the apply. The approval of a policy is anchored on each machine
by the digest of its rules, so a policy file edited or synced from elsewhere approves nothing. An
approval by the policy holds for one run of a plan.
**Consequences.** The history records such an approval as `policy:v<N>`, with the digest and the
sample. A placement made by a model stays below threshold until a calibration measures one.
`tct ventilate` is the unattended runner. Details and known limits:
[Safety & policy](specs/safety-policy.md#policy-mec-21) and the
[security model](../security-model.md), section 8.

---

### ADR-40 — Approval relaxations after Gate G4

**Status:** Accepted 2026-12-18 (user decision at Gate G4 and at the Phase 37 sprint planning). The
chat relay (AL10) is implemented in `telcontar.core.context` (`CallContext.person_or_chat`), and the
plan relaxations (AL8) in `telcontar.core.decided`, `telcontar.core.policy`,
`telcontar.core.approval`, `telcontar.core.calibration` and `telcontar.core.commands.placement`, and
the bundles (AL9) in `telcontar.core.bundles` and `telcontar.core.commands.bundles`. It
amends ADR-36 and ADR-37, the trust rule of [Safety & policy](specs/safety-policy.md#trust-rule),
and (AL8) ADR-11 (approval modes), ADR-30 (default policy and its anchor) and ADR-39 (calibration
floors). [ADR-46](#adr-46-a-reviewed-bundle-acts-at-once) amends it (bundles): a bundle validated in a view
moves its files at once.
**Context.** Claude Desktop shows no approval form, and a form that follows an answer the user already
gave in the chat asks the same question twice.

**Decision, part 1: the chat relay (AL10).**

1. A model may relay what the user just said in the conversation. The MCP facade does not ask a form
   for a human value any more: `placement_set` with source `human`, `graph_upsert` (`validated`,
   `rejected`, source `human`, and the merges only a person may do) and `doc_set_metadata` with a
   `human` field. The core records such a write with the producer or `status_by` `chat`, not `user`.
2. Only an `mcp:<client>` actor may do it. A person (`cli`, `app`, `in-process`) is `user`. The
   `system` and `daemon` actors are refused, and so is the headless client of the embedded runtime
   (`tct-embedded-job`): nobody watches such a run, so there is no user's word to relay. The refusal
   is `approval_required` with `data.reason` `person_needed`. The embedded dialogue
   (`tct-embedded-chat`) is not headless.
3. A form stays where a view or the CLI is the gesture, and as the fallback for a client that shows
   one. Every other write that raises trust keeps `require_user_or_form` (`doc_set_state`,
   capitalisation, knowledge units, reviews, bundles, taxonomy, policy).
4. A chat relay may change a node or relation a person validated only for an item that itself raises
   trust (or needs a person), as `discovery_save` already did since commit 23a34a2.

**Known limits.** A model can claim the user's word: a prompt injection in a document, or a model
error, records a human value as `chat`. The tool descriptions tell the model to send it only for
what the user just said, in their words. The mitigations are in the
[security model](../security-model.md), section 8.

**Decision, part 2: plans (AL8).**

1. **Decided plans.** A plan made only of operations that carry out a decision the user already took
   runs without another approval in every mode except `always`: a `trash` of a `duplicate` member
   of a bundle a person validated (`user`, `elicitation` or `view`, never `chat`), a `trash` of a
   document judged `no_value` that holds no decision in force, an `archive` to `_archive/<folder>` of
   a `superseded` member or of a `contextual` document. A document that a bundle that is not
   rejected keeps is never decided away. Each operation is checked again against the records at
   preview and at apply (a plan file says nothing of where it came from), the approval is recorded
   as `decisions` / `decided` and holds for one run, and the preview's confirm token is still
   required.
2. **Default policy on validation.** Validating a taxonomy also puts a policy in force for that
   version: the policy in force carried over to the new version, else the default one (quarantine of
   failed extractions only, no trash, placement from 0.9, a 10 % control sample). One gesture
   instead of two. A revoked policy stays revoked. The consent sentence is shown where the user
   validates (MCP form, terminal, editor).
3. **Model placements without a calibration.** The `llm` stage has a floor of 0, so a placement by a
   model at or above the policy threshold conforms; it was 1.0 before, so none ever did. The control
   sample still lists operations to check by hand.
4. **Default approval mode `policy`.** It was `always`. With no policy in force it behaves like
   `always`, so nothing changes for a user who has not validated a taxonomy.
5. **Sure and unsure placements.** In `policy` mode with a policy in force for the taxonomy version,
   `placement.plan` puts only the sure filings in the plan and returns the rest as `unsure`; the sure
   part runs at once and the user files the others in the review view.
6. **No view when nothing needs approval.** `plan_preview` returns no view and no link when approval
   is not required; the model calls `plan_apply` at once and says in one line what changed.

**Known limits (part 2).** A plan that carries out the user's own decisions now runs with no
approval and no sight of the final plan; the decisions are the user's, but a bundle validated in a
form or view still shows only what the form showed. The default policy puts sure filings in force
after one validation gesture, with a consent sentence and no second step. Model placements above
0.9 now run without a person: only the control sample, `tct undo` and the history stand between a
wrong filing and the tree. The default policy never trashes. The mitigations are in the
[security model](../security-model.md), section 8.

**Decision, part 3: bundles (AL9).**

1. **Only the contradictions that matter.** A contradiction is shown to the user only when it
   changes which document to read: it is open, no unit of it has been replaced, and it sets two
   texts against each other that a reader would both open (documents live at the last scan, outside
   an archive folder, not replaced by a `SUPERSEDES`, and not a `duplicate` or `superseded` member
   of a standing bundle). The bundle view, the `tct://bundle/{id}` resource and the health check
   (`kb.check`) show only those, the view adds a line with the number of the others (`others`), and
   `contradiction.list` and `tct contradictions` still list every one, with a `matters` flag.
2. **The surest bundles in one gesture.** The new read-only tool `bundle_review` lists the proposed
   bundles in the batch review page, the sure ones first and checked: every member but the canonical
   one is a byte copy of it, or the confidence reaches the policy's placement threshold (0.9 with
   no policy). The user validates them in one click. The answers go to `bundle.decide`, which needs
   a person (the CLI, the app, a form or the view) and is not an MCP tool. A bundle validated this
   way is the user's word (`status_by` `user`, `elicitation` or `view`, never `chat`), so it also
   counts for the decided plans of part 2.

**Known limits (part 3).** An `accept` checks only that the bundle is still `proposed`, not that its
members are those on the screen (a marked shortcut in `bundle_decide`): a model that edits a bundle
while the user reviews could change what is validated. Filtering hides a contradiction between two
texts that nobody is expected to open: a document that is later put back in use shows it again, but a
filtered one is not listed in the bundle view, only in `tct contradictions`. "Sure" for a byte copy
rests on the content id, not on a reading.

---

### ADR-41 — The machine policy: floors, pins and allowlists an administrator imposes

**Status:** Accepted 2026-12-20 (user decision at the Phase 38 sprint planning), implemented in AM2a
(`telcontar.core.machinepolicy`). It implements DEP-04. It is called the "machine policy" so it is
never confused with the approval policy of MEC-21 (`core/policy.py`, `tct policy`).
**Context.** A company must be able to impose its rules (approval, egress, sensitivity, providers,
profiles, local inference) on every user of a PC, and a user must not be able to relax them.
**Decision.**

1. **Sources.** A TOML file that mirrors the keys of `config.toml`, plus `schema = 1` and an
   `[allow]` table: `/etc/telcontar/policy.toml` (Linux), `/Library/Application
   Support/telcontar/policy.toml` (macOS), `<ProgramData>\telcontar\policy.toml` (Windows, with
   ProgramData from `SHGetFolderPathW`, never from `%ProgramData%`). On Windows also the flat values
   of `HKLM\Software\Policies\telcontar` (GPO, Intune): each value name is the dotted key; per key
   the registry beats the file. No environment variable, `TCT_HOME` or `platformdirs` path moves a
   source.
2. **One effective config.** `load_user_config` applies the policy, so every reader sees the
   effective values. Precedence: machine policy > user config > base; a base can still only tighten.
3. **Floors** (the stricter value wins, a user may be stricter): `approval.mode`, `egress.mode`,
   `sensitivity.*`. **Pins** (the machine value replaces the user's): `egress.local_runtimes`,
   `routing.<task>`, `models.mirror`. **Allowlists** (`[allow]`): `provider_hosts` (a host or
   `*.domain`), `models`, `profiles`, `local_inference` (false: every task is routed to the
   runtime, beating a routing pin, and no model is downloaded).
4. **Trust.** HKLM is trusted. A file is used only when an administrator owns it (Windows: SYSTEM
   or Administrators; POSIX: root, not writable by group or others). Another file is ignored, never
   fatal, so a user can neither impose nor break the policy. A trusted source that is unreadable,
   broken, holds an unknown key or a newer `schema` fails closed (`config_invalid`).
5. **Refusals.** A new error code, `policy_locked` (exit code 3), with `data {setting, source}`,
   is raised before any write: `settings.save` when an asked value would not become the effective
   one, a provider or model outside the allowlists (set, setup, and use), a profile outside the
   allowlist (`kb.init`, setup, `profile.save` of a local profile by its `extends`), a model
   download without local inference (`store.pull`, setup). The floors themselves surface as the
   existing `approval_required` and `egress_blocked`.
6. **Live.** The engine reloads the config when the policy file or the registry values change, so a
   running daemon follows.

**Known limits.** The file's DACL is not walked: only its owner is checked. `local_inference =
false` with a sensitivity `person` rule of `mask` or `block` blocks every `doc_text` to a non-local
runtime with `pii_unchecked` (no local entity stage writes the person spans). Details:
[Safety & policy](specs/safety-policy.md#enterprise-policy-dep-04).

---

### ADR-42 — Files are parsed in a reader process

**Status:** Accepted 2026-12-22 (user decision after the [performance review](performance-backlog.md)), implemented in
`telcontar.core.extraction.process` and `formats.py`.
**Context.** `markitdown` read Office files and PDFs with pure Python. It took two thirds of the time of the first
search for related folders (326 s of 488 s on 2,000 documents), and loading it added 137 MB to the daemon. It also
brought `pandas`, `magika` and `pillow`. The fast readers (`lxml`, PDFium) are C and C++ code that reads files nobody
checked: a crash there must not stop the daemon.
**Decision.**

1. The readers use `lxml`, `openpyxl`, `xlrd` and `pypdfium2`. `markitdown` and `pdfminer.six` are removed.
2. They run in a child process of the daemon, started at the first file that needs one and stopped after 60 s without
   work. The daemon sends the bytes over a pipe and gets text back.
3. The facades and the daemon do not change: the reader is a detail of the core library.

**Known limits.** This is a separation, not a sandbox: the reader has the rights of the user. It has no memory limit. A
text can differ from the one that markitdown gave in its layout (never in its words, on 1,330 files of the synthetic
corpora). A text already in the cache is kept, so the fragments of a known document do not change.

### ADR-43 — OneNote: read an export now, a `.one` reader only if users need it

**Status:** Accepted 2026-12-24 (study of Phase 39, issue #80). No code: way B is in the backlog of `ROADMAP.md`.
**Context.** A business user asks that telcontar organise OneNote notebooks and answer questions about them. Facts
found on 2026-12-24:

- A notebook kept on a disk is a folder. Each section is a `.one` file, which holds several pages.
- An online notebook (OneDrive, SharePoint, Teams) is **not** in the synced folder: the sync client shows an internet
  shortcut in its place ([Microsoft](https://support.microsoft.com/kb/2819334)). ADR-19 counts on file sync, so it does
  not cover these notebooks.
- telcontar keeps a `.one` file in the inventory, without its text (read in the code). It reads the `.docx`, `.pdf` and
  `.html` files that an export makes.
- OneNote for Windows exports a page, a section or a whole notebook
  ([Microsoft](https://support.microsoft.com/en-au/office/export-a-copy-of-a-page-section-or-notebook-0958461c-fc32-4659-9341-707d5a457e09)).
  On the web and on a Mac, only one page at a time.

| Way | Notebooks | Systems | Library and licence | Network, secrets | Verdict |
|---|---|---|---|---|---|
| A. The user exports sections to Word or PDF | Local and online | Export: Windows. Reading: all | None to add | None | **Now** |
| B. telcontar reads `.one` | Local, and online ones downloaded as files | All | See below | None | **If needed**, after a proof of concept |
| C. telcontar drives the OneNote app (COM) | Those the app has open | Windows, with the app | None | None | No: one system, and a second program to depend on |
| D. Microsoft Graph | Online | All | An HTTP client | An app registration, a sign-in by the user ([no app-only access since 2025-03-31](https://learn.microsoft.com/en-us/graph/integrate-with-onenote)), network | No: against ADR-19 and local execution |

Readers for way B:

- [`aspose-note-foss`](https://pypi.org/project/aspose-note-foss/) 26.9.0: Python only, 55 KB, no dependency for reading,
  so nothing to build for Windows ARM64. It gives pages, text, tables and attachments. Its licence file is MIT, but its
  package metadata says `LicenseRef-Aspose-Split`: ask the publisher before using it. The project is one year old and
  little used. It does not open encrypted sections.
- [`onenote_parser`](https://github.com/msiemens/onenote.rs) 2.1 (Rust, MPL-2.0): reads the desktop format and the one
  that OneDrive gives. Joplin's import is based on it. It has no Python package: telcontar would build and ship one for
  each system.
- [`pyOneNote`](https://pypi.org/project/pyOneNote/) and
  [`one-extract`](https://github.com/volexity/one-extract) take out embedded files for security analysts, not the text.

**Decision.**

1. **Now: way A, with no code.** Export the sections to Word or PDF into the base.
2. **Way B only if the answers on issue #80 ask for it** (many notebooks, or notes that change each week, so that an
   export by hand does not hold). A proof of concept comes first. It passes when the licence is clear, when the reader
   gives the text of both storage formats on real files, and when it runs in the reader process (ADR-42) on Windows x64
   and ARM64.
3. In way B a section is **one document** and its pages are **fragments**. telcontar can then file and search sections.
   It does not move pages between sections, and it never writes a `.one` file.
4. Ways C and D are not taken in 2.x.

**Known limits.** No reader was run in this study: what is said of them comes from their own pages. An export is a copy:
it does not follow the notebook, and it must be made again after a change.

---

### ADR-44 — A naming convention approved is a decision taken

**Status:** Accepted 2026-12-24 (user decision, issue #97), implemented in `telcontar.core.policy`,
`telcontar.core.conformance`, `telcontar.core.decided` and `telcontar.core.naming`. It amends ADR-40
(plans that run without another approval) and ADR-30 (the `policy` mode).
**Context.** A naming convention could be approved only with a folder plan. Even then, a rename waited for a
person as soon as a model had read one of its fields.
**Decision.**

1. **A convention alone.** `structure` is optional in a policy: a person can approve a naming convention with
   no folder plan. Only a person approves.
2. **No other rule comes with it.** `policy.propose` with a `naming` and no `structure` keeps only the
   `naming` and the `rename_min_confidence` sent (not sent: the approved one stays); any other rule is left out, with or without a policy in
   force, because the approval form shows the naming only. While a policy is in force, the proposal is that
   policy with these two replaced: the filing, trash, quarantine and archive rules stay. With none, there are
   no criteria. If filing rules came in force after a naming-only proposal was made, approving it is refused
   (`filing_rules_in_force`): propose again.
3. **Validating a taxonomy keeps a convention approved alone:** the default policy, with that naming and its
   thresholds.
4. **The language of the labels.** The proposal stores `naming.lang` (the base's language, else the user's,
   else English), set by the server, never by the caller. `{type}` renders as the label of the type in that
   language, so the wanted names do not change with the reader's language.
5. **What a model read counts.** With `naming.lang`, any field counts from `rename_min_confidence` (0.8 by
   default), whoever filled it, also in a plan that mixes renames with moves: such a plan runs alone in
   `policy` mode when every operation conforms.
6. **Plans of renames only, all conforming,** need no approval in `policy` mode (recorded as run by the
   policy, with its sample to check by hand) nor in `destructive_only` (recorded as decided). They wait in
   `always` mode, and when the machine policy sets `always` or `destructive_only`. In `destructive_only`, a
   plan that mixes renames with anything else waits.
7. **Earlier conventions.** A convention approved before has no `lang`: same digest, still approved, same
   narrow rules (`{type}` is the id, a field a model filled never counts). Approving again gives the new rules.
8. `kb.check` does not report a name that is the wanted one plus the number that a collision added
   (`name (2).pdf`).

A different name, a missing field, or a field below the threshold always waits for a person.

**As built.** `policy.propose` with a naming also returns `examples`, `to_rename` and `left_aside`. The command
`naming.apply` and `tct rename` rename the documents by the convention in force ([Daemon and
CLI](specs/daemon-cli.md#tct-rename)). It also runs right after a person approves the naming, in the form of
`policy_propose` (a proposal with no `structure`) or with the *Approve and rename* button of the policy view
([MCP surface](specs/mcp-surface.md#mcp-apps)). Since 2.3.0 the dashboard of the app has a button for the whole
base, and an assistant has the tool `naming_apply`. The tool gives a model no new power: a plan of conforming
renames (`plan_create`, then `plan_apply`) already ran without another approval, and the modes that make such
a plan wait hold here too. `placement.plan` also
adds the rename of each document it files, and of the new ones it does not file, when the fields are sure enough.

**Known limits.** A model states the confidence of the fields it reads: a wrong value at or above the
threshold renames a file with no person. The control sample (`policy` mode only), `tct undo` and the history
remain.

### ADR-45 — Scanned pages are read on this machine, by PP-OCRv5

**Status:** Accepted 2026-12-25 (user decisions), implemented in `telcontar.core.inference.ocr`,
`core.extraction.scans` and `core.commands.doc_image`. Amends ADR-14 (a model of Chinese origin with no
alternative at its tier) and ADR-42 (`pillow` is a dependency again, in the reader process only).
**Context.** A scan had no text: neither search nor analysis saw it. The user asked for a comparison of
PP-OCRv5 and docTR, and for the non-Chinese model at close quality.
**Measure.** 60 pages made from the text PDFs of the corpora, 20 per language, half clean and half poor (tilt, blur,
noise, JPEG), 2 vCPU. Share of wrong characters, French / English / German:

| Model | Size | Clean | Poor | Median per page |
|---|---|---|---|---|
| PP-OCRv5 mobile, `latin` (RapidOCR code) | 13 MB | 0.00 / 0.03 / 0.00 % | 0.43 / 4.61 / 0.84 % | 3.8 s |
| docTR (OnnxTR, multilingual PARSeq) | 97 MB and a detector | 0.78 / 0.22 / 2.52 % | 9.83 / 5.13 / 12.71 % | 12.6 s |
| PP-OCRv5 with our code (kept) | 13 MB | 0.09 / 0.03 / 0.05 % | 0.00 / 0.02 / 0.09 % | 4.4 s |

The only multilingual docTR model does not know `ß`, `œ`, the French quotation marks nor the dashes. The times were taken
while other work ran on the machine. The last line comes from `python -m benchmarks.run ocr --pages 20`, with
pages made in the same way.
**Decision.**

1. **PP-OCRv5** (Apache-2.0, official ONNX files, pinned by SHA-256). The setup wizard says "Chinese origin". The
   weights are data for `onnxruntime`: no code of the publisher runs, and nothing leaves the machine.
2. **Our own code around it**, on `numpy` and Pillow. The usual libraries need OpenCV, shapely and pyclipper, which
   has no Windows ARM64 build.
3. **When.** A scan is read by the next analysis, or when its text is opened (`doc.text`), never in the background. A
   call reads for 20 s, keeps what it read and answers `job_running` while pages are left.
4. **Which pages.** PNG, JPEG and TIFF files, and the pages of a PDF with no text layer. Not the pictures inside
   Office files.
5. **`[routing] ocr`** is `local` or `runtime`; `runtime` means that scans are not read. No image goes to a service
   for its text.
6. **Personal data.** The list of names found in the text before is dropped when scanned pages are added, so a person
   rule refuses the document until an analysis looks for names again. In such a text the shape of an IBAN is
   enough: one misread character breaks its checksum.
7. **An image for a model that sees** (`doc.image`) follows the egress rules. It cannot be masked: when a rule
   masks or blocks, the recognition reads it first, and it is refused if it shows such data or cannot be checked.

**Known limits.** Pages on their side, columns side by side and handwriting are read badly. A page with a poor text
layer keeps that layer. The check of an image reads text: it sees no face and no signature.

### ADR-46 — A reviewed bundle acts at once

**Status:** Accepted 2026-12-31 (user decision), implemented in `telcontar.core.commands.bundles`
(`bundle.apply`), `telcontar.core.views` and the pages of `views/`. It amends ADR-40 (bundles).
**Context.** A validation moved nothing: the moves came later, in a plan that someone still had to make.
**Decision.**

1. **The validation is the order.** When the user validates a bundle in the `bundle` view or in the batch
   review, `view.act` saves, then runs `bundle.apply`: the `duplicate` members go to the trash, the
   `superseded` ones to `_archive/<their folder>`.
2. **It is still a plan**, journalled and undoable, and a [decided plan](specs/safety-policy.md#decided-plans):
   it runs at once when the approval mode allows it. Else it waits in the plans (mode `always`, a failed
   check, or a job such as a scan that holds `plan.apply`).
3. **What another bundle keeps stays.** A file that is a copy in one bundle and an old version in another
   goes to the archive. When the document to read is not on the disk, nothing of its bundle moves: a copy
   could be the last one.
4. **Only what the user just decided.** A bundle validated before this decision never moves by itself: its
   view offers *Move the files*.
5. **Not from the chat.** A bundle validated by a form moves nothing: the model makes the plan, as before
   (skill `tct-bundles`, step 7). `bundle.apply` needs a person, a form or a view; it has no MCP tool.

**Known limits.** One plan holds at most 10,000 operations: the rest waits for a second validation. Only the
app has the **Undo** button (`tct undo` elsewhere). A view link acts as the user, so a model with an HTTP
tool that replays it now moves files too (see the [security model](../security-model.md), section 8).

### ADR-47 — The app may empty old trash

**Status:** Accepted 2026-12-31 (user decision), implemented in `telcontar.core.commands.trash` and
`views/app/`. It amends ADR-10: a purge no longer needs a terminal.
**Context.** Only `tct purge` emptied the trash, so a person who uses the app only never emptied it.
**Decision.**

1. **A reminder with a button, no automatic deletion.** The dashboard shows one row when files have been in
   the trash for longer than the base's limit: `[trash] remind_days` in `.tct/kb.toml`, 60 by default, 0 for
   never. It is also in the app's Settings (`trash.remind`).
2. **The user is asked first,** with the number of files.
3. **Old batches only.** The app calls `trash.empty_old {batches}`: of the named batches, the server deletes
   those still over the limit. A batch with no date is never one of them. `trash.purge`, which takes any
   batch, stays off `APP_METHODS`.
4. **Unchanged:** all three commands that write (`trash.purge`, `trash.empty_old`, `trash.remind`) are for
   the user only, there is no MCP tool, and `core/repository/purge.py` stays the only module of the core
   that deletes.

**Floor.** The app deletes nothing that has been in the trash for less than 30 days (`MIN_TRASH_DAYS`): a
smaller `remind_days` counts as 30, whatever `kb.toml` or `trash.remind` says.

**Known limits.** A holder of an `app` token can set the limit to 30 days, then delete every dated batch older
than that with no question: the question is in the page.

### ADR-48 — The identity sheet is for its readers

**Status:** Accepted 2026-12-31 (Phase 43, BL52; user idea of 2026-12-29; the details decided in the
sprint), implemented in `telcontar.core.identity`, `telcontar.core.commands.sheet` and `views/review/`. It
amends ADR-37.
**Context.** The sheet is what a person or an agent reads first in the folder. It has to say how to use the
base.
**Decision.**

1. **Seven sections:** `purpose`, `where_to_find`, `reference_documents`, `naming`, `careful`,
   `key_concepts`, `main_actors`. The older ones (`theme_domain`, `audience`, `scope`, `organisation`,
   `profile`) are still read, shown and read back, and no longer asked for.
2. **A quieter block.** A section with no text is left out. A section nobody confirmed is marked in its anchor
   (`<!-- tct:section NAME unconfirmed -->`), with no visible line; the old `_(hypothesis)_` line is still read
   back.
3. **The user validates section by section** (the `sheet` view: the `sheet_review` tool, or Reviews in the
   app). Accepted as written, a section is confirmed. A comment makes it a hypothesis again; the comment is
   kept in the records, never in the README. Words that changed since the user read them are not decided.
4. **The assistant finds the comments** (`discovery.sample`, `kb.readme`) and writes those sections again. New
   words clear the comment (`discovery.save` gives it back in `replaced_comments`); the same words keep it.

**Known limits.** telcontar 2.3 or older cannot read a base whose sheet has the new sections. The comments
travel with the folder (`sheet.jsonl`). A view link acts as the user (see the
[security model](../security-model.md), section 8).

---

## Minor decisions from the register

| Q | Decision |
|---|---|
| Q-01 | "un README.md et un état de …" reads "état des lieux" (inventory report). |
| Q-02 | Memory folder named `.tct/` (after the `tct` command); `.tctignore` for exclusions. |
| Q-11 | Merging documents into a consolidated one: after 2.0. |
| Q-12 | The base's identity sheet is `README.md` at the directory root, with a maintenance marker. |
| Q-13 | Jev questions moot while the server-side endpoint is set aside (ADR-05). |
| Q-18 | Right-click submenu "Telcontar": Open dashboard, Discover this folder, Ventilate new files, Open in my agent. |
| Q-19 | Officially supported runtimes, covered by CI scenarios: Claude Code, Claude Desktop and Cowork, VS Code, opencode. Hermes: community support. |
| Q-21 | Notes and syntheses from dialogue live in `.tct/notes/`, exportable. |
| Q-24 | 2.x migrates a 1.x `.organizer/` on first open. |
| Q-25 | English, French, German; English by default; language chosen at first start; `kb.toml` may pin it per base. |
| Q-26 | Sensitivity policy: **not** blocking by default; configurable when wanted (enterprise policy may impose it). |
| Q-27 | Discovery sample: 10 % of the base, capped at 30 documents per round, configurable. |
| Q-28 | Four capitalisation dispositions (reference, useful, contextual → archive after extraction, no value → trash); thresholds calibrated on a pilot corpus (synthetic, per ADR-22). |
| Q-29 | The user resolves contradictions; the justification is recorded. |
| Q-30 | Native-structure fragments; a title slide or near-empty page attaches to the next fragment. |
