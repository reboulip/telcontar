# POC-6 — daemon IPC

A toy daemon that checks ADR-06 and ADR-27. Report: `docs/developer/v2/poc/daemon-ipc.md`.

No extra dependency: stdlib, plus `mcp` 1.x for the relay and `pywin32` (installed with `mcp` on
Windows). It runs in the root environment.

```console
uv sync --frozen
uv run --no-sync python spikes/daemon-ipc/harness.py            # all scenarios
uv run --no-sync python spikes/daemon-ipc/harness.py --only S4  # some of them
```

The harness uses a temporary `TCT_HOME`, writes `.cache/results-<platform>.json` (or `--out`),
and exits 1 when a scenario fails. The daemon, CLI and relay refuse to run without `TCT_HOME`.

| File | Role |
|---|---|
| `protocol.py` | NDJSON JSON-RPC 2.0, `rpc.hello`, 16 MiB cap, error envelope |
| `endpoint.py` | socket path / pipe name, daemon files |
| `transport.py` | Unix socket and named pipe, with access control |
| `startlock.py`, `spawn.py` | start lock, detached daemon launch |
| `daemon.py`, `core.py` | server, idle stop; single SQLite writer, checkpointed jobs |
| `kbclient.py` | `KbClient`, `DaemonClient`, `InProcessClient` |
| `cli.py`, `relay.py` | the two facades (CLI, stdio MCP) |
| `probe_pipe.ps1` | maintainer cross-user check |

## Maintainer check: another Windows user is refused

Use a disposable Windows machine with two accounts (a second standard, non-admin account).

1. As the first user, in the repository, start a daemon that stays up for one hour:

    ```powershell
    $env:TCT_HOME = "$env:TEMP\tct-poc6"; $env:TCT_IDLE_TIMEOUT = "3600"
    uv run --no-sync python spikes/daemon-ipc/cli.py daemon start
    ```

    The `endpoint` field of the output is the pipe name.

2. Copy `probe_pipe.ps1` to `C:\Users\Public\`.
3. Control, same user: expect `CONNECTED`.

    ```powershell
    powershell -ExecutionPolicy Bypass -File C:\Users\Public\probe_pipe.ps1 -PipeName '<endpoint>'
    ```

4. Other user: expect `REFUSED ... UnauthorizedAccessException`.

    ```powershell
    runas /user:<other> "powershell -NoExit -ExecutionPolicy Bypass -File C:\Users\Public\probe_pipe.ps1 -PipeName <endpoint>"
    ```

5. Stop: `uv run --no-sync python spikes/daemon-ipc/cli.py daemon stop`, then delete
   `$env:TEMP\tct-poc6`.

A timeout instead of `UnauthorizedAccessException` is not a pass: check that the daemon is up.
