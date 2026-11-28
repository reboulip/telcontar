# POC-6 — Daemon IPC

!!! warning "Outcome: provisional — go with workarounds (Linux only)"

    On Linux the design works: on-demand start, one daemon under concurrent starts, two CLIs and
    one MCP relay writing together, idle stop, crash recovery. The relay latency criterion
    **fails** (the MCP stdio call costs more than the 5 ms budget; the daemon hop does not).
    **Windows has not run yet** (pending CI), and the cross-user pipe check is
    PENDING — maintainer (G0).

## Question

Does a per-user daemon, reached by JSON-RPC over a named pipe or a Unix socket, behind one
`KbClient` interface, work on Windows and Linux (ADR-06, ADR-27)?

## Protocol as run and deviations

`spikes/daemon-ipc/harness.py` runs scenarios S1–S11 against a toy daemon, a toy CLI and a stdio
MCP relay. Each scenario uses its own temporary `TCT_HOME`.

Deviations from the spec:

- The relay uses the SDK 1.x `FastMCP` (installed in the root environment), not SDK v2.
- The base is a toy SQLite file; `KbClient` has no open/close of bases, and there is no per-base
  writer lock or read-only second daemon, no file watching and no HTTP server.
- The socket is `<TCT_HOME>/daemon/daemon.sock`; `$XDG_RUNTIME_DIR` is not used (see Gaps).
- On a protocol mismatch the daemon drains and exits only when the client is **newer**; an older
  client is refused and the daemon stays.
- S11 (error envelope, 16 MiB cap, upgrade drain, `InProcessClient`) was added.

## Environment and pinned versions

| Item | Linux (local run, 2026-11-28) | Windows |
|---|---|---|
| OS | Debian 12 container, kernel 6.1, 2 vCPU, 3.7 GB | pending CI run |
| Python | 3.13.15 (3.12: pending CI run) | pending CI run |
| `mcp` | 1.28.0 | pending CI run |
| `pywin32` | — | 312 in `uv.lock`; names checked in the wheel, not executed |
| SQLite | 3.53.1, WAL | pending CI run |

CI workflow: `.github/workflows/poc-daemon-ipc.yml` (ubuntu and windows, Python 3.12 and 3.13).

!!! note "Latency numbers"

    Other jobs were using the CPU during the local run (load average 1.0–2.0 on 2 vCPU). Read the
    latency and start-time figures again from the CI artifacts before deciding.

Not measured: a real MCP host (Claude Code, Claude Desktop), SDK v2, network or synced folders,
antivirus or EDR reaction, sleep/hibernate, macOS.

## Results vs go criteria

"Both OSes pass" is the go rule; no Linux result says anything about Windows.

| Criterion | Threshold | Measured on Linux | Linux verdict | Windows |
|---|---|---|---|---|
| Latency added by the relay (S4) | < 5 ms p95 | 5.5–7.8 ms p95 over 7 runs (p50 3.4–3.8 ms) | FAIL | pending CI run |
| Daemon hop alone, direct ping (S3) | < 5 ms p95 | p95 0.31–0.53 ms, 1000 pings | PASS | pending CI run |
| Start: client to handshake (S1) | ≤ 5 s | p50 131–205 ms, max 339 ms (10 cold starts per run) | PASS | pending CI run |
| Relay spawn to `initialize` (S1) | < 1.5 s | p50 0.84–0.94 s, max 1.08 s | PASS | pending CI run |
| Five clients start at once (S2) | one daemon | 5 rounds: one pid, all succeed | PASS | pending CI run |
| Two CLIs (500 rows each) + relay (200) (S5) | all succeed, no lock error | 1200 rows, no lock error, integrity ok | PASS | pending CI run |
| Client killed mid-job (S6) | job continues | finishes 30/30; killed writer leaves a stable base | PASS | pending CI run |
| Idle stop (S7) | after timeout; never during a job | 1.68 s for 1.5 s; alive during a 5 s job | PASS | pending CI run |
| Access control, own user (S8) | 0600 in 0700 | modes verified, also on the long-path fallback | PASS | pending CI run (DACL read-back) |
| Access control, other user (S8) | refused | no sudo locally | NOT MEASURED — pending CI run | PENDING — maintainer (G0) |
| Daemon survives its MCP host (S9) | survives | clean exit and killed host | PASS | pending CI run |
| Daemon killed (S10) | clients recover | restart 150–300 ms; resumable job resumes, other marked failed (see Retries) | PASS | pending CI run |
| Protocol and errors (S11) | stable codes | 12 checks | PASS | pending CI run |

S4 detail (last run, 500 calls each, milliseconds):

| Path | p50 | p95 |
|---|---|---|
| `DaemonClient` ping | 0.41 | 0.66 |
| MCP tool call that does not reach the daemon | 3.42 | 5.10 |
| MCP tool call relayed to the daemon | 3.82 | 6.86 |

The daemon hop adds about 0.4 ms at p50. The rest is the MCP SDK stdio round trip, which any
stdio MCP server pays.

## Maintainer checks

| Check | How | Status |
|---|---|---|
| The Windows named pipe refuses another OS user | `spikes/daemon-ipc/README.md`, `probe_pipe.ps1` | PENDING — maintainer (G0) |

## Library choice and envelope

- **Libraries:** stdlib `asyncio` (Unix server; proactor pipes on Windows) plus `pywin32` for the
  pipe's security descriptor. No new dependency.
- **Envelope:** UTF-8, one JSON-RPC 2.0 object per line, 16 MiB per line. The first call is
  `rpc.hello {protocol}`; the reply carries pid, protocol, version and endpoint. Errors are
  `{"code": -32000, "message", "data": {"code", "hint"}}` with the codes of
  [MCP surface](../specs/mcp-surface.md). Events are notifications with method `event`.
- **Locks:** `start.lock` serialises client-side starts; `daemon.lock` is held for the daemon's
  life, so a socket file found while taking it is stale.
- **Retries:** when the connection is lost mid-call, a read-only method is resent once on a new
  connection (restarting the daemon if needed). A write is never resent: it raises, and the next
  call reconnects. This was added after one local S10 run failed: a call made just after the
  daemon was killed was written to the dying connection.

## Gaps and workarounds

| Gap | Workaround |
|---|---|
| The MCP SDK puts a stdio server in a Windows Job Object with `KILL_ON_JOB_CLOSE` and without `BREAKAWAY_OK` (read in `mcp` 1.28.0 `os/win32/utilities.py`). A daemon started by the relay may die with the host. | The spike tries `CREATE_BREAKAWAY_FROM_JOB`, then starts inside the job. `TCT_DETACH=wmi` (`Win32_Process.Create`) is measured in S9 as an escape route. Effect: pending CI run. |
| The SDK's default stdio environment does not pass `XDG_RUNTIME_DIR` (checked in S8). A relay and a terminal CLI would compute different socket paths. | One path derived from the data dir; `/tmp/telcontar-<uid>/<hash>.sock` (owner-checked, 0700) when it exceeds 100 bytes. |
| `asyncio` creates pipes with no security descriptor and in message mode. | Override `PipeServer._server_pipe_handle` (private CPython API): byte mode, owner-only DACL, remote clients rejected, first-instance flag. |
| On Windows the client does not verify who owns the pipe it opens (pipe-name squatting, impersonation). Linux checks `SO_PEERCRED` on both sides. | Not handled. Phase 31: check the pipe owner SID before sending anything. |
| The relay keeps a connection open, so the daemon never idles while a runtime is running. | Accepted: matches "no connected client". |

## Unverified assumptions

- Every Windows behaviour above, until the CI run.
- GitHub runners may run jobs inside their own Job Object, and their user is an administrator; a
  standard user's desktop may differ.
- S9 through the SDK host depends on whether the venv launcher has already started the real
  interpreter when the job is assigned. The own-job variants of S9 do not have this race.
- Corporate endpoint protection may block process creation through WMI.
- SDK v2 may launch servers differently, and may not depend on `pywin32`.
- A service manager that kills a whole cgroup (systemd user units) would also kill a daemon
  started with `start_new_session`.
- `flock` and Unix sockets assume a local data directory, not a network share.

## Proposed ADR update

For ADR-06, append:

> **Phase 0 outcome (POC-6, provisional):** the on-demand daemon works on Linux: one daemon under
> concurrent starts, one SQLite writer for two CLIs and an MCP relay, jobs survive their client,
> idle stop and crash recovery. Windows results and the cross-user pipe check are pending. On
> Windows, an MCP host's Job Object may kill a daemon started by `tct mcp`; the launch method is
> confirmed in Phase 31 from the POC-6 CI results.

For ADR-27, append:

> **Phase 0 outcome (POC-6, provisional):** JSON-RPC 2.0, one object per line, over a Unix socket
> or a named pipe, with stdlib `asyncio` and `pywin32` only. The daemon hop costs about 0.4 ms p50; the
> "< 5 ms added by the relay" target applies to that hop, not to the MCP stdio round trip itself
> (3.4–3.8 ms p50, 5.5–7.8 ms p95 total on a loaded 2 vCPU host). The Unix socket lives under the
> data directory, not `$XDG_RUNTIME_DIR`.

Restating the latency target is a decision for the user: as written in the POC plan, it failed.

## Items to amend (Phases 29–38)

- **AF1** — socket path (drop `$XDG_RUNTIME_DIR`); handshake rule for older and newer clients;
  Windows launch method and its fallback; pipe DACL and client-side owner check; the daemon takes
  its directories as arguments (a WMI launch inherits no environment).
- **AF3** — resend only read-only methods after a lost connection; connect lazily so `initialize` stays fast; the SDK import alone takes most of the
  startup budget used here (about 0.85 s of 1.5 s).
- **AF7** — contract tests for S2, S5, S6, S10 on both OSes; a Windows test that closes a
  kill-on-close job and expects the daemon to live.
- **AM7** — uninstall stops the daemon and removes the `/tmp` fallback socket directory.

## Reproduce

```console
uv sync --frozen
uv run --no-sync python spikes/daemon-ipc/harness.py
```

Results land in `spikes/daemon-ipc/.cache/results-<platform>.json`; CI uploads one artifact per
OS and Python version (14 days).
