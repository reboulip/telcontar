# Spec — Daemon, IPC and CLI

Covers ARCH-01, ARCH-05, Q-06, MEC-17 (file watching), DEP-02, ADR-06, ADR-27. Implemented in
Phases 29–30 (in-process `KbClient`, CLI) and 31 (daemon, IPC, `tct mcp`).

## `KbClient` interface

*Accepted — ADR-27; checked on Windows and Linux by
[POC-6](../poc/daemon-ipc.md), with one open Windows case.*

Every facade calls the core through one interface, `telcontar.core.client.KbClient`: open/close a
base, run a command, start/poll/cancel a job, subscribe to change events. Two implementations:

| Implementation | Used by | Phase |
|---|---|---|
| `InProcessClient` | unit and integration tests; the CLI before the daemon exists | 29 |
| `DaemonClient` | CLI, `tct mcp`, app (via HTTP bridge) once the daemon exists | 31 |

The CLI keeps a hidden `--in-process` flag for tests and debugging. Business code never knows
which implementation runs.

`KbClient` is a `typing.Protocol`. Results are plain JSON-ready dicts; a failure raises a
`TctError` (see [Error codes](mcp-surface.md#error-codes)). Only `InProcessClient` exists today.

| Member | Purpose |
|---|---|
| `call(method, params=None)` | Run one core command, named `<object>.<verb>`; return its result dict. |
| `open_kb(path)` | Shorthand for `call("kb.open", {"path": str(path)})`. |
| `close_kb(kb)` | Shorthand for `call("kb.close", {"kb": kb})`. |
| `job_status(job_id)` | `job.status`: the job record (state, progress, result, error). |
| `job_cancel(job_id)` | `job.cancel`: ask the job to stop at its next safe point; return its record. |
| `job_wait(job_id, timeout=None)` | Poll `job_status` until the state is final (`succeeded`, `failed`, `cancelled` or `interrupted`) and return the record. Raise `TimeoutError` after `timeout` seconds. |
| `subscribe()` | Async iterator of change events: dicts with `type`, `kb` and `at`, plus type-specific keys. The job runner emits `job.state` and `job.progress`. |
| `aclose()` | Release the client. `InProcessClient` cancels running jobs, stops the workers and closes every open base. |
| `async with` | `__aenter__` returns the client; `__aexit__` calls `aclose()`. |

Seven base and document commands exist: `kb.init`, `kb.open` and `kb.close`
(`telcontar.core.commands.kb`), `kb.log` (`telcontar.core.commands.history`), `kb.rebuild`
(`telcontar.core.commands.rebuild`), `kb.scan` (`telcontar.core.commands.scan`) and `doc.list`
(`telcontar.core.commands.doc`). `open_kb` and `close_kb` wrap `kb.open` and `kb.close`:

| Command | Params | Result |
|---|---|---|
| `kb.init` | `path`; `name` (default: the folder name); `profile` (default `generic`); `portable` (default `false`) | `kb_id`, `root`, `name`, `profile`, `schema_version`, `created` |
| `kb.open` | `path`: a folder inside a base, or a base id | `kb_id`, `root`, `name`, `profile`, `schema_version`, `read_only`, `read_only_reason` |
| `kb.close` | none: the base is named by the `kb` argument | `kb_id`, `closed` |
| `kb.log` | `since`, `until`, `kinds` (a list), `limit` (1 to 500, default 50), `cursor`, `order` (`desc` by default, or `asc`); all optional | `events` (each `{v, id, at, by, actor, kind, data, summary}`), `next_cursor` |
| `kb.rebuild` | `scope`: `index` (default) or `graph` | `scope`, `shards_replayed`, `documents`, `contents` |
| `kb.scan` | none | `job_id` |
| `doc.list` | `state` (a list of file states), `level` (`L0` or `L1`), `path_prefix`, `cursor`, `limit` (1 to 500, default 50); all optional | `items` (each `{doc_id, path, state, duplicate, content_id, from, level}`), `next_cursor` |

`kb.init` is a write command that needs no open base. `kb.open`, `kb.close` and `kb.log` are
read-only commands: the engine does not refuse them on a read-only base. `kb.open` keeps the base
open in the engine, and returns the handle that is already open when the root is. `kb.close` refuses
with `job_running` while a job on the base is not final, then closes the base. `kb.log` needs a
base (the `kb` argument, or the single open base) and lists its history, newest first.
`kb.rebuild` is a write command that needs a base. It refuses a read-only base with `kb_read_only`
and a base with a job that is not final with `job_running`; scope `graph` raises `not_supported`
until Phase 34. `kb.scan` is a write command that needs a base and is task-capable: it returns
`{job_id}` at once, and the scan summary is the job's result (follow it with `job.status` or
`job_wait`). A scan that is already running raises `job_running` (`data.job_id`), a read-only base
raises `kb_read_only`, and an `interrupted` scan job of the base is resumed under the same id. It
works with the in-memory job store too, where jobs are not durable. `doc.list` is a read-only
command that needs a base and works on a read-only one; its `cursor` is the `doc_id` of the last
item of the previous page, and `next_cursor` is null on the last page. Its `level` is `L1` for a
document that the scan pre-qualified, else `L0` (a provisional rule, see
[Document state](document-state.md#knowledge-axis)). What the commands do on disk
is in [Repository](repository.md#creating-and-opening-a-base); the history is under
[Journal](repository.md#journal), the index under [`state.db`](repository.md#statedb), and the scan
and `doc.list` under [Document state](document-state.md#file-axis).

`InProcessClient(home=None, config=None, *, engine=None)` runs the core inside the caller. It
builds an `Engine` (the command dispatcher: open-base table, job runner, event fan-out) from a
`TctHome` and a `UserConfig`; without a `home`, it resolves one from the environment once, at
construction (see [Local state](repository.md#local-state)).

**JSON round-trip rule.** `InProcessClient.call` passes its parameters and its result through
JSON (`json.dumps` with `allow_nan=False`, then `json.loads`), so it behaves like the daemon
socket: a value that would not cross the socket fails in a test, not in Phase 31. Parameters that
are not JSON-serialisable raise `invalid_argument`; a result that is not raises `internal`. What
the caller receives is a fresh copy: tuples come back as lists and keys as strings.

## Daemon lifecycle

1. A client resolves the per-user endpoint (named pipe `\\.\pipe\telcontar-<user-hash>` on
   Windows, `$XDG_RUNTIME_DIR/telcontar/daemon.sock` or `<data dir>/daemon/daemon.sock` elsewhere).
2. If nothing answers, the client starts `tct daemon --detach` and waits up to 5 s for the
   handshake. A start lock (`<data dir>/daemon/start.lock`) prevents two clients from starting two
   daemons.
3. **Handshake**: client sends its version and protocol version; on a protocol mismatch the daemon
   finishes running jobs, then exits so the client can start the matching version (upgrade path).
4. The daemon opens bases on demand and holds one **writer lock per base** (`state.db` exclusive
   lock + a lock file in the local folder). A second daemon (another user on a shared folder) gets
   the base **read-only** with a clear message.
5. **Idle stop**: no connected client and no running job for `idle_timeout` (default 15 min) → clean
   shutdown (checkpoint jobs, close bases).
6. **Crash recovery**: on start, stale pid/lock files are cleared; interrupted resumable jobs
   restart from their checkpoint; non-resumable ones are marked `failed` with a reason.
7. Logs: `<data dir>/daemon/daemon.log`, rotated, no document content.

## IPC protocol

- JSON-RPC 2.0, newline-delimited, over the pipe/socket. Methods mirror core commands
  (`kb.status`, `kb.scan`, `job.status`, …) plus `events.subscribe` for change notifications.
- Access control: the OS — pipe DACL for the current user SID; socket file mode `0600` in a `0700`
  directory. No network port.
- The local HTTP server (app and MCP Apps only) binds `127.0.0.1` on a random port, requires a
  per-launch token (header or one-time URL token exchanged for a cookie), and checks `Origin`
  (DEP-02). It is started lazily, the first time a view is requested.

## `tct mcp`

A stdio MCP server (SDK v2) that runs inside the runtime's process tree, connects to the daemon
with `DaemonClient`, and maps MCP tools/resources/prompts to daemon methods. It holds no state of
its own; if the daemon restarts, it reconnects transparently on the next call. Startup budget:
under 1.5 s to first `initialize` response (it must not import heavy modules).

## File watching (MEC-17, part)

The daemon watches open bases with `watchdog`, debounced (2 s). A change marks the inventory dirty,
updates `tct://kb/status` subscribers, and schedules a lightweight incremental scan when the base's
setting allows it (`auto_scan = true` by default). The drop-box ("à classer" folder ventilated
automatically) is after 2.0.

## CLI (`tct`)

Typer + Rich; every command has `--json`; exit codes: 0 ok, 1 error, 2 usage, 3 approval needed,
4 budget exceeded.

| Command | Purpose | Phase |
|---|---|---|
| `tct init [dir] [--profile]` | create a base | 30 |
| `tct scan` | refresh inventory | 30 |
| `tct status [--path --state --type]` | git-like state | 30 |
| `tct log [--since]` | base history | 30 |
| `tct show <doc>` | record with provenance | 30 |
| `tct diff <date\|id>` | changes since a point | 30 |
| `tct rebuild [--index --graph --all]` | rebuild local state from `.tct/` | 30 (index), 34 (graph) |
| `tct migrate [--dry-run]` | migrate a 1.x `.organizer/` (also offered automatically on open) | 30 |
| `tct stats --json`, `tct sample` | deterministic helpers for skills | 30, 34 |
| `tct daemon [--detach --stop --status]` | daemon control | 31 |
| `tct mcp` | stdio MCP server (launched by runtimes) | 31 |
| `tct undo [plan_id]`, `tct restore`, `tct purge` | user-only recovery and deletion | 32 |
| `tct policy show\|approve\|revoke` | user-only policy approval | 35 |
| `tct install\|uninstall <runtime\|explorer>` | runtime and Explorer integration | 32, 38 |
| `tct analyze [--new --stale --depth]` | analysis via the embedded runtime | 37 |
| `tct ventiler` | autonomous ventilation inside the approved policy | 35 (CLI), 37 (with embedded runtime) |
| `tct check` | health check | 36 |
| `tct models list\|pull\|verify` | local inference models | 33 |
| `tct setup` | first-run wizard | 37 |
| `tct app` | open the local web app | 37 |

`telcontar` stays installed as an alias of `tct` for one major version, printing a one-line notice.

## Acceptance criteria

1. Two CLI processes and one `tct mcp` on the same base at once: all succeed; writes are
   serialised; no lock error reaches the user.
2. Killing the client of a running scan does not stop the scan; `tct status` shows its progress.
3. Killing the daemon during an `analyze` job and restarting it resumes the job (worklist progress
   kept).
4. Idle stop happens after the timeout with no client; never while a job runs.
5. Windows named pipe and Linux socket refuse a connection from another OS user (manual check on
   Windows at gate G2).
