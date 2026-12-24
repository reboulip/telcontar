# POC-5 — View toolchain

!!! warning "Outcome: Go with workarounds — provisional"
    Use **Vite + Preact**, one single-file HTML page per view. Both variants render and take a
    decision in the ext-apps basic host and as a local page. No real MCP Apps client was run: that
    check is pending the maintainer at gate G0. The reference host does not declare MCP Apps to
    the server, which changes how app-only tools must be protected.

## Question

Which toolchain builds the shared views, and where do they live in the repository (Q-16,
[app and runtime spec](../specs/app-runtime.md))?

## Protocol as run and deviations

The plan-review view was built twice in
[`spikes/view-toolchain/`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/view-toolchain) (tag `g0-spikes`; the folder was removed from `develop` in Phase 35):

- (a) Vite + Preact, single-file output, component tests with vitest;
- (b) htmx + Alpine.js, no build tool; a Python script inlines the libraries into one page.

Both have the same screen: summary, checks, operations with an include box, before and after
trees, drag and drop of a file onto a folder, approve and reject. Both use one adapter
(`shared/adapter.js`: `loadPlan`, `onPlan`, `decide`) over the ext-apps bridge or over HTTP.

Each was rendered by `render_check.py` (Playwright, system Chromium):

- as a local page, served by `serve_local.py`, a stand-in for the daemon HTTP API;
- inside the ext-apps basic host (v2.1.0), connected to the [POC-2](mcp-sdk-v2.md) server.

Deviations from the [protocol](../specs/poc-plan.md#poc-5-view-toolchain):

- The Svelte variant was not built.
- The basic host was built outside its npm workspace, from the example's own `package.json`.
- The server ran with `--app-tools always` (see Gaps).
- The strings are in English only; no catalogue was tried.

## Environment and pinned versions

| Item | Version |
|---|---|
| Node / npm | 22.23.3 / 10.9.9 |
| Vite / vite-plugin-singlefile / vitest | 8.3.8 / 2.3.4 / 5.1.0 |
| Preact / testing-library / happy-dom | 11.2.0 / 3.2.6 / 21.0.4 |
| `@modelcontextprotocol/ext-apps` / client / core / zod | 2.1.0 / 2.0.0 / 2.0.0 / 4.6.5 |
| htmx / `@alpinejs/csp` | 2.0.11 / 3.17.5 |
| ext-apps basic host | tag v2.1.0, commit `ea3e9d0e` |
| Host dependencies as installed (the example has no lock file) | client 2.0.0, express 5.3.0, vite 6.4.6, react 19.3.1, zod 4.6.7 |
| Server | POC-2, `mcp` 2.3.0 |
| Playwright / Chromium | 1.65.1 / 154.0.8037.57 |
| Python / OS | 3.13.15, Linux container, 2 vCPU, 3.7 GB, shared with other work |

Not measured: Windows, WebView2 or pywebview, Firefox, Safari, a CI runner, dark mode, a plan
with more than six operations, hot reload.

## Results vs go criteria

The plan sets no thresholds. It asks for a decision on five points.

### Rendering

| Criterion | Threshold | Measured | Verdict |
|---|---|---|---|
| (a) as a local page | renders, drag and drop, decision recorded | all, server state `approved`, `op-3` excluded | PASS |
| (a) in the ext-apps basic host | same | all, server trace shows `plan_decide` | PASS |
| (b) as a local page | same | all | PASS |
| (b) in the ext-apps basic host | same | all, server trace shows `plan_decide` | PASS |
| Local server refuses a missing or wrong token, a foreign `Origin` or `Host` | 403 | 403 in all cases; wrong confirm token 409 | PASS |
| Local page under a policy without `eval` and without external origins | no violation, no request elsewhere | none, for both variants | PASS |
| Component tests in both adapters, for (a) | pass | 3 of 3 (the same screen test once per adapter, plus the move logic) | PASS |
| A real MCP Apps client renders the view | renders and decides | Claude Desktop renders the view; the trace holds `decision` (`path: app`, `decision: approve`) | PASS (maintainer, G0 acceptance book, 2026-12-02/05) |

![Preact view in the ext-apps basic host](img/view-toolchain-preact-host.png)

![htmx and Alpine view as a local page](img/view-toolchain-htmx-alpine-local.png)

The other two screenshots are `img/view-toolchain-preact-local.png` and
`img/view-toolchain-htmx-alpine-host.png`.

### Decision points

| Point | (a) Vite + Preact | (b) htmx + Alpine |
|---|---|---|
| Page size, raw / gzip | 257 KB / 69 KB | 682 KB / 174 KB |
| Of which the MCP Apps SDK and zod | about 236 KB / 61 KB | 546 KB SDK file (self-contained, no tree shaking) |
| View code, non-blank lines (shared: about 140) | about 180 | about 230, plus a 64-line inline script |
| Build time | 1.0 to 1.8 s | 0.1 to 0.2 s; 0.3 s with download |
| Install | `npm ci` 6 to 9 s warm, 8 s cold; `node_modules` 119 MB | three files, hash-checked |
| Tests without a browser | yes, 2.2 to 2.8 s | none |
| Tests with a browser | Playwright from Python | Playwright from Python |
| Node needed | to change or test the sources | never |

With the SDK replaced by an empty class, the Preact view is 20.5 KB (8.8 KB gzip).

**Tree editor with drag and drop.** Both used the native HTML drag-and-drop events and the same
`moveFile` function (no library). The differences:

- In Preact, handlers are plain functions and components can be tested with a fake adapter.
- The Alpine CSP build restricts template expressions, so every computed value was moved into
  getters. The limits themselves were not probed.
- htmx adds nothing here. It speaks HTTP and HTML; a bridge call is neither. The view cancels
  the request in `htmx:confirm`, calls the adapter and passes HTML to `htmx.swap`.
- The no-build page needs the SDK's final `export` statement rewritten by a regular expression.
  That breaks silently on a change of the SDK's file layout (the script does stop with an error).

**CI cost.** One small Node job. The times above are from this container; a runner was not
measured.

**Python-only contributor.** With `node` removed from `PATH`, `build_inline.py` and the two
local-page browser checks passed, against an already built Preact page. The bridge adapter in a
browser needs the host, which needs Node.

## Chosen stack and layout

**Vite + Preact**, plain JavaScript, one self-contained HTML page per view. Reasons: the page is
less than half the size, both adapters are testable without a browser, and tree and batch editors
(Phases 35–37) are state-heavy. htmx would only be useful with server-rendered HTML, which an MCP
App cannot have.

```text
views/                        sources; Node only here; not in the wheel
  package.json  package-lock.json  .npmrc  vite.config.js
  shared/       adapter.js, tree.js, view.css, strings/{en,fr,de}.json
  plan/         index.html, main.jsx, PlanReview.jsx
  taxonomy/     (one folder per view)
  test/         component tests, each run with both adapters
telcontar/web/views/          built pages, committed: plan.html, taxonomy.html
tests/journeys/test_views.py  Playwright; skipped when no browser is available
```

- `ui://tct/<view>` and the local app both serve the file from `telcontar/web/views/`.
- The built pages are **committed**, so `uv build` and the Python tests need no Node. CI rebuilds
  them and fails on a difference. Two builds on this host gave identical bytes for both variants;
  identical output across operating systems is not verified.
- Single-file output takes one entry per build: the build loops over the views.

CI job sketch (not added to `ci.yml`, not executed):

```yaml
views:
  runs-on: ubuntu-latest
  defaults: { run: { working-directory: views } }
  steps:
    - uses: actions/checkout@v4
    - uses: actions/setup-node@v4
      with: { node-version: 22, cache: npm, cache-dependency-path: views/package-lock.json }
    - run: npm ci
    - run: npm test
    - run: npm run build
    - run: git diff --exit-code -- ../telcontar/web/views
```

## Maintainer checks

| Check | How | Status |
|---|---|---|
| A real MCP Apps client renders the view and records a decision | runbook in [`spikes/view-toolchain/README.md`](https://github.com/reboulip/telcontar/blob/g0-spikes/spikes/view-toolchain/README.md) | PASS (Claude Desktop, G0 acceptance book, 2026-12-02/05) |
| That client declares MCP Apps in its client capabilities | read the trace file of the same run | PASS: `claude-ai 0.1.0` declares `io.modelcontextprotocol/ui` (`text/html;profile=mcp-app`) on protocol 2025-11-25. It declares **no elicitation**. Claude Code speaks 2026-07-28 and declares elicitation and Tasks but no MCP Apps |

## Gaps and workarounds

| Gap | Workaround or consequence |
|---|---|
| The basic host connected with protocol 2025-11-25 and empty client capabilities. It does not declare MCP Apps. | POC-2's default (`--app-tools auto`) then refuses `plan_decide` (observed: `not_supported`). The runs used `always`. The core cannot rely on the declaration to protect app-only tools. |
| With `always`, the host leaves `plan_decide` out of its tool list (it honours `visibility`). | No model was involved: what a model-driven host does is not shown. |
| `plan_decide` can exclude operations but cannot change one. | Drag-and-drop edits are shown as pending, approval is disabled, and only a reset is possible. Phase 35 needs an operation to amend a plan. |
| The view receives `confirm_token` in the structured content, which a model also sees. | Unchanged from POC-2; a token in `_meta` was not tried. |
| npm 10.9.9 crashes (`reading 'edgesOut'`) on vitest's optional peers, with vitest 5.1.0 and 4.1.10. | `legacy-peer-deps=true` in `.npmrc`; real peers listed as direct dependencies. Peer conflicts are then no longer reported. |
| Zod probes for `eval` when the SDK loads; a policy without `eval` reports a violation. | One inline line before the bundle: `globalThis.__zod_globalConfig = { jitless: true }`. It relies on an internal name of Zod; cover it with the browser test. |
| The basic host answers 404 for `sandbox.html` when built under a dot folder. | Build it in `host/_build/` (ignored by git). |
| One 404 stays in the host console in one of the runs. | No page response had an error status; probably the favicon (not confirmed). |
| The basic host uses fixed ports 8080 and 8081, and listens on all interfaces. | Test use only. |
| Drag and drop has no keyboard equivalent. | Phase 35 must add one. |
| The local policy allows `'unsafe-inline'` scripts. | A script hash per built page is possible; not tried. |
| `ui://` content carries no `_meta.ui` (no policy requested). | The host applied its default policy, which allows `eval`; only the local run proves the page works without it. |

## Unverified assumptions

- Other hosts give the same bridge behaviour as the basic host, including automatic resizing.
- The page works when a host loads it as `srcdoc` (the basic host writes it into the frame).
- Native drag and drop works in the iframe sandboxes of desktop clients and by touch.
- A page of this size is accepted by every host; no limit was looked up.
- Large plans render fast enough without virtual scrolling.
- Committed bundles stay reviewable: about 260 KB per view enters the history at each change.

## Proposed ADR update

Text to add to ADR-15:

> **Phase 0 outcome (POC-5, 2026-11-29):** Go with workarounds, provisional until a real MCP Apps
> client is checked at G0. Views are built with Vite and Preact into one self-contained HTML page
> per view; htmx and Alpine without a build were rejected (page 2.7 times larger, htmx request
> bypassed, no component tests). Sources live in `views/`; built pages are committed under
> `telcontar/web/views/` and CI rebuilds and compares them, so Node is needed only to change or
> test the sources. One adapter serves the ext-apps bridge and the daemon HTTP API. The ext-apps
> reference host does not declare MCP Apps in its client capabilities, so app-only tools cannot be
> protected by that declaration alone.

## Items to amend (Phases 29-38)

Proposals only; AC11 and gate G0 decide.

- AJ5: adopt the layout above; add the CI staleness check and the Node job; serve the daemon page
  without `eval`; test every view in a browser under that policy.
- AJ5 and the [MCP surface spec](../specs/mcp-surface.md#mcp-apps): protect app-only tools with a
  per-view decision token (POC-2 proposal) and the `visibility` hint, not only with the client's
  declared capabilities. Decide what happens in hosts that declare nothing.
- AJ6: add a plan amendment operation for drag-and-drop edits, and a keyboard path.
- AL1: the en / fr / de catalogues live in `views/shared/strings/` and are inlined at build time.
- Spec [app and runtime](../specs/app-runtime.md#view-toolchain-q-16): "committed or built in CI"
  becomes "committed and checked in CI".

## Reproduce

From the repository root (Node 22, git, network, Chromium, free ports 8080 and 8081):

```bash
git checkout g0-spikes
V=spikes/view-toolchain
uv sync --project spikes/mcp-sdk-v2
uv sync --project $V
(cd $V/preact && npm ci && npm test && npm run build)
$V/.venv/bin/python $V/htmx-alpine/build_inline.py
$V/.venv/bin/python $V/host/fetch_host.py
$V/.venv/bin/python $V/render_check.py
```

The spike lives only at the tag `g0-spikes` (the code of Phase 35 replaced it). So does
`spikes/mcp-sdk-v2`, used above (removed from `develop` in Phase 37). Results are written
to `spikes/view-toolchain/.cache/render.json` (not committed).
