# Performance backlog (after 2.0)

This page holds the performance work that was put off until after 2.0, with what is needed to start it:
the measurements, the target, the steps, the risks and the tests that say it is done. Steps 1 to 3 of P1
(2.1) and P2 (2.4) are built; the rest of this page is not. The user decided the order on 2026-12-22: the two
cheap steps before 2.0, the change of architecture after.

**Done before 2.0:** the index follows only what changed, one write per record, one read of the taxonomy
per plan ([Repository](specs/repository.md#local-state)), and fast readers in a process of their own
([ADR-42](decisions.md#adr-42-files-are-parsed-in-a-reader-process)).

## The rule

The cost of an action must follow what it changes or reads, not the size of the base. The items
below are the places where telcontar still breaks this rule, or pays a start-up cost many times.

## Measurements to start from

Linux container, 2 cores, 4 GB, synthetic corpora, 2026-12-22. Only the plan of renames below was
measured on Windows, where the antivirus and forced disk writes often weigh more: measure there first.

| What | Today | Floor or target |
|---|---|---|
| One MCP session: memory | about 80 MB for each connected client | 14 MB for a Python process that only copies bytes |
| One MCP session: time to the first answer | 2.3 s, of which 1.5 s to load the MCP SDK | 50 ms for the same process, plus the daemon's answer |
| Daemon at rest | 72 MB | unchanged, plus the MCP SDK once |
| `tct <command>`: time before the command starts | 0.73 s | 0.39 s with the daemon client loaded |
| `doc.text` of a known document | 28 ms at 2,000 documents, 150 ms at 10,000 | the same at both sizes |
| `kb.status` | 0.24 s, then 1.2 s | – |
| First search of a session, 2,000 documents (2026-12-25) | 0.5 s in the container, 0.3 s on Windows x64, 0.2 s on ARM64 | – |
| One page of `doc.list` | 0.1 s, then 0.5 s | the same at both sizes |

A plan of 1,700 renames in one folder (`python -m benchmarks.renames`, run by `ci-windows.yml` too), 2026-12-25:

| Machine | `plan.preview` | `plan.apply` | `plan.undo` |
|---|---|---|---|
| Linux container | 3.5 s | 9.3 s | 8.1 s |
| Windows x64, GitHub runner | 5.2 s | 17.7 s | 17.1 s |
| Windows ARM64, GitHub runner | 6.0 s | 18.3 s | 15.9 s |

At Gate G4, before the fix of 2026-12-24, 1,707 moves took 15 minutes on a Windows PC. The runners exclude `C:\`
from the antivirus: a PC can be slower.

## P1 — Reads that do not load the whole base

Start here: small, no process or protocol changes, and useful to every facade.

**Why it is slow.**

- `StateDB.documents_with_state` (`core/state/db.py`) reads every document row, because the state of a
  document and its `duplicate` flag are computed in Python over all rows (`annotate_states`).
- `find_row` (`core/commands/doc.py`) calls it to find one document. `doc.text`, `doc.get` and the
  `doc.set_*` commands go through `find_row`.
- `doc.list` also reads every field (`StateDB.field_rows`) and every content, then cuts one page.
- `notes_changed` (`core/state/search.py`) reads the `note` rows at each search. `kind` is not indexed in an
  FTS5 table, so SQLite scans the whole index.

**Steps.**

1. Give `find_row` a query by `doc_id`, else by `path`. The `duplicate` flag needs only the rows with the
   same `content_id`. `doc.get` also uses the other rows: list what it needs from them first.
2. Page `doc.list` in SQL: `doc_id > cursor`, the path prefix, `LIMIT`. The filters on state and level are
   computed values: read page by page until the page is full.
3. Keep the note stamps in `search_row` (it already holds the row numbers of the other kinds), so
   `notes_changed` does not touch the index.
4. `kb.status` needs totals over the whole base. Count in SQL what can be, and measure before going further.

**Done when** the answers are the same as before, field by field, on the `sirh` M corpus, and `doc.text` and one
page of `doc.list` take the same time at 2,000 and at 10,000 documents (slow test, with a wide margin).

## P2 — Load CLI commands on demand

**Why it is slow.** `commands.discover()` (`cli/commands/__init__.py`) imports every command module, with the
core modules each one needs, before Typer reads the arguments.

**Steps.**

1. Import only the module of the command in `sys.argv`. `tct mcp` and `_read-files` already take such a path
   in `cli/main.py`.
2. For `tct --help` and an unknown command, import everything as today: the help must stay complete.
3. Beware of command groups (`tct policy ...`), of the `telcontar` alias, and of module names that differ from
   the command name. A test must compare the full command tree with what the short path finds.

**Done when** `tct status` starts in under 0.45 s on the machine above, and the CLI tests pass unchanged.

**As built (2.4).** `cli/main.py` imports only the module that `commands.module_of()` names for the first
argument (`uninstall` is in the module `install`). With no argument, an option first or an unknown name, it
imports every module, as before. Measured: `tct status --help`, median 0.603 s against 0.843 s before, on a
busy Linux container. A real command on a quiet machine was not measured yet.

## P3 — The MCP server inside the daemon

The large one. It changes [ADR-06](decisions.md#adr-06-a-local-daemon-owns-the-knowledge-bases-q-06-arch-05)'s
picture, so **write its ADR first**.

```
Today    client ──stdio──> tct mcp (whole MCP server, 80 MB) ──JSON-RPC──> daemon
Target   client ──stdio──> tct mcp (relay, copies bytes)     ──channel──> daemon (MCP server inside)
```

**Target.**

- `tct mcp` becomes a relay. It finds or starts the daemon, opens the local channel, sends one opening
  message, then copies lines both ways. It loads neither the MCP SDK nor Pydantic.
- The opening message carries what the server reads today from its own process: `--lang`, `--kb`, the current
  folder (it gives the default base), the version, and the wish to speak MCP.
- The daemon builds one MCP server object per session with `build_server` (`mcp/server.py`), over the two
  streams of that channel. `MCPServer.run_stdio_async` shows how: `_lowlevel_server.run(read, write, options)`
  takes any pair of streams. This is a private attribute of the SDK, already used for subscriptions.
- The client factory of `build_server` returns an in-process client on the daemon's engine, not a `DaemonClient`.
- The daemon imports the SDK at the first MCP session, not at its own start: the CLI must not pay for it.

**What must not change.**

- **Who acts.** The actor stays `mcp:<client name>`. A session that comes through the relay must never reach a
  user-only command (approve, undo, purge). Today the two processes make this plain; tomorrow it is a check in
  one process, so it needs its own tests and a review of the [security model](../security-model.md).
- **What each client can do.** Forms and MCP Apps depend on the capabilities that the client declares
  (`supports_form`, `client_supports_apps`). They belong to one session. Two clients with different
  capabilities, connected together, must each get the right behaviour.
- **Approvals in progress.** A form waits for the person inside a tool call. It must not block the event loop of
  the daemon, nor the other sessions. If the client leaves, the wait ends and nothing is approved.
- **Subscriptions** to `tct://kb/status`, in both protocol versions.

**Risks, the largest first.**

1. *Life of the daemon on Windows.* The host puts `tct mcp` in a job object that kills its children. The daemon
   already escapes it ([POC-6](poc/daemon-ipc.md), ADR-06 outcomes). Today a dead daemon is started again without
   the client noticing (`Relay.request` opens the base again). In the target, the MCP session dies with the
   daemon. Decide: the relay replays `initialize` to a new daemon, or it exits and the client starts it again.
   Test what each client does when its server exits.
2. *Upgrade.* A newer `tct mcp` can meet an older daemon. The daemon drains for a newer client today
   (`Daemon.hello`): say what happens to the open MCP sessions.
3. *Idle stop.* A connected relay counts as a client, so the daemon stays while a desktop app is open. This is
   already so today: check it still costs less in total.
4. *One fault for all.* An error in the MCP layer of one session must not stop the daemon.
5. *Line size.* `MAX_LINE` is 16 MB in `daemon/protocol.py`. The relay copies raw lines: keep the same limit.

**Steps.**

1. A proof of concept on Windows ARM64 and x64: a relay with a fake server in the daemon. Measure the memory and
   the time to the first answer, kill the daemon during a session, and note what Claude Desktop, Claude Code and
   opencode do. **Stop here if the gain on Windows is not worth the risk.**
2. The ADR, with the answers to risks 1 and 2.
3. Host the server in the daemon behind a setting, and run `tests/mcp` against both ways.
4. Make the relay the default. Remove the old way one version later.

**Done when** `tests/mcp` and `tests/journeys` pass through the relay; a session adds less than 25 MB and answers
in under 0.5 s with the daemon running; two clients with different capabilities work at once; and a test kills the
daemon in the middle of a form and finds nothing approved.

## P4 — MinHash signatures in Rust, only past a threshold

**Do not start this without the measurement.** Take it up when, on a real base, the signatures take more than half
of a `bundle.candidates` run. They took 19 % on the synthetic corpus of 2,000 documents, once the rest was fixed:
10.7 s of 56 s. Nothing else would gain from Rust: hashing, JSON, validation and file watching already run in C or
Rust.

- About one hundred lines, with no file access (`core/bundling.py`).
- A Python version stays, for platforms without a wheel. Both must give the same signatures, bit for bit.
- The cost is permanent: telcontar is one pure Python package today, and would need one per system. The release
  chain can already compile Rust for Windows ARM64 (`relate-db`, about 6 minutes).

**Done when** both versions give identical signatures on the corpora, and the packages install on the four systems.
