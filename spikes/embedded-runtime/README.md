# POC-4 — embedded runtime on Pydantic AI

Report: `docs/developer/v2/poc/embedded-runtime.md`. Throwaway code, never packaged.

A Pydantic AI agent drives the POC-2 server (`../mcp-sdk-v2`, used unchanged) through its MCP
client. The server only simulates plans: no file is changed.

| File | Role |
|---|---|
| `runtime.py` | agent, MCP toolset, model, `reasoning_effort` retry |
| `keystore.py` | model key in the OS keyring |
| `stub_llm.py` | local OpenAI-compatible stub (SSE), not a model |
| `scripted_checks.py` | all automated checks; writes `.cache/checks.json` |
| `stream_run.py` | the two-step skill with streamed output |
| `measure_weight.py` | installed size added; writes `.cache/weight.json` |
| `skills/tct-poc-plan/` | the skill |

## Run (repository root, no key, no network once installed)

```bash
S=spikes/embedded-runtime
uv sync --project spikes/mcp-sdk-v2
uv sync --project $S
$S/.venv/bin/python $S/scripted_checks.py
$S/.venv/bin/python $S/stream_run.py
$S/.venv/bin/python $S/measure_weight.py   # needs the package index; builds six venvs
```

Set `PYDANTIC_AI_NO_BANNER=1` to hide the Pydantic AI start banner.

## Maintainer checks (gate G0), Windows

Run from the repository root in PowerShell.

**Warning.** telcontar 1.x keeps its key in the same keyring entry (service `telcontar`, key
`llm_api_key`). Run `check` first. If it says `present`, do not run `set`: the stored key is used.

```powershell
uv sync --project spikes/mcp-sdk-v2
uv sync --project spikes/embedded-runtime
cd spikes/embedded-runtime
$py = ".venv\Scripts\python.exe"
& $py keystore.py check          # note the backend name it prints
& $py keystore.py set            # only if "absent"
& $py scripted_checks.py         # uses a throwaway keyring backend
# Real provider (Mammouth, or any OpenAI-compatible endpoint):
& $py stream_run.py --base-url <url> --model <model>
# Azure OpenAI:
& $py stream_run.py --base-url <azure endpoint> --api-version <version> --model <deployment>
# Add --reasoning-effort low to exercise the retry on a model that refuses it.
# Optional, local endpoint:
& $py stream_run.py --base-url http://localhost:11434/v1 --model <ollama model>
```

Expected: tokens appear as they arrive, an approval question is asked (`y` applies the simulated
plan), `plan_apply` shows `approved_by: elicitation`. With a real endpoint, `stream_run.py` sends
the prompt, the skill and the synthetic POC fixtures to that endpoint, nothing from your files.
Ollama may ignore the key, but one must still be stored: the runtime refuses an empty key.
