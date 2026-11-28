# POC-2 — MCP Python SDK v2

Throwaway spike (roadmap AC5). Report: `docs/developer/v2/poc/mcp-sdk-v2.md`. Nothing here reads or
changes user files: plans are simulated on synthetic fixtures.

| File | Role |
|---|---|
| `server.py` | `build_server(lang, view_html, trace_path, app_tools)` |
| `planlib.py`, `strings.py` | plan derivation; en / fr / de texts |
| `make_fixtures.py` | regenerates `fixtures/plan.json` and `fixtures/status.json` |
| `drive_v2.py`, `drive_v1.py` | SDK v2 client; SDK 1.x client (`client-v1/`) |
| `measure_startup.py` | spawn to first response, 20 runs |
| `runtime-configs/` | Claude Code and opencode configuration templates |

## Run

From the repository root:

```bash
S=spikes/mcp-sdk-v2
uv sync --project $S
uv sync --project $S/client-v1
$S/.venv/bin/python $S/drive_v2.py
$S/client-v1/.venv/bin/python $S/drive_v1.py     # needs $S/.venv for the server
$S/.venv/bin/python $S/measure_startup.py
```

## Start the server

```bash
uv run --project spikes/mcp-sdk-v2 python spikes/mcp-sdk-v2/server.py            # stdio
uv run --project spikes/mcp-sdk-v2 python spikes/mcp-sdk-v2/server.py \
  --transport http --port 8765 --app-tools always --view-html path/to/view.html
```

| Flag | Meaning |
|---|---|
| `--transport stdio\|http` | default `stdio`; HTTP is `http://127.0.0.1:<port>/mcp`, CORS for localhost |
| `--port` | HTTP port, default 8765 |
| `--lang en\|fr\|de` | prompts and instructions |
| `--view-html` | HTML served as `ui://tct/plan` (or `TCT_POC_VIEW_HTML`); read at startup |
| `--trace` | JSONL trace: client, protocol, method, elicitation path, env var **names** only |
| `--app-tools auto\|always\|never` | who sees `plan_decide`; `auto` = clients declaring MCP Apps |

Tools: `kb_status`, `kb_scan`, `job_status`, `job_cancel`, `plan_create`, `plan_add_ops`,
`plan_preview`, `plan_apply`, `plan_decide`. Resources: `tct://kb/status` (subscribable),
`ui://tct/plan`. Prompt: `check`. Preloaded plan: `plan-sirh-001`. State is in memory: restart the
server to apply that plan again.

## Maintainer runbook (gate G0)

Replace `/ABS/PATH` in the files of `runtime-configs/`.

### Claude Code (interactive)

1. Copy `runtime-configs/claude-code.mcp.json` to `.mcp.json` in an empty folder. Start `claude`
   there and approve the server. `/mcp` must show `tct-poc` as connected.
2. Type `/` and search `tct-poc`. Record what the menu shows for the `check` prompt: the French
   title "Bilan de santé", or only the id. **Go criterion.**
3. Run the prompt. The message must contain the status JSON and name `tct-check`.
4. Ask: "Call plan_preview then plan_apply for plan-sirh-001." A form with `Approve` and `Note`
   must appear. **Go criterion.** Decline: the result says the plan stays pending.
5. Ask again and accept with `Approve` ticked: `approved_by` is `elicitation`.
6. Ask for a scan and let it poll `job_status`.
7. Check whether `@` offers `tct://kb/status`.
8. Read the trace file: protocol version, capabilities, elicitation path.

### opencode

1. Merge `runtime-configs/opencode.json` into the `opencode.json` of an empty folder (the format
   was not checked here: opencode is not installed).
2. Repeat steps 2 to 7. Without an elicitation form, `plan_apply` must answer `approval_required`
   and then succeed with the `confirm_token` from the preview.
3. Read the trace file.

Write each result in the "Maintainer checks" table of the report.

## Automated smoke (not a substitute for the manual check)

Run from an empty folder, with `mcp.json` naming this server only:

```bash
claude -p "<ask for kb_status, plan_preview, plan_apply on plan-sirh-001, once each>" \
  --mcp-config mcp.json --strict-mcp-config --tools "" \
  --allowedTools mcp__tct-poc__kb_status mcp__tct-poc__plan_preview mcp__tct-poc__plan_apply \
  --no-session-persistence --output-format json < /dev/null
```
