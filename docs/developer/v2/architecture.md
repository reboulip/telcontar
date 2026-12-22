# Architecture (2.x)

This page shows the parts of telcontar, the processes they run in, where data lives and how a request
flows through them. One core library holds the logic; the MCP server, the local app and the command
line are thin facades over it.

Each spec gives the details of its part. Where this page and a spec differ, the spec is the rule. The
[overview](index.md) gives the status. The 1.x architecture is on the
[maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x) branch.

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
│  │ tools, resources,    │  │ screens, shared      │  │ status, log, scan,   │  │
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

**Core (`telcontar.core`).** All the logic: repository and records, scan and document state,
profiles, text extraction and fragments, local inference and analysis worklists, graph, search,
taxonomy and placement, plans and policy, safety, jobs, history. One function per command, in a
registry that every facade shares. An `Engine` runs the commands, in the daemon or in the test
process.

**Daemon (`telcontar.daemon`).** The single writer of every open base (ARCH-05). It hosts the jobs,
the file watcher, the local HTTP server and the embedded runtime. The first client starts it; it stops
after an idle delay. See [Daemon & CLI](specs/daemon-cli.md).

**MCP facade (`telcontar.mcp`, command `tct mcp`).** A stdio server on the MCP SDK v2. Each runtime
starts its own `tct mcp`, which relays to the daemon. It serves tools, resources, prompts, server
instructions, elicitation, job tools, MCP Apps and skills. See [MCP surface](specs/mcp-surface.md).

**CLI (`telcontar.cli`, command `tct`).** Typer and Rich, with human and `--json` output. With the
app, it is the only way to the user-only actions: undo, purge, approval outside a runtime. It reaches
the core through a `KbClient` from `telcontar.core.client.connect()`: a `DaemonClient` by default,
the core in its own process with `--in-process`. See [Daemon & CLI](specs/daemon-cli.md#cli-tct).

**Web app (`telcontar.web`).** Pages that the daemon serves on `127.0.0.1`: the screens of `tct app`
(bases, dashboard, dialogue, plans, taxonomy, reviews, journal, settings, and the setup wizard at the
first run) and the shared views, which also run as MCP Apps. A page calls a fixed list of commands,
as the user, with a token. See [App & embedded runtime](specs/app-runtime.md#the-app-shell) and
[Daemon & CLI](specs/daemon-cli.md#the-app-phase-37-al1).

**Embedded runtime (`telcontar.agent`).** A Pydantic AI agent for people with no AI runtime. It sees
only the telcontar MCP server: no shell, no file tools. It is imported only when it runs. See
[App & embedded runtime](specs/app-runtime.md#embedded-runtime-adr-05-adr-15).

| Module | Role |
|---|---|
| `providers.py` | the `[providers.<id>]` entries and their keys in the OS keyring |
| `model.py` | the OpenAI-compatible model, Chat Completions or Responses |
| `client.py` | `EngineClient`: the core as an MCP client sees it, under a fixed `mcp:tct-embedded-*` actor |
| `runtime.py` | the MCP toolset and the agent |
| `driver.py` | the headless jobs (`tct analyze --run`, `tct ventilate --llm`) |
| `chat.py` | the dialogue, with the skills as capabilities |

**Installer (`telcontar.install`).** The setup wizard, `tct install` and `tct uninstall`, and the
Explorer right-click menu. See [Integration & deployment](specs/integration-deployment.md).

## Process model

| Process | Started by | Lifetime | Talks to |
|---|---|---|---|
| `tct daemon` | first client (CLI, `tct mcp`, app launcher, right-click) | until idle timeout (default 15 min, no client, no job) | bases on disk, local models, LLM (embedded runtime only) |
| reader (`tct _read-files`) | the daemon, at the first Office, PDF or HTML file to read | until 60 s without work, or a parse that hangs | daemon (pipes); see [ADR-42](decisions.md#adr-42-files-are-parsed-in-a-reader-process) |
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

The full analysis is in the [Security model](../security-model.md) (DEP-06).
