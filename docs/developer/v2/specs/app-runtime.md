# Spec — Local app and embedded runtime

Covers APP-01–06, Q-15, Q-16, Q-25, specification 7.2 (pre-framing of the embedded agent),
ADR-15. Implemented in Phases 35–36 (MCP Apps infrastructure and review views) and 37 (app
shell, remaining screens, embedded runtime, wizard).

## The app is a minimal console

It shows state, gets proposals validated, and leaves reasoning to the client runtime (existing or
embedded). Its views are written once and are also the MCP Apps.

## Seven screens (APP-01)

| # | Screen | Also an MCP App | Phase |
|---|---|---|---|
| 1 | Known bases and initialisation | — | 37 |
| 2 | Status dashboard: git-like status, reliability map, suggestions | `ui://tct/dashboard` | 37 |
| 3 | Policy approval (structure, criteria, naming), then review of deviations and of a plan sample | `ui://tct/plan` | 35 |
| 4 | Taxonomy editor | `ui://tct/taxonomy` | 35 |
| 5 | Batch review (capitalisation, bundles, ventilation) | `ui://tct/review`, `ui://tct/bundle` | 35–36 |
| 6 | Journal and undo | — (undo is user-only, app or CLI) | 37 |
| 7 | Settings: model, profile editing, routing, egress policy, language | — | 37 |

Plus the subgraph view (`ui://tct/subgraph`, Phase 37), opened from dialogue answers.

Requirements: state first (no action without the starting state and the resulting plan, APP-03);
provenance visible on every field (APP-04); cost and duration announced before any bulk action
(APP-05).

## Shared views (APP-02)

- Each view is a self-contained single HTML page (MCP Apps requirement), built from one source.
- An adapter selects the transport: inside an MCP Apps host, the `@modelcontextprotocol/ext-apps`
  bridge (tool calls go through the host); in the local app, `fetch` to the daemon's HTTP API with
  the session token.
- A decision taken in either place is recorded by the daemon; the agent sees it on its next call.

*Implemented in Phase 35 (AJ5 and AJ6): the infrastructure and four views, on three pages: plan
review (the changes, the checks, the trees before and after; approve, amend, reject), policy
approval (on the plan page), the taxonomy editor and the batch review of a placement run. See
[MCP surface](mcp-surface.md#mcp-apps). On the plan and review pages a list only holds a
choice and a button sends it, so a keyboard user passing through the options sends nothing. On the local page every act counts as the user's (an
accepted risk, see the [security model](../../security-model.md), section 8). The check of the
views in Claude Desktop is left to gate G4.*

- **Sources** are in `views/`, one folder per view with an `index.html`; `views/shared/` holds the
  adapter, the data hook, the tree and the strings. `npm --prefix views run build` writes one self-contained page
  per view to `telcontar/web/views/`, which is committed (see
  [Contributing](../../contributing.md#views)).
- **Adapter** (`views/shared/adapter.js`): a page with `?t=` in its URL uses the local transport,
  else the MCP Apps bridge. Both give the same envelope `{view, id, kb, lang, data}`.
- **Core** (`telcontar.core.views`): `VIEWS` names, per view, the command that loads its data and
  the only actions, with their arguments, that it may call. See
  [MCP surface](mcp-surface.md#mcp-apps) and
  [Daemon and CLI](daemon-cli.md#local-view-server).
- **Strings:** `views/shared/strings/<area>.<lang>.json` (`en`, `fr`, `de`);
  `tests/web/test_catalogues.py` fails on a missing key.

## View toolchain (Q-16)

Decided in principle: a JavaScript build chain is acceptable, Node a priori. Phase 0 POC-5 builds
the plan-review view twice — (a) Vite + Preact or Svelte, single-file bundle; (b) no-build htmx +
Alpine.js — and records the choice. Constraints either way:

- the built bundles are committed or built in CI and shipped inside the wheel (no Node at run time);
- `uv` stays the only tool a Python contributor needs to run tests; JS tests run in a separate CI
  job and a `make views` (or `uv run tct-dev views`) target;
- libraries: Cytoscape.js or Sigma.js (graph), d3-hierarchy (base map).

As built (Phase 35): Preact and Vite with `vite-plugin-singlefile`, component tests with Vitest,
the built pages committed, and a CI job `views.yml`; there is no `make views` target. No graph or
map library is used yet.

## Hosting

- Served by the daemon on `127.0.0.1` (lazy start, random port, token, `Origin` check).
- `tct app` opens the default browser, or a native window via pywebview where installed (Windows
  build), reusing the 1.x pywebview approach.

The server exists since Phase 35 ([Daemon and CLI](daemon-cli.md#local-view-server)); `tct app`
does not yet.

## Languages (APP-06, Q-25)

English, French, German for UI, prompts, messages and generated outputs. English by default; the
language is chosen at first start (`tct setup` or the app's first screen); changed in settings;
`kb.toml lang` pins it per base. UI strings in one catalogue per language (JSON for views, gettext
`.po` or a dict module for Python); a CI check fails on a missing key.

## Embedded runtime (ADR-05, ADR-15)

**Role.** The second path to an LLM, for contexts without an existing runtime: bulk analysis, the
ventilation LLM stage, right-click actions, scheduled tasks. Full dialogue in the app is decided
after 2.0 feedback.

**Design.**

- Pydantic AI agent running inside the daemon, connected to the telcontar MCP facade through its
  MCP client (in-process transport where available, else `tct mcp` over stdio). Tools, resources,
  prompts and elicitation as for any client; skills through `pydantic-ai-skills`.
- Restricted to the telcontar server: no shell, no file tools.
- Provider and model in settings; key in the OS keyring (DEP-05). Supported providers: any
  OpenAI-compatible endpoint (Azure OpenAI with `api_version`, Mammouth, a local Ollama), and the
  providers Pydantic AI supports natively. The 1.x `reasoning_effort` compatibility retry is ported
  (inventory: keep).
- Drives the same skills as other runtimes (one source of truth for procedures).
- Cost estimate before every run; the run is a daemon job with a report.

**Watch.** fast-agent (Apache 2.0) is the alternative if Pydantic AI's MCP client lags (it is the
most complete on MCP — elicitation, skills, MCP Apps — but 0.x and a small team).

**Effort reference.** 2–4 weeks for a v1 in the specification's estimate; the roadmap splits it
across Phase 28 (POC-4) and Phase 37.

## Acceptance criteria

1. Each shared view renders in the local app and in an MCP Apps test host (ext-apps example host)
   with the same component tests passing in both adapters.
2. Embedded runtime, with a fake provider, completes the ventilation journey headless
   (`tct ventilate`) on a synthetic corpus, with a cost report.
3. Switching language changes UI, prompts and server instructions; no missing key in the three
   catalogues.
4. The HTTP server refuses requests without the token and with a foreign `Origin`.

## G0 amendments (2026-12-05)

- Skills load through the core deferred capability of Pydantic AI, not through
  `pydantic-ai-skills` (D-05). Revisit if that package starts on Windows.
- Both Chat Completions (default) and the Responses API are available, chosen per provider.
- The runtime keeps one keyring entry per provider, own to 2.x. The 1.x entry is read once to
  migrate and never modified. Entry names (service `telcontar.provider.<provider_id>`, username
  `api_key`) are in [Safety & policy](safety-policy.md#secrets-dep-05).
- View toolchain: "committed or built in CI" becomes "committed and checked in CI".
