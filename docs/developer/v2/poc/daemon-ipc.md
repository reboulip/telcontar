# POC-6 — Daemon IPC

!!! warning "Outcome: provisional — go with workarounds (one open Windows failure)"

    On Linux and Windows (CI run 46246762551): on-demand start, one daemon under concurrent
    starts, two CLIs and one MCP relay writing together, relay latency, idle stop, crash recovery
    and own-user access control work. **On Windows a daemon started by the MCP relay dies when its
    MCP host exits** (S9 FAIL). With a WMI launch it survived under the real SDK host, but that is
    not the default and not yet accepted. The cross-user pipe check on a client machine is deferred to G2 (decision D-07: the GitHub proof is accepted).

## Question

Does a per-user daemon, reached by JSON-RPC over a named pipe or a Unix socket, behind one
`KbClient` interface, work on Windows and Linux (ADR-06, ADR-27)?

## Protocol as run and deviations

[`spikes/daemon-ipc/harness.py`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/daemon-ipc/harness.py) (tag `g0-spikes`; the folder was removed from `develop` in Phase 31) runs scenarios S1–S11 against a toy daemon, a toy CLI and a stdio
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

| Item | Linux CI | Windows CI | Local (Linux) |
|---|---|---|---|
| Date | 2026-11-29 | 2026-11-29 | 2026-11-28 and 29 |
| OS | ubuntu-latest, kernel 7.0 azure, 4 vCPU | Windows Server 2025 (10.0.26100), 4 vCPU | Debian 12 container, kernel 6.1, 2 vCPU, 3.7 GB |
| Python | 3.12.16, 3.13.18 | 3.12.10, 3.13.17 | 3.13.15 |
| `mcp` | 1.28.0 | 1.28.0 | 1.28.0 |
| `pywin32` | — | 312 | — |
| SQLite (WAL) | 3.54.1 | 3.49.1, 3.50.4 | 3.53.1 |

CI evidence: GitHub Actions run **46246762551** (workflow `POC-6 daemon IPC`, commit `962d792`,
2026-11-29): both ubuntu jobs passed; both Windows jobs failed on S9 only. An earlier run,
46245791171 (commit `708b150`), also failed S10 on Windows because of a harness fault (below).

!!! note "Latency numbers"

    Compare latencies with the CI figures. The local host was shared with other jobs (load
    average 1.0–2.9 on 2 vCPU); its latencies are about 1.5 to 5 times those of CI.

Not measured: a real MCP host (Claude Code, Claude Desktop), SDK v2, a standard (non-admin)
Windows desktop, network or synced folders, antivirus or EDR reaction, sleep/hibernate, macOS.

## Results vs go criteria

Ranges cover Python 3.12 and 3.13 in run 46246762551.

| Criterion | Threshold | Linux CI | Windows CI |
|---|---|---|---|
| Latency added by the relay (S4) | < 5 ms p95 | PASS: 2.1–2.3 ms | PASS: 2.3–3.1 ms |
| Direct daemon ping (S3, 1000 calls) | < 5 ms p95 | PASS: 0.19–0.20 ms | PASS: 0.12–0.23 ms |
| Start: client to handshake (S1, 10 cold starts) | ≤ 5 s | PASS: p50 83 ms, max 104 ms | PASS: p50 143–175 ms, max 313 ms |
| Relay spawn to `initialize` (S1) | < 1.5 s | PASS: p50 0.46–0.47 s | PASS: p50 0.57–0.73 s |
| Five clients start at once (S2, 5 rounds) | one daemon | PASS | PASS |
| Two CLIs (500 rows each) + relay (200) (S5) | all succeed, no lock error | PASS: 1200 rows | PASS: 1200 rows |
| CLI client killed mid-job (S6) | job continues | PASS: 30/30 | PASS: 30/30 |
| Idle stop (S7, 1.5 s timeout) | after timeout; never during a job | PASS: 1.66–1.67 s | PASS: 1.58–1.60 s |
| Access control, own user (S8) | owner only | PASS: 0600 in 0700 | PASS: one ACE (current SID, full access); network path and second first instance refused |
| Access control, other user (S8) | refused | PASS: refused by file modes, and by `SO_PEERCRED` with modes opened | ACCEPTED on the CI proof at G0 (D-07); client machine at G2 |
| Daemon survives its MCP host (S9) | survives | PASS: clean exit and killed host | **FAIL**: dies in both cases |
| Daemon killed (S10) | clients recover | PASS: restart 87 ms, one resume | PASS: restart 162–176 ms, one resume |
| Protocol and errors (S11, 12 checks) | stable codes | PASS | PASS |

Local run (2 vCPU, loaded): same verdicts as Linux CI except S4, which **failed** (5.5–7.8 ms p95
added, over 7 runs), and S8, whose other-user part did not run (no sudo).

S4 detail, milliseconds p50 / p95, 500 calls each:

| Path | Linux 3.12 | Linux 3.13 | Windows 3.12 | Windows 3.13 | Local |
|---|---|---|---|---|---|
| `DaemonClient` ping | 0.24 / 0.27 | 0.21 / 0.25 | 0.17 / 0.24 | 0.27 / 0.33 | 0.41 / 0.66 |
| MCP call without the daemon | 2.16 / 2.32 | 2.08 / 2.24 | 2.11 / 2.38 | 2.87 / 3.24 | 3.42 / 5.10 |
| MCP call relayed to the daemon | 2.34 / 2.54 | 2.23 / 2.37 | 2.23 / 2.53 | 3.10 / 3.43 | 3.82 / 6.86 |

The daemon hop inside the relay costs 0.12–0.23 ms at p50 in CI. The rest of the added time is the
MCP SDK stdio round trip, which any stdio MCP server pays. The earlier run measured 1.2–2.6 ms
p95 added, so runner-to-runner variation is about 1 ms.

### Windows: the daemon and the MCP host's Job Object (S9)

| Variant (same result on 3.12 and 3.13) | Launch used | Daemon survives |
|---|---|---|
| Real SDK 1.28 host, clean exit | default | no |
| Real SDK 1.28 host, killed | default | no |
| Real SDK 1.28 host, clean exit, `TCT_DETACH=wmi` | WMI | yes |
| Own job, `KILL_ON_JOB_CLOSE` + `BREAKAWAY_OK` | breakaway | yes |
| Own job, `KILL_ON_JOB_CLOSE` only | inside the job | no |
| Own job, `KILL_ON_JOB_CLOSE` only, `TCT_DETACH=wmi` | WMI | yes |

This is a real failure of the default launch, not a test defect. It breaks "jobs survive the
client" for a daemon that `tct mcp` started; a daemon started by a terminal CLI was not affected
in S1–S8.

After a crash, the daemon that the relay restarts is subject to the same rule: in S10 it did not
survive the close of the relay session on Windows (it did on Linux).

### Earlier run: the S10 harness fault

In run 46245791171, S10 on Windows expected one resume and found two. Recovery itself worked
(the resumable job reached 40/40), but the scenario closed its relay session before reading the
job. That killed the restarted daemon (the S9 effect), so a third daemon resumed the job again.
The scenario now checks recovery while the session is open and only records survival after the
close; S9 keeps the verdict. In run 46246762551 S10 passes with one resume.

## Maintainer checks

| Check | How | Status |
|---|---|---|
| The Windows named pipe refuses another OS user | the spike README at tag `g0-spikes`, and now `scripts/windows/probe_pipe.ps1` | PASS on a Windows Server runner (2026-11-30, see below); accept it or repeat on a client PC at G0 |

Run [46390979571](https://github.com/reboulip/telcontar/actions/runs/46390979571): the owner of the daemon connected to the pipe; a new local account that is not an
administrator got `UnauthorizedAccessException` ("Access to the path is denied").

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
| The MCP SDK puts a stdio server in a Windows Job Object with `KILL_ON_JOB_CLOSE` and without `BREAKAWAY_OK` (`mcp` 1.28.0 `os/win32/utilities.py`; confirmed by S9). A daemon started by the relay dies with the host. | Not solved by the default launch (`CREATE_BREAKAWAY_FROM_JOB`, else inside the job). Measured: with `Win32_Process.Create` (WMI) the daemon survived under the real SDK host. Other options, not tried: a launch through Task Scheduler, or accept it and rely on checkpoint resume. |
| The SDK's default stdio environment does not pass `XDG_RUNTIME_DIR` (checked in S8). A relay and a terminal CLI would compute different socket paths. | One path derived from the data dir; `/tmp/telcontar-<uid>/<hash>.sock` (owner-checked, 0700) when it exceeds 100 bytes. |
| `asyncio` creates pipes with no security descriptor and in message mode. | Override `PipeServer._server_pipe_handle` (private CPython API): byte mode, owner-only DACL, remote clients rejected, first-instance flag. |
| On Windows the client does not verify who owns the pipe it opens (pipe-name squatting, impersonation). Linux checks `SO_PEERCRED` on both sides. | Not handled. Phase 31: check the pipe owner SID before sending anything. |
| The relay keeps a connection open, so the daemon never idles while a runtime is running. | Accepted: matches "no connected client". |

## Unverified assumptions

- The CI runner is an elevated administrator inside the runner's own Job Object (the harness
  reports it): a standard user's desktop may differ.
- A WMI-launched daemon still reported being in a job object. Which job, and which limits it
  imposes (memory quota, lifetime), is not known.
- Corporate endpoint protection may block process creation through WMI. Windows builds ship
  unsigned for now (SignPath refused), which could make this more likely. Not measured: CI
  launched the venv `python.exe`, not the packaged executable.
- Real hosts (Claude Code, Claude Desktop, other SDKs) may or may not use a kill-on-close job.
- S9 through the SDK host depends on the venv launcher having started the real interpreter after
  the job was assigned (the daemon did report being in a job). The own-job variants do not
  depend on it.
- SDK v2 may launch servers differently, and may not depend on `pywin32`.
- A service manager that kills a whole cgroup (systemd user units) would also kill a daemon
  started with `start_new_session`.
- `flock` and Unix sockets assume a local data directory, not a network share.

## Proposed ADR update

For ADR-06, append:

> **Phase 0 outcome (POC-6, 2026-11-29, provisional):** the on-demand daemon works on Linux and
> Windows: one daemon under concurrent starts, one SQLite writer for two CLIs and an MCP relay,
> idle stop and crash recovery. Exception: on Windows the MCP SDK's Job Object kills a daemon
> started by `tct mcp` when the host exits, so jobs do not yet survive that client. Phase 31 must
> choose a launch that escapes the job (in CI a WMI launch survived under the real SDK host; not
> tested with endpoint protection or the unsigned packaged build) or accept resume-on-next-start.
> The cross-user pipe check is pending.

For ADR-27, append:

> **Phase 0 outcome (POC-6, 2026-11-29, provisional):** JSON-RPC 2.0, one object per line, over a
> Unix socket or a named pipe, with stdlib `asyncio` and `pywin32` only. The relay adds 1.2–3.1 ms
> p95 in two runs on 4 vCPU CI runners (target < 5 ms, met), but 5.5–7.8 ms on a loaded 2 vCPU host; the daemon
> hop itself is well under 1 ms at p50. The Unix socket lives under the data directory, not
> `$XDG_RUNTIME_DIR`.

## Items to amend (Phases 29–38)

- **AF1** — socket path (drop `$XDG_RUNTIME_DIR`); handshake rule for older and newer clients;
  Windows launch method and its fallback; pipe DACL and client-side owner check; the daemon takes
  its directories as arguments (a WMI launch inherits no environment).
- **AF3** — resend only read-only methods after a lost connection; connect lazily so
  `initialize` stays fast: spawn to `initialize` already uses 0.3–0.7 s in CI (up to 1.1 s on the
  local host) of the 1.5 s budget.
- **AF7** — contract tests for S2, S5, S6, S10 on both OSes; a Windows test that closes a
  kill-on-close job and expects the daemon to live.
  Crash-recovery tests must not depend on a daemon owned by an MCP host on Windows.
- **AM7** — uninstall stops the daemon and removes the `/tmp` fallback socket directory.

## Reproduce

```console
git checkout g0-spikes
uv sync --frozen
uv run --no-sync python spikes/daemon-ipc/harness.py
```

The spike lives only at the tag `g0-spikes` (the code of Phase 31 replaced it). Results land in `spikes/daemon-ipc/.cache/results-<platform>.json`; CI uploads one artifact per
OS and Python version (14 days).
