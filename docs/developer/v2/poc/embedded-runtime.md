# POC-4 — Embedded runtime on Pydantic AI

!!! warning "Outcome: Go with workarounds — provisional"
    Pydantic AI drives the POC-2 server: tools, prompts, resources and elicitation work, the
    `reasoning_effort` retry is ported, the added weight is under 60 MB, and the model is offered
    no shell or file tool. All of this ran against a local stub, not a real model. A real provider
    and the Windows keyring are pending the maintainer check at gate G0.

## Question

Can the embedded runtime be built on Pydantic AI (ADR-15): telcontar's MCP facade through the
framework's MCP client, a key from the OS keyring, an OpenAI-compatible provider, streaming, a
skill, and nothing else the model can reach?

## Protocol as run and deviations

The agent ([`spikes/embedded-runtime/runtime.py`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/embedded-runtime/runtime.py);
tag `g0-spikes`, the folder was removed from `develop` in Phase 37) connects to the
[POC-2](mcp-sdk-v2.md) server, used unchanged, through `MCPToolset`. It loads a skill, then does
status, plan, preview and apply. The server only simulates plans.

| Script | Role |
|---|---|
| `scripted_checks.py` | 110 checks with Pydantic AI's `FunctionModel` / `TestModel` and the stub |
| `stub_llm.py` | local OpenAI-compatible endpoint: streaming, scripted tool calls, HTTP 400s |
| `stream_run.py` | the two-step skill with tokens on stdout |
| `measure_weight.py` | installed size added, and resolution for other platforms |

Deviations from the [protocol](../specs/poc-plan.md#poc-4-embedded-runtime-pydantic-ai):

- **No real model.** No LLM key is available here. The stub walks a fixed script, so whether a
  model follows the skill well was not measured.
- **No local endpoint.** Ollama is not installed here.
- **Throwaway keyring.** `keyrings.alt` in a temporary `XDG_DATA_HOME`, not an OS keyring.
- fast-agent was **not** evaluated: no go criterion failed.

## Environment and pinned versions

| Item | Version |
|---|---|
| `pydantic-ai-slim[openai,mcp]` | 2.77.0 (released 2026-11-28) |
| `pydantic-ai-skills` / `pydantic-ai-harness` | 2.1.3 / 0.77.0 |
| `fastmcp-slim` (pulled by the `mcp` extra; it is the MCP client) | 4.2.6 |
| `mcp` | 2.3.0, same pin as POC-2 |
| `openai` / `keyring` / `keyrings.alt` | 3.60.0 / 25.7.0 / 5.0.2 |
| Python / OS | 3.13.15 and 3.12.14, Linux x86_64 container, 2 vCPU |

**Co-installation with `mcp` 2.3.0 works.** `fastmcp-slim` requires `mcp>=2.3.0,<3`.

Resolution with wheels only (`uv pip compile`, nothing installed or run) succeeds for Windows x64
and Linux x64, on Python 3.12 and 3.13.

Not measured: Windows at run time, a real model, Ollama, an OS keyring, network traffic of the
libraries, token usage or cost, the weight inside the PyInstaller build.

## Results vs go criteria

| Criterion | Threshold | Measured | Verdict |
|---|---|---|---|
| Tools, prompts, resources and elicitation work | all four | over stdio on 2026-07-28 and 2025-11-25; tools and elicitation also in-process | PASS |
| The `reasoning_effort` retry can be ported | ported | wrapper model, streamed and not, OpenAI and Azure clients, stub only | PASS (stub) |
| Dependency weight added to the install | < 60 MB | 46.4 MB, or 56.6 MB with `pydantic-ai-skills` (Linux x64) | PASS |
| No shell or file tool reachable | none | 8 server tools and `load_capability` only; 6 invented calls rejected | PASS |
| Key from the OS keyring | OS keyring | Windows laptop: `keystore.py check` reports `ChainerBackend` and `present`; `scripted_checks.py` 108/108 | PASS (maintainer, G0 acceptance book, 2026-12-02/05) |
| One OpenAI-compatible provider | real provider | `stream_run.py` against a real endpoint: tool calls, `plan_apply` with `approved_by: elicitation`; the book did not record the provider and model | PASS (maintainer, G0 acceptance book, 2026-12-02/05) |
| Local endpoint (optional) | if available | not run | NOT RUN (optional) |
| Tokens streamed to stdout | streamed | text arrives in several chunks from the stub | PASS (stub) |
| A real model follows the two-step skill | — | no model | NOT MEASURED — no key |

All 110 scripted checks pass on Python 3.13.15 and 3.12.14.

### What was verified

- **Tools.** `tools/list` gives the eight model-visible tools. `plan_decide` stays hidden: the
  client declares no MCP Apps. When the server is forced to list it, Pydantic AI still keeps it
  from the model.
- **Prompts and resources.** The French prompt title, `get_prompt` with an argument, the status
  resource and the `ui://` view with its MIME type.
- **Subscription.** `client.listen` on 2026-07-28; `resources/subscribe` on 2025-11-25.
- **Elicitation.** Accept applies the plan. Decline, cancel and `approve=false` leave it pending,
  even when the call carries `confirm_token`.
- **Errors.** The server's `{code, message, hint}` reaches the model.
- **Skill.** The model sees the name and description, calls `load_capability`, and the
  `SKILL.md` body arrives on the wire.
- **Isolation.** The server process receives `HOME`, `PATH`, `SHELL`, `TERM`, `TCT_HOME` and
  `LC_CTYPE`. Key and token variables set in the parent do not reach it.
- **User folders.** `~/.telcontar`, `~/.local/share/python_keyring` and the telcontar and FastMCP
  folders are unchanged by the checks.
- **Connect time.** 1.0 to 1.2 s to spawn the server and open the session (shared host; a few
  runs, not a benchmark).

"No shell or file tool" holds **by configuration, not by absence of code**. The installed
packages contain shell, file and web capabilities. The agent must be built with an explicit list
and a test on the exact tool set.

### `reasoning_effort` retry

The 1.x ladder (`host/llm.py`) is a `WrapperModel` of under 80 lines: a 400 about
`reasoning_effort` that mentions tools retries with `"none"`, otherwise without the parameter; the
downgrade is sticky. Not ported: the compatibility log line and the config reload.

Pydantic AI 2.77.0 adds a trap. For `gpt-5.6` and `gpt-6.1-sol` it raises **before sending
anything** when tools come with reasoning on, so the ladder never sees a 400. The spike switches
that check off with `profile={"openai_chat_function_tools_require_reasoning_off": False}`. With it
off, `gpt-5.4`, `gpt-5.6` and `gpt-6.1-sol` reach `"none"` against a stub that refuses like a
reasoning-by-default model. What real endpoints answer is not measured.

### Dependency weight

Sum of installed file sizes in `site-packages`, without bytecode. MB = 1,000,000 bytes.

| Baseline | Size | + Pydantic AI | + Pydantic AI and `pydantic-ai-skills` |
|---|---|---|---|
| Minimal 2.x core (`mcp`, Pydantic, Typer, Rich, keyring) | 38.1 MB | +46.4 MB, 24 packages | +56.6 MB, 27 packages |
| Today's runtime dependencies, with `mcp` 2.3.0 | 352.6 MB | +34.2 MB, 17 packages | +41.4 MB, 19 packages |

Largest additions over the minimal core: `pydantic-ai-slim` 11.9 MB, `openai` 9.8 MB,
`pydantic-ai-harness` 7.0 MB, `beartype` 5.5 MB, `tiktoken` 3.8 MB, `fastmcp-slim` 3.6 MB,
`regex` 3.1 MB, `pyyaml` 3.0 MB.

`pydantic-ai-skills` costs 10.2 MB and leaves 3.4 MB of margin. It is not needed for local skills:
`Capability(defer_loading=True)` from `pydantic-ai-slim` loads the same `SKILL.md` and adds no
other tool. It does need a few lines to read the front matter.

## Maintainer checks

Commands are in [`spikes/embedded-runtime/README.md`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/embedded-runtime/README.md)
(tag `g0-spikes`).

*Where the spike's checks live now (Phase 37, AL7).* The stub provider and the fake provider are
`tests/support/fake_llm.py` (ported from the stub in AL3a). `scripted_checks.py` is covered by
`tests/agent/`: the `reasoning_effort` ladder in `test_model.py`, the declined approval and URL
forms in `test_chat.py`, and `test_runtime.py` (the runtime never approves a plan). Two checks had no
product test and are ported to `test_runtime.py::test_an_invented_tool_and_refused_calls_reach_the_model_and_the_run_goes_on`:
a tool name the model invents is not offered and never reaches the server (the model gets "Unknown
tool name"), and refused calls (`job_status` on an unknown job: `job_not_found`) reach the model
without ending the run (`tool_error_behavior="failed"`). `keystore.py` is covered by
`tests/core/test_safety_keystore.py` and `tests/contract/test_migrate_key.py`. The HTTP transport
runs were not carried over (the MCP facade is stdio); `measure_weight.py` and `stream_run.py` were
manual measures, and their numbers stay in this report.

**Warning:** telcontar 1.x keeps its key in the same entry (service `telcontar`, key
`llm_api_key`). Run `keystore.py check` first. `set` and `delete` refuse an existing key without
`--force`.

| Check | How | Status |
|---|---|---|
| Windows keyring: backend name, key read back | `keystore.py check`, then a real run | PASS (maintainer, G0 acceptance book, 2026-12-02/05): the real run set and deleted its own key |
| Scripted checks on Windows | `scripted_checks.py` | PASS on a runner: 108/108, the `pydantic-ai-skills` checks skipped (run [46390979571](https://github.com/reboulip/telcontar/actions/runs/46390979571)); keyring checked on the maintainer's desktop (G0 book) |
| Real provider (Mammouth or Azure): skill run, streaming, approval | `stream_run.py --base-url ... --model ...` | PASS (maintainer, G0 acceptance book, 2026-12-02/05); `reasoning_effort downgrades: []` |
| Real `reasoning_effort` refusal is recognised | same, with `--reasoning-effort low` on a model that refuses it | NOT OBSERVED: the real endpoint refused nothing (no downgrade); the stub still covers the ladder |
| Local endpoint (optional) | `stream_run.py --base-url http://localhost:11434/v1 ...` | NOT RUN (optional) |

## Gaps and workarounds

| Gap | Workaround used here |
|---|---|
| No `reasoning_effort` retry in Pydantic AI. | `WrapperModel` around `request` and `request_stream`. |
| Client-side refusal of tools with reasoning for some model names. | Profile override above. |
| `MCPToolset` defaults to `tool_error_behavior='retry'`: repeated server errors abort the run (`UnexpectedModelBehavior`). A refused plan would count. | `tool_error_behavior='failed'`. |
| **Without an elicitation handler, the server falls back to two steps, and the caller approves with a `confirm_token` the model can read.** (POC result. Settled in Phase 32: the real server never approves on the token alone, it answers `approval_required`.) | The runtime must always register a handler; a headless one declines. With a handler, the token alone is refused. |
| The client declares URL elicitation as well as form, to the same handler. | None here. The runtime must refuse URL requests (not executed). |
| `include_instructions` is off by default. | Set it to `True`. |
| `pydantic-ai-skills` defaults (`resources=True`, `scripts=True`) add `read_skill_resource` and `run_skill_script` when a skill ships files. Verified. | Pass both as `False`, or use the core `Capability`. |
| `pydantic-ai-skills` 2.1.3 does not start on Windows: it builds a `LocalWorkspaceBackend`, which raises `NotImplementedError` outside POSIX (found on a Windows runner, 2026-11-30). | Use the core `Capability(defer_loading=True)`. The spike now does so on Windows. |
| `MCPToolset` has no subscription method and no protocol `mode` option. | Use `toolset.client` (FastMCP); pass a prebuilt `Client` for `mode="legacy"`. |
| The stdio transport defaults to `keep_alive=True` and the session start to 5 s (from the source). | `keep_alive=False`, `init_timeout=30`. |
| Providers read the key and URL from the environment when not given (from the source). | Always pass both; refuse an empty key (DEP-05). |
| Pydantic AI prints a start banner that advertises Logfire (observed). | `PYDANTIC_AI_NO_BANNER=1`, or `pydantic_ai.BANNER_ENABLED = False`. |
| Approval from a script without a terminal. | `stream_run.py` declines when a real endpoint is used. |

## Unverified assumptions

- Real OpenAI, Azure and Mammouth 400 messages contain `reasoning_effort`, as the 1.x ladder
  expects.
- Chat Completions stays enough. The library says some newer models take tools with reasoning only
  on the Responses API, which was not tried.
- The library reports `gpt-5`, telcontar's default model, as retiring on 2026-12-11. Not checked
  with the provider.
- `tiktoken`, `genai-prices` and the other libraries make no network call in this use.
- `keyring` works inside the daemon on Windows, and in a PyInstaller build with these packages.
- A running daemon can host the server in-process as the POC-2 server was hosted here.
- Ollama and other local servers accept the streamed tool calls as the client builds them.

## Proposed ADR update

Text to add to ADR-15:

> **Phase 0 outcome (POC-4, 2026-11-29):** Go with workarounds, provisional until the real
> provider and Windows keyring checks at G0. `pydantic-ai-slim[openai,mcp]` 2.77.0 installs with
> `mcp` 2.3.0 (its MCP client is `fastmcp-slim`) and covers tools, prompts, resources,
> subscription, form elicitation, streaming and deferred skills, at about 46 MB added to a minimal
> core. telcontar ports the `reasoning_effort` retry as a wrapper model and turns off the
> library's client-side reasoning check. Skills use the core `Capability(defer_loading=True)`, not
> `pydantic-ai-skills`. The embedded runtime always registers an elicitation handler (a headless
> one declines, so the plan waits for the user), is built from an explicit list of capabilities
> with a test on the exact tool set, and receives its key and endpoint from telcontar, never from
> the environment. `pydantic-ai-slim`, `fastmcp-slim` and `mcp` are pinned together. fast-agent
> was not evaluated.

## Items to amend (Phases 29-38)

Proposals only; AC11 and gate G0 decide.

- AL3: add the points of the ADR text: handler always registered, URL elicitation refused,
  `tool_error_behavior='failed'`, instructions on, exact-tool-set test, version pins with contract
  tests on each bump. Decide on the Responses API.
- AL3 and AL5: decide whether 2.x reuses the 1.x keyring entry, and whether there is one entry per
  provider.
- AG3: the two-step `confirm_token` path lets a client without elicitation approve by itself.
  Settled in Phase 32 (AG3): no client may. Without a form, `plan_apply` answers
  `approval_required`, and the user approves with `tct plan approve`.
- Spec [app and embedded runtime](../specs/app-runtime.md): replace "skills through
  `pydantic-ai-skills`" with the core deferred capability.
- AL6: the fake provider of the acceptance test can start from this stub. Done: `tests/support/fake_llm.py`
  is ported from it, and the Phase 37 acceptance uses it.
- AM3: check that the Windows build collects `pydantic_ai` and `fastmcp` (not tried).

## Reproduce

From the repository root:

```bash
git checkout g0-spikes
S=spikes/embedded-runtime
uv sync --project spikes/mcp-sdk-v2
uv sync --project $S
$S/.venv/bin/python $S/scripted_checks.py
$S/.venv/bin/python $S/stream_run.py
$S/.venv/bin/python $S/measure_weight.py
```

The spike lives only at the tag `g0-spikes` (the product suite replaced it, see above). Results are
written to `spikes/embedded-runtime/.cache/` (not committed).
