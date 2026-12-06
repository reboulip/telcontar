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

The CLI has no `--in-process` flag today: it gets its client from `telcontar.cli.app.make_client()`,
which calls `telcontar.core.client.connect()`, and tests replace that one function. Business code
never knows which implementation runs.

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

Twelve base and document commands exist: `kb.init`, `kb.open` and `kb.close`
(`telcontar.core.commands.kb`), `kb.log` (`telcontar.core.commands.history`), `kb.rebuild`
(`telcontar.core.commands.rebuild`), `kb.scan` (`telcontar.core.commands.scan`), `kb.diff`
(`telcontar.core.commands.diff`), `kb.stats` (`telcontar.core.commands.stats`), `kb.status`
(`telcontar.core.commands.status`), `kb.migrate` (`telcontar.core.commands.migrate`), and `doc.list`
and `doc.get` (`telcontar.core.commands.doc`). `open_kb` and `close_kb` wrap `kb.open` and `kb.close`:

| Command | Params | Result |
|---|---|---|
| `kb.init` | `path`; `name` (default: the folder name); `profile` (default `generic`); `portable` (default `false`) | `kb_id`, `root`, `name`, `profile`, `schema_version`, `created` |
| `kb.open` | `path`: a folder inside a base, or a base id | `kb_id`, `root`, `name`, `profile`, `schema_version`, `read_only`, `read_only_reason` |
| `kb.close` | none: the base is named by the `kb` argument | `kb_id`, `closed` |
| `kb.log` | `since`, `until`, `kinds` (a list), `limit` (1 to 500, default 50), `cursor`, `order` (`desc` by default, or `asc`); all optional | `events` (each `{v, id, at, by, actor, kind, data, summary}`), `next_cursor` |
| `kb.rebuild` | `scope`: `index` (default) or `graph` | `scope`, `shards_replayed`, `documents`, `contents` |
| `kb.scan` | none | `job_id` |
| `doc.list` | `state` (a list of file states), `level` (`L0` to `L4`), `path_prefix`, `cursor`, `limit` (1 to 500, default 50); all optional | `items` (each `{doc_id, path, state, duplicate, content_id, from, level}`), `next_cursor` |
| `doc.get` | `doc`: a document id or a base-relative path with `/` separators | `doc_id`, `path`, `state`, `duplicate`, `content_id`, `from`, `level`, `size`, `first_seen`, `last_change`, `missing`, `versions`, `locations`, `fields`, `proposals`, `markers`, `embedded`, `same_content` |
| `kb.diff` | `since`: a date, a date-time with a time zone, a history event id or a scan id; `limit` (1 to 5000, default 200) | `since` (the point, as a UTC instant), `new`, `modified`, `moved` (each `{from, to}`), `missing`, `truncated` |
| `kb.stats` | `depth` (1 to 8, default 1) | `documents`, `by_state`, `duplicates`, `contents`, `size_bytes`, `formats`, `folders` (each `{path, documents}`), `years`, `coverage` |
| `kb.status` | `path` (a base-relative folder), `state` (a list), `type`; all optional | `v` (1), `kb`, `filters`, `last_scan`, `jobs`, `documents`, `files`, `knowledge`, `reliability`, `suggestions` (see [Document state](document-state.md#tct-status)) |
| `kb.migrate` | `path`; `dry_run` (default `false`); `profile` (a built-in id, default: the best fit) | `status` (`preview`, `migrated`, `resumed` or `nothing_to_do`), `kb_id`, `root`, `profile`, `counts` (`documents`, `quarantined`, `archived`, `entities`, `relations`, `events`, `archive_entries`, `skipped`), `problems`, `quarantine_plan` (`pending` or `none`), `quarantine_moves` (each `{source, to}`), `renamed_to` |

`kb.init` is a write command that needs no open base. It raises `invalid_argument` for a `profile`
that is not a built-in id (the hint lists the ids); a local profile is chosen later, in
`.tct/kb.toml`. `kb.open`, `kb.close` and `kb.log` are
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
item of the previous page, and `next_cursor` is null on the last page. Its `level` (`L0` to `L4`,
also the value of the `level` filter; another value raises `invalid_argument`) starts at `L1` for a
document that the scan pre-qualified, else `L0`, and rises with the sources of the profile's
required fields (see [Document state](document-state.md#knowledge-axis)); `doc.get` gives its
`level` the same way. `doc.get`, `kb.diff` and `kb.stats` are
read-only commands that need a base. `doc.get` finds the document by id, else by path (a path that
several documents have goes to the one that is not missing); an unknown one raises
`invalid_argument`. Its `fields` map each field name to the value a reader sees (the strongest
source wins) with its provenance, an `owner` (`doc` or `content`), `stale` (the list of stale
reasons, empty when the value is current) and `reliability` (the source weight times the
confidence, 4 decimals); `markers` is
`{excluded, quarantined, failed}`; `same_content` lists the other live paths with the same bytes.
`kb.diff` reads only the projection. A document is `new` if it was first seen after the point,
`modified` or `moved` (a rename counts as moved) if its last change is after the point and it was
first seen before, and `missing` if it went missing after the point; so a document changed twice
shows only its last change. A date or a date-time includes the instant; an event or scan id
excludes it, and an id that is neither raises `invalid_argument`. Each list is sorted by path and
cut to `limit`, and `truncated` says so. `kb.stats` is deterministic (no timestamp, every list
sorted). Only live documents (neither missing nor ignored) count, except `by_state`, which counts
all; `folders` groups by the first `depth` path segments (`.` for the root); `years` comes from the
merged `date` field; `coverage` counts the live documents that have each field. `kb.status` is a
read-only command that needs a base, with no absolute path in its result; its model `KbStatus` is
the one schema of `tct status --json` and the future MCP `kb_status`. `kb.migrate` is a write
command that needs no open base (`needs_kb=False`); its steps are under
[Migration from 1.x](migration-1x.md#implementation-phase-30). `kb.open` and `kb.init` raise
`migration_required` (`data.path`) for a folder that holds `.organizer/` and no `.tct/` (`kb.open`
also from a sub-folder of it). What the commands do on disk
is in [Repository](repository.md#creating-and-opening-a-base); the history is under
[Journal](repository.md#journal), the index under [`state.db`](repository.md#statedb), and the scan
and `doc.list` under [Document state](document-state.md#file-axis).

`InProcessClient(home=None, config=None, *, engine=None)` runs the core inside the caller. It
builds an `Engine` (the command dispatcher: open-base table, job runner, event fan-out) from a
`TctHome` and a `UserConfig`; without a `home`, it resolves one from the environment once, at
construction (see [Local state](repository.md#local-state)).

`connect(*, user_home=None)` (`telcontar.core.client`) is what a facade starts from. It returns an
`InProcessClient` whose engine uses a `RoutingJobStore` (durable jobs per base) and the given
`user_home`, so that `kb.init` refuses to make a base of the user's home folder; the CLI passes
`telcontar.core.home.user_home()`, the one place that calls `Path.home()`. Phase 31 makes
`connect()` return a daemon client; its callers do not change.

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

Implemented so far (Phase 30): `init`, `scan`, `log`, `show`, `diff`, `rebuild`, `stats`, `version`
(`tct --version` too), `status`, `duplicates`, `migrate` and `profile convert`. Each
command is a module in `telcontar/cli/commands/`, imported automatically: adding a
command means adding a file. All of them share `telcontar/cli/app.py`, the one Typer `app`.

- **`--json`** prints the exact core result on stdout (UTF-8, indented by 2; the one exception is
  `tct version --json`, which prints compact `{"name", "version"}` and calls no core command). An
  error is then
  `{"error": {"code", "message", "hint", "data"?}}` on stdout, with the exit code set. Without
  `--json`, the result is rendered with Rich and an error goes to stderr as `error <code>: <message>`
  and a `hint:` line.
- **Exit codes.** 2: `invalid_argument` (and Click usage errors). 3: `approval_required`,
  `plan_not_approved` and `migration_required`. 4: `budget_exceeded`. 1: any other error.
- **`--kb <folder|id>`** is on every command except `init` and `migrate` (they take a folder as an
  argument): a base folder or a base id. By default it is the base that holds the current folder.
- **Documents.** `tct show <doc>` takes a document id or a path; a path (relative to the current
  folder) becomes a base-relative POSIX path before `doc.get`. A path outside the base is passed on
  and the core rejects it.

| Command | Purpose | Phase |
|---|---|---|
| `tct init [dir] [--name --profile]` | create a base (`kb.init`); `--profile` defaults to `generic` and must be a built-in id (`invalid_argument` otherwise); there is no `--portable` option while portable bases are refused | 30 |
| `tct scan` | refresh inventory (`kb.scan`), wait for the job, print its summary; a scan interrupted by a crash is resumed | 30 |
| `tct status [--path P] [--state S]... [--type T]` | git-like state (`kb.status`); `--state` repeats and matches any; `--path` is a cwd-relative or absolute path that the CLI makes base-relative. Human output: a `Base` line, then one-row Rich tables `Files`, `Knowledge` and `Reliability`, then `Job` and `Suggestion` lines. Details: [Document state](document-state.md#tct-status) | 30 |
| `tct duplicates` | identical files grouped by content, from the latest scan (built from `doc.list` pages; `--json` prints `{groups: [{content_id, paths}], files}`); the `kb.status` duplicates suggestion names it | 30 |
| `tct log [--since --until --kind --limit --cursor --oldest-first]` | base history (`kb.log`); `--kind` repeats; newest first by default | 30 |
| `tct show <doc>` | record with provenance (`doc.get`) | 30 |
| `tct diff <since> [--limit]` | changes since a date, a date-time with a time zone, a history event id or a scan id (`kb.diff`) | 30 |
| `tct rebuild --index` | rebuild the local index from `.tct/` (`kb.rebuild`); fails with a usage error (exit 2) without `--index`; `--graph` and `--all` come in Phase 34 | 30 (index), 34 (graph) |
| `tct migrate [dir] [--dry-run] [--profile ID] [--yes/-y]` | migrate a 1.x `.organizer/` (`kb.migrate`), scan right after (`scan` in the result holds the scan counts), then offer the one-time copy of the 1.x model settings and key. A folder with `.organizer/` and no `.tct/` makes `kb.open` and `kb.init` fail with `migration_required` (exit 3); the CLI prints that error and does not prompt yet | 30 |
| `tct stats [--depth]`, `tct sample` | deterministic helpers for skills (`stats` is `kb.stats`; `sample` is not there yet) | 30, 34 |
| `tct version` | print the version (same as `tct --version`) | 30 |
| `tct profile convert <toml> [-o PATH]` | convert a 1.x TOML profile to the Markdown format: stdout by default; `--output` refuses an existing file (`path_exists`) and writes atomically; `--json` prints `{id, version, markdown}`. Reads one file, so it does not go through a `KbClient`: no base, no daemon | 30 |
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
