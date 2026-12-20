# Architecture (2.x)

The MCP server becomes the product: it carries the business core, the journeys and the
guardrails. Agentic runtimes, the local app and the command line are only clients. The 1.x
architecture pages live on the
[maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x) branch.

!!! note
    Implemented through Phase 38 (Windows integration, enterprise policy, packages, 2.0 docs),
    except gate G5: the clean Windows 11 VM validation is not yet run. This page is the overview;
    where it and a spec's *as built* note differ, the spec is the rule. See the
    [overview](index.md) for status.

## Component overview

```
  Agentic runtimes          Browser / pywebview          Explorer right-click,
  (Claude Code, Desktop,    window                       scheduled tasks, shell
   VS Code, opencode, Vibe)
        │ stdio                    │ HTTP 127.0.0.1 + token        │ command
        ▼                          ▼                               ▼
┌────────────────────────────────────────────────────────────────────────────────┐
│  tct daemon  (one per user, started on demand, stops when idle)   ADR-06       │
│                                                                                │
│  Facades (no business logic)                                                   │
│  ┌──────────────────────┐  ┌──────────────────────┐  ┌──────────────────────┐  │
│  │ MCP server (SDK v2)  │  │ Web app + MCP Apps   │  │ CLI  tct …           │  │
│  │ tools, resources,    │  │ 7 screens, shared    │  │ status, log, scan,   │  │
│  │ prompts, elicitation,│  │ views (ui://tct/…)   │  │ ventilate, install,  │  │
│  │ jobs/tasks, skills   │  │                      │  │ undo, purge, models  │  │
│  └──────────┬───────────┘  └──────────┬───────────┘  └──────────┬───────────┘  │
│             └─────────────────────────┼─────────────────────────┘              │
│                                       ▼                                        │
│  telcontar.core  (one Python library)                               ADR-01     │
│  ┌──────────┬────────────┬───────────┬──────────┬──────────┬────────┬───────┐  │
│  │ state    │ extraction │ analysis  │ graph    │ search   │ plans  │ safety│  │
│  │ scan,    │ text,      │ local     │ concepts,│ FTS5     │ journal│ paths,│  │
│  │ levels   │ fragments, │ inference,│ KUs,     │          │ undo,  │ egress│  │
│  │          │ cache      │ worklists │ relations│          │ policy │ sensit│  │
│  ├──────────┴────────────┴───────────┴──────────┴──────────┴────────┴───────┤  │
│  │ profiles (Markdown + YAML) · repository (.tct/ records) · jobs · history │  │
│  └──────────────────────────────────────────────────────────────────────────┘  │
│                                                                                │
│  Embedded runtime (Pydantic AI) — only when no existing runtime is used ADR-15 │
│  connects to the MCP facade like any client; holds the model key (keyring)     │
└───────────────┬───────────────────────────────┬────────────────────────────────┘
                │                               │ egress, journaled
                ▼                               ▼
┌───────────────────────────────┐   ┌─────────────────────────────────────────┐
│ Directory + .tct/  (shared)   │   │ LLM of the client runtime (key on the   │
│ user documents, text records, │   │ client side, never on the server)       │
│ taxonomy, journal, bin/       │   │ Local models (downloaded, tier 0)       │
├───────────────────────────────┤   └─────────────────────────────────────────┘
│ Local data (per user)         │
│ state.db (SQLite + FTS5),     │
│ graph (Relate), text cache    │
│ — all rebuildable from .tct/  │
└───────────────────────────────┘
```

## Components

**Core (`telcontar.core`).** All logic: repository and records, scan and document state, profiles,
extraction and fragments, local inference and analysis worklists, graph access layer, search,
plans and policy, safety (path confinement, no-overwrite, injection delimiter, egress, sensitivity),
jobs, history. Pure Python, no I/O framework assumptions; every public entry point takes a
`KnowledgeBase` handle opened by the daemon (or, in tests, in-process).

**Daemon (`telcontar.daemon`).** The single writer for every open base (ARCH-05). Hosts the jobs
(scans, analysis, bundle detection), the file watcher, the local HTTP server for
the app and MCP Apps, and the embedded runtime when enabled. Started by the first client, stopped
after an idle delay. See [Daemon & CLI](specs/daemon-cli.md).

**MCP facade (`telcontar.mcp`, command `tct mcp`).** A stdio MCP server built on SDK v2. Each runtime
launches `tct mcp`, which relays to the daemon over IPC. Serves tools, resources, prompts, server
instructions, elicitation, job tools, MCP Apps and skills. See [MCP surface](specs/mcp-surface.md).

**CLI (`telcontar.cli`, command `tct`).** Typer + Rich. Human and `--json` output. The only path,
with the app, to user-only actions: undo, purge, policy approval outside a runtime. Every command
that works on a base goes through a `KbClient` obtained from `telcontar.core.client.connect()` (a `DaemonClient` by
default; `--in-process` keeps the core in the CLI process); the commands and the output rules are in
[Daemon & CLI](specs/daemon-cli.md#cli-tct).

**Web app (`telcontar.web`).** Seven screens served by the daemon on `127.0.0.1`; each screen except
settings is also an MCP App. Since Phase 37 (AL1) the same view server also serves the app shell
(`GET /app`, opened by `tct app` with a one-use boot code that the page trades for an `app` token;
`POST /api/call/<method>` runs a fixed list of commands as the user), with the plan, taxonomy and
review screens built, and since AL2a the bases, dashboard and journal screens, and since AL2b the settings screen and the profile editor; since AL5b the first run is the setup wizard (`setup.*`); since AL12 a dialogue screen chats with the embedded runtime (`runtime.chat`, polled through `runtime.chat_events`). See [App & embedded runtime](specs/app-runtime.md#the-app-shell-al1)
and [Daemon & CLI](specs/daemon-cli.md#the-app-phase-37-al1).

**Embedded runtime (`telcontar.agent`).** A Pydantic AI agent restricted to the telcontar MCP server
(no shell, no file tools). Gives an LLM to contexts without an existing runtime. Since Phase 37
(AL3a) its core is in `telcontar/agent/`: `providers.py` (the `[providers.<id>]` entries and their
keys in the OS keyring), `model.py` (an OpenAI-compatible Chat Completions or Responses model, with
the `reasoning_effort` retry), `client.py` (`EngineClient`: the core as the in-process MCP facade
sees it, under a fixed `mcp:tct-embedded-*` actor) and `runtime.py` (the MCP toolset and the agent).
The user-only `runtime.*` commands that manage providers are in `telcontar/core/commands/runtime.py`.
The headless jobs (AL3b, `driver.py`) and the dialogue (AL3c: `chat.py`, the chat turn with the
skills as capabilities; `runtime.chat` and `runtime.answer` in `telcontar/core/commands/chat.py`) are
built. It is imported only when it runs; the
core and the CLI never import it at start. See [App & embedded runtime](specs/app-runtime.md#embedded-runtime-adr-05-adr-15).

## Process model

| Process | Started by | Lifetime | Talks to |
|---|---|---|---|
| `tct daemon` | first client (CLI, `tct mcp`, app launcher, right-click) | until idle timeout (default 15 min, no client, no job) | bases on disk, local models, LLM (embedded runtime only) |
| `tct mcp` | each runtime, via its MCP config | the runtime's session | daemon (IPC) |
| `tct <command>` | user, skill scripts, Explorer verbs, scheduled tasks | one command | daemon (IPC) |
| browser / pywebview | `tct app` or the right-click | user | daemon (HTTP 127.0.0.1) |

## Storage

| Store | Where | Content | Rebuildable |
|---|---|---|---|
| `.tct/` | in the directory, shared | `kb.toml`, `memory.md`, `taxonomy/`, `records/`, `journal/`, `notes/`, `policy/`, `bin/` | no — source of truth |
| `README.md` | directory root | base identity sheet (generated, editable) | yes (from records) |
| `state.db` | local data dir | operational state, indexes, FTS5, jobs | yes |
| graph | local data dir | property graph (Relate by default, LadybugDB as fallback), vector index | yes |
| text cache | local data dir | extracted text and fragments | yes (re-extraction) |

Details: [Repository](specs/repository.md).

## Data flow — analysing new documents through a runtime

```
runtime ──prompt /tct:discover──▶ tct mcp ──IPC──▶ daemon
   │                                                 │ kb_scan job: walk, hash, file-axis states,
   │                                                 │ L0 records, L1 pre-qualification
   │◀──── job id, then kb/status resource ───────────┤
   │ skill tct-analyse-document                      │
   │ ─ analyze(batch, depth=L2) ────────────────────▶│ local inference stages (tier 0, if enabled);
   │◀──── worklist: fragments to read, schema ───────┤ cost estimate (budget ledger)
   │ ─ doc_text(fragment ids) ──────────────────────▶│ egress policy + sensitivity check, journaled
   │   (the runtime's LLM reasons over the text)     │
   │ ─ doc_set_metadata(fields + provenance) ───────▶│ profile validation, records appended to .tct/,
   │ ─ graph_upsert / ku_upsert ────────────────────▶│ state.db and graph updated
```

## Data flow — applying a reorganisation

```
runtime ─ plan_create ─▶ daemon (plan id)
runtime ─ plan_add_ops([move, rename, mkdir, trash, …]) ─▶ typed ops validated (paths confined)
runtime ─ plan_preview ─▶ diff + checks (collisions, path length, emptied folders, policy conformance)
          approval: policy auto-approval │ elicitation form │ MCP App │ two-step + host confirmation
runtime ─ plan_apply(plan id) ─▶ ops executed in order, each journaled; records re-homed
user    ─ tct undo / app ─▶ last plan (or op) reverted from the journal
```

## Trust boundaries (summary)

- Document content is untrusted input: it reaches a model only inside the injection delimiter,
  only through `doc_text`, and only after the egress and sensitivity policies (DEP-03, MEC-16).
- The daemon accepts connections only from the same OS user (pipe/socket ACL) and, over HTTP, only
  on `127.0.0.1` with a per-launch token and an `Origin` check (DEP-02).
- No privilege elevation, no system service, no network port open beyond loopback.
- The agent cannot delete, purge or undo; those are user-only actions.

The living audit, [Security model](../security-model.md), still covers 1.x; Phase 38 extends it to
the 2.x boundaries (DEP-06).
