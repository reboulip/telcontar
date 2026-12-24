# POC-2 — MCP Python SDK v2

!!! warning "Outcome: Go with workarounds — provisional"
    The SDK v2 client and an SDK 1.x client get every feature the surface spec needs, on stdio and
    streamable HTTP. Several features need our own code. Two go criteria concern the Claude Code
    interface: they are pending the maintainer check at gate G0. Startup is under 1.5 s at the
    median but not in the worst run.

## Question

Does the MCP Python SDK v2 give us what the [MCP surface spec](../specs/mcp-surface.md) needs
(ADR-02)?

## Protocol as run and deviations

A minimal `MCPServer` ([`spikes/mcp-sdk-v2/server.py`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/mcp-sdk-v2/server.py);
tag `g0-spikes`, the folder was removed from `develop` in Phase 37) provides:

- nine tools with output schemas and the four annotations, including a job-returning `kb_scan`
  and a destructive `plan_apply` with form elicitation;
- the subscribable resource `tct://kb/status` and the MCP App resource `ui://tct/plan`;
- the prompt `check` with translated title, description and text, and server instructions in
  en / fr / de.

It was driven by:

| Driver | Coverage |
|---|---|
| `drive_v2.py` | SDK v2 client; stdio and HTTP; protocols 2026-07-28 and 2025-11-25; 139 checks |
| `drive_v1.py` | SDK 1.x client in its own venv; stdio and HTTP; protocol 2025-11-25; 24 checks |
| `measure_startup.py` | spawn to `initialize` response over stdio, 20 runs per series |
| `claude -p` | automated smoke, headless, built-in tools disabled, only this server loaded |

Deviations from the [protocol](../specs/poc-plan.md#poc-2-mcp-sdk-v2):

- The manual checks in Claude Code and opencode were not done. They are the maintainer's.
- Plans are simulated in memory on synthetic fixtures. No file is changed.
- The server has more tools than the minimum, so that POC-4 and POC-5 can reuse it.

## Environment and pinned versions

| Item | Version |
|---|---|
| `mcp` (server and v2 client) | 2.3.0 (stable, released 2026-10-02; 2.0.0 was 2026-07-28) |
| `mcp-types` | 2.3.0 |
| `pydantic` / `starlette` / `uvicorn` / `httpx2` | 2.14.4 / 1.10.0 / 0.55.0 / 2.16.2 |
| `mcp` (1.x client) | 1.28.0 |
| Claude Code (smoke only) | 2.1.332 |
| Python / OS | 3.13.15, Linux container, 2 vCPU |

Not measured: Windows, Python 3.12, a laptop, dependency weight inside the telcontar wheel (the
spike venv is 40 MB in total, which is not that figure).

## Results vs go criteria

| Criterion | Threshold | Measured | Verdict |
|---|---|---|---|
| All features work with the v2 client | all | 137 of 139 checks pass; 2 are one known gap on 2025-11-25 connections (server `extensions` capability not sent) | PASS |
| 1.x client can call tools, read resources, get prompts | those three | 24 of 24, also subscription and form elicitation | PASS |
| Claude Code shows the prompt titles | translated title visible | interface not observed in CI; maintainer: shown as expected (Claude Code 2.1.333, Windows) | PASS (maintainer, G0 acceptance book, 2026-12-02/05) |
| Claude Code renders the elicitation form | form visible | headless mode answered `cancel`; maintainer: form shown, decline and accept behave as expected | PASS (maintainer, G0 acceptance book, 2026-12-02/05) |
| Startup to first response, median | < 1.5 s | 1.07 to 1.27 s over four series of 20 runs | PASS |
| Startup to first response, worst run | < 1.5 s | series maxima 2.40, 1.47, 1.62, 1.80 s on a host shared with other work | FAIL |
| opencode | manual run | opencode did not start on the maintainer's laptop | DEFERRED to Phase 32 (G0 book R-05; decision D-03 makes the token path moot) |

Details behind the first row:

- Elicitation accept applies the plan. Decline, cancel and `approve=false` leave it pending.
- A client without elicitation gets `approval_required`, then succeeds with `confirm_token`. (The
  POC result. Phase 32 changed it: the token alone never approves, see
  [Safety and policy](../specs/safety-policy.md#approval).)
- Subscription works with `subscriptions/listen` (2026-07-28) and with `resources/subscribe`
  (2025-11-25, our own handler).
- The streamable HTTP app answers a CORS preflight from `http://localhost:8080`. It rejects a
  foreign origin (400 on preflight, 403 on POST).

Server instructions are 620 to 684 characters. Token counts with `tiktoken` (a proxy, not the
Claude tokenizer): `o200k_base` en 136, fr 156, de 147; `cl100k_base` en 136, fr 176, de 179.
All are under the 400-token budget.

Startup: `python -X importtime` shows about 0.99 s cumulative for `import server`, of which
0.90 s is `import mcp`. `import mcp` also loads the client stack (about 0.31 s), which a server
does not need.

### Automated smoke (headless Claude Code)

This is not the manual check. Observed in the server trace and in the reply:

- Claude Code negotiated protocol 2026-07-28 (`server/discover`, `subscriptions/listen`).
- It declared form and URL elicitation, and roots. Its discovery and list requests also declared
  the `io.modelcontextprotocol/tasks` extension; its `tools/call` requests did not.
- It did not declare MCP Apps, so `plan_decide` stayed hidden.
- It received the French server instructions.
- `kb_status` and `plan_preview` worked. The model saw `confirm_token`.
- `plan_apply` raised a form elicitation. Headless mode answered `cancel`. The plan stayed
  pending and the tool returned `plan_not_approved`.
- The stdio server inherited the Claude Code environment, including one variable with `TOKEN` in
  its name (`CLAUDE_CODE_MESSAGING_TOKEN`; names only were recorded).

## Maintainer checks

The runbook is in [`spikes/mcp-sdk-v2/README.md`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/mcp-sdk-v2/README.md);
configurations are in [`spikes/mcp-sdk-v2/runtime-configs/`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/mcp-sdk-v2/runtime-configs)
(both at the tag `g0-spikes`).

*Where the spike's checks live now (Phase 37, AL7).* `drive_v2.py` (the SDK v2 client) is covered by
`tests/mcp/` (`test_server.py`, `test_prompts.py`, `test_views.py`, `test_approval.py`,
`test_dialogue.py`); `drive_v1.py` (an SDK 1.x client) by `tests/mcp/test_sdk_v1_client.py` with
`tests/mcp/client_v1/drive.py` (slow, run by CI); the client configuration templates by the golden
files of `tests/install/test_install.py` (the product writes the real entries). The HTTP transport
runs and `measure_startup.py` were not carried over: the MCP facade is stdio, and the `tests/mcp`
startup gate covers startup (see [Testing & validation](../specs/testing-validation.md#mcp-facade-startup)).

| Check | How | Status |
|---|---|---|
| Claude Code shows the translated prompt title | `/` menu, server started with `--lang fr` | PASS (maintainer, G0 acceptance book, 2026-12-02/05) |
| Claude Code renders the elicitation form; decline and accept | `plan_apply` on `plan-sirh-001` | PASS (maintainer, G0 acceptance book, 2026-12-02/05) |
| Claude Code offers `tct://kb/status` and follows a job | `@` menu, `kb_scan` then `job_status` | PASS (maintainer, G0 acceptance book, 2026-12-02/05): the scan job finished. The prompt names the skill `tct-check`, which no file installs in the test folder: Claude Code answers "Unknown skill" and the model follows the server instructions instead (skills ship as files, Phase 32) |
| opencode: tools, prompt, approval path | same steps; verify the config format first | DEFERRED to Phase 32 (opencode did not start) |

## Gaps and workarounds

| Gap in SDK 2.3.0 | Workaround used here |
|---|---|
| No Tasks runtime. `mcp_types` has task models; the server has no `tasks/*` handlers and no task store. | Long tools return `job_id`; `job_status` and `job_cancel`; the job is an `asyncio` task. |
| No Skills extension. The `mcp` and `mcp_types` packages contain no skills code. | Install skills as files. The prompt and the instructions name the skill. |
| `MCPServer` has no public hook for `resources/subscribe` (handshake-era clients). | Register handlers on the private `mcp._lowlevel_server`, keep the subscribed sessions (keyed on the private `session._connection`), call `send_resource_updated`. |
| The two eras need two notifications. `ctx.notify_resource_updated` reaches `listen` streams only. | Send both from one helper. |
| `ctx.elicit()` sends a server-to-client request, which 2026-07-28 does not have (from the source and docstrings; not executed). | Always ask through `Annotated[..., Resolve(fn)]`, which covers both eras. The resolver decides whether to ask. |
| A resolver that asks a client without the capability raises a protocol error (from the source). | The resolver returns `None` for such clients; the tool then runs the two-step path. |
| No structured error type. `ToolError` yields a prefixed text. | Return `CallToolResult(is_error=True)` with `{code, message, hint}`, and declare the return as `Annotated[CallToolResult, Model]`. Neither side validates an error against the output schema. |
| Argument validation errors are SDK text without a `code`. | None. Accept it, or add a middleware that rewrites them (not tried). |
| `_meta.ui.visibility=["app"]` is only a hint; every client receives the tool. | A server middleware removes `plan_decide` from `tools/list`, and the tool refuses the call, unless the client declares MCP Apps (`--app-tools auto`). |
| On 2025-11-25 the server's `extensions` capability is dropped: that wire schema has no such field. Client extensions still reach the server. | Do not depend on the client seeing it; tool `_meta.ui` is sent on both eras. |
| `run("streamable-http")` has no CORS option. | Wrap `streamable_http_app()` in Starlette's `CORSMiddleware` and run uvicorn. |
| `MCPServer.middleware` is documented as provisional. | Pin the SDK to a minor version and cover the middleware with contract tests. |
| Prompt translation has no protocol support. | Register title, description and text in the language chosen at start. Works. |

Two points concern our design rather than the SDK:

- `confirm_token` is in the `plan_preview` result, so the model sees it. It stops a model from
  skipping the preview, but it cannot prove that a user used the view. Any client that declares
  MCP Apps but ignores `visibility` would let its model call `plan_decide`.
- A server started by a runtime inherits that runtime's environment. The core must not read
  model keys from the environment (DEP-05).

## Unverified assumptions

- A host that declares MCP Apps honours `visibility`. No Apps host was run here (POC-5).
- Claude Code in interactive mode declares the same capabilities as in headless mode.
- `pydantic-ai` can be installed with `mcp` 2.3.0 (POC-4).
- The opencode configuration format in `runtime-configs/opencode.json`.
- The daemon relay of Phase 31 keeps startup under 1.5 s: the relay adds imports of its own on
  top of the SDK's 0.9 s.
- Windows behaviour of stdio and of the startup time.

## Proposed ADR update

Text to add to ADR-02:

> **Phase 0 outcome (POC-2, 2026-11-28):** Go with workarounds, provisional until the Claude Code
> and opencode checks at G0. `mcp` 2.3.0 covers tools with output schemas, resources and
> subscription, translated prompts, form elicitation and MCP Apps, for 2026-07-28 and 2025-11-25
> clients, including SDK 1.28. It has no Tasks runtime and no Skills extension: telcontar keeps
> job tools and file-installed skills. Telcontar asks for approval through `Resolve(...)`, keeps
> its own `resources/subscribe` handler for older clients (private SDK API, covered by contract
> tests), returns errors as `CallToolResult(is_error=True)`, and filters app-only tools in the
> server. The SDK is pinned to a minor version. Importing the SDK costs about 0.9 s on the CI-class
> host, so the 1.5 s startup budget leaves little room.

## Items to amend (Phases 29-38)

Proposals only; AC11 and gate G0 decide.

- Spec [MCP surface](../specs/mcp-surface.md#rules-for-every-tool): add the codes this server
  needed (`plan_not_found`, `job_not_found`, `plan_already_applied`) or map them to listed codes.
  State that argument validation errors carry no code.
- AF3: add a startup budget test; import nothing heavy before the first response; measure the
  worst run, not only the median.
- AF4 and AF6: notify both subscription eras; test the private subscribe hook on every SDK bump.
- AF5: no change in scope. Claude Code already declares the Tasks extension in some requests, so
  the `task_capable` switch is worth keeping.
- AG3: ask through `Resolve(...)`; treat a client `cancel` (headless runtimes) as pending; decide
  whether headless runs may use the two-step path when the client declares elicitation.
- AJ5 and AJ6: give the view its own decision token, sent in the result `_meta` and not in the
  structured content; keep the server-side filter for app-only tools.

## Reproduce

From the repository root:

```bash
git checkout g0-spikes
S=spikes/mcp-sdk-v2
uv sync --project $S
uv sync --project $S/client-v1
$S/.venv/bin/python $S/drive_v2.py
$S/client-v1/.venv/bin/python $S/drive_v1.py
$S/.venv/bin/python $S/measure_startup.py
```

The spike lives only at the tag `g0-spikes` (the product suite replaced it, see above). Results are
written to `spikes/mcp-sdk-v2/.cache/` (not committed). The smoke command is in the spike's README
at the tag.
