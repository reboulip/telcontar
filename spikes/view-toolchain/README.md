# POC-5 — View toolchain

Throwaway spike (roadmap AC8). Report: `docs/developer/v2/poc/view-toolchain.md`. The plan-review
view is built twice and rendered as a local page and inside the ext-apps basic host. It reads the
POC-2 fixture and server (`spikes/mcp-sdk-v2/`, not modified). Nothing here touches user files.

| Path | Role |
|---|---|
| `shared/` | `adapter.js` (bridge or HTTP), `tree.js` (move logic), `view.css` |
| `preact/` | Vite + Preact, single-file build, vitest component tests |
| `htmx-alpine/` | htmx + Alpine (CSP build); `build_inline.py` inlines the libraries, no Node |
| `serve_local.py` | local page and HTTP API: 127.0.0.1, random port, token, Host and Origin checks |
| `host/fetch_host.py` | fetches and builds the ext-apps basic host (tag v2.1.0) |
| `render_check.py` | Playwright: 2 variants x 2 places, drag and drop, approve, refusals |

## Run

From the repository root. Needs Node 22, git, network, Chromium (`CHROMIUM`, default
`/usr/bin/chromium`) and free ports 8080 and 8081.

```bash
V=spikes/view-toolchain
uv sync --project spikes/mcp-sdk-v2
uv sync --project $V
(cd $V/preact && npm ci && npm test && npm run build)
$V/.venv/bin/python $V/htmx-alpine/build_inline.py
$V/.venv/bin/python $V/host/fetch_host.py
$V/.venv/bin/python $V/render_check.py
```

Without Node (local pages only; the Preact bundle must already be built):

```bash
$V/.venv/bin/python $V/render_check.py --mode local
```

`--app-tools auto` shows the refusal described in the report: the basic host does not declare MCP
Apps, so the POC-2 server hides `plan_decide`.

Results go to `$V/.cache/render.json`; screenshots to `docs/developer/v2/poc/img/` (a run rewrites
them).

## Open one view by hand

```bash
$V/.venv/bin/python $V/serve_local.py $V/preact/dist/index.html     # prints the URL with token
```

## Maintainer check (gate G0): a real MCP Apps host

1. Build the Preact view (above).
2. Add the POC-2 server to a host that renders MCP Apps (for example Claude Desktop), with
   absolute paths: command `spikes/mcp-sdk-v2/.venv/bin/python`, arguments
   `spikes/mcp-sdk-v2/server.py --app-tools always --view-html <abs>/preact/dist/index.html
   --trace <abs>/trace.jsonl`. On Windows the interpreter is `.venv\Scripts\python.exe`.
3. Ask for `plan_preview` of `plan-sirh-001`. The view must appear.
4. Drag a file in the "After" tree, reset, untick one line, approve.
5. In the trace, note the `capabilities` of the `initialize`-era requests (does the host declare
   `io.modelcontextprotocol/ui`?) and the `decision` event.
