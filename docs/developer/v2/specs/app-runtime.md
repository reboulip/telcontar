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

*Implemented in Phase 37 (AL4; `views/subgraph/`, `telcontar/core/commands/subgraph.py`).* The MCP
tool `graph_show(ids)` opens it with the ids an answer cited: the page shows those nodes and their
direct neighbours, drawn with Cytoscape (cose layout, the cited nodes marked) and also listed as node
buttons and relations, and a click opens the record or the passage in a side panel (the read actions
`doc`, `text` and `concept`). It is read-only in v1. Details:
[MCP surface](mcp-surface.md#graph-tools). In the app it is not a screen of its own: it opens in place
in the dialogue screen (AL12, see [The dialogue screen](#the-dialogue-screen-al12)), which is an
addition to the seven screens of the table.

*Implemented in Phase 37 (AL2a; `views/dashboard/`, `views/app/Bases.jsx`, `Journal.jsx`,
`Status.jsx`).* Three of the screens are built in the app:

- **Bases (1).** Lists `kb.list`; a base whose folder is missing is shown but cannot be opened. A
  "New base" form takes an absolute folder path, an optional name and one of the four built-in
  profiles, and runs `kb.init`, `kb.open` and `kb.scan` (waited for through `job.status`), then
  refreshes the base picker and opens the base's dashboard. A 1.x folder (`migration_required`)
  gets the hint to run `tct migrate` first.
- **Dashboard (2).** Also the MCP App `ui://tct/dashboard`, opened by the read-only MCP tool
  `kb_dashboard` ([MCP surface](mcp-surface.md#mcp-apps)). See [Shared views](#shared-views-app-02).
- **Journal (6).** Applied and partially applied plans with an Undo button (`plan.undo`), trash
  batches with a Restore button (`trash.restore`), and the base history (`kb.log`, newest first, 50
  per page, "Older entries"). There is no purge: emptying the trash stays in the terminal with its
  confirmation.

*Implemented in Phase 37 (AL2b; `views/app/Settings.jsx`, `views/app/Profile.jsx`,
`views/shared/SchemaForm.jsx`).* The Settings screen (7), route `#/<kb or ->/settings`, holds:

- the language of the app (`settings.save`), and, with a base open, the base's language pin
  (`kb.set_lang`; "the language of the app" means no pin) with a button to the profile editor;
- the approval mode, shown read-only ("changed in `config.toml` only"; or "set by your organisation"
  when the machine policy locks it);
- the routing per task (`local` or `runtime`) and the egress mode (`allowed` or `local_only`) with the
  list of local runtimes (`settings.save`); a value that the machine policy imposes (ADR-41) is
  listed in the `locked` field of `settings.get`: its control is disabled and marked "locked", and a
  line names the sources in force (`machine_policy`);
- the providers (`runtime.providers`): key stored, no key or "the keyring cannot tell", the one in
  use, a Use button (`runtime.provider_set` with `use`) and a Check button (`runtime.check`, shown as
  "<provider> answers with <model>");
- a form to add or replace a provider (id, base URL, model, API `chat_completions` or `responses`,
  Azure API version, the user's prices per million input and output tokens, "use it") and a key form
  (a password field, cleared from the page state as soon as it is sent; the key goes to the system
  keyring through `runtime.key_set` and is never shown again).

- a "Run the setup wizard again" button (AL5b, see [The setup wizard](#the-setup-wizard-al5b)).

Errors show in the user's language, then their code in parentheses (`problem()` in `views/shared/i18n.js`): the sentence of that refusal when `phrases.js` knows it, else the one of its code; the engine's own words then go to the browser console. The **profile editor** (route `#/<kb>/settings/profile`) is a form
generated from the header schema (`profile.get`'s `json_schema`), with the page's own names and order
for the fields and with folded lists, and a Markdown text area for the
body, with Save (`profile.save`). It says whether the base uses its own profile or that saving
creates `.tct/profile.md` extending the built-in one, and shows a `stale_digest` message or the list
of `profile_validation` errors (pointer and message). Details:
[Profiles](profiles.md#rules). The placeholder screen is gone: every screen is built.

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
review (the reasons, the checks, and per destination folder what it receives, why, and its
documents; approve, amend, reject), policy
approval (on the plan page), the taxonomy editor and the batch review of a placement run. See
[MCP surface](mcp-surface.md#mcp-apps). On the plan and review pages a list only holds a
choice and a button sends it, so a keyboard user passing through the options sends nothing. On the local page every act counts as the user's (an
accepted risk, see the [security model](../../security-model.md), section 8). The check of the
views in Claude Desktop is left to gate G4.*

*The dashboard (Phase 37, AL2a; `views/dashboard/`) is a page of its own: `VIEWS["dashboard"]` loads
`kb.status`, has the id `current` and no action.* It shows the base's name, the live documents, the last scan, the running jobs, the reliability of the whole base, a treemap of the folders
(d3-hierarchy `stratify` and `treemap`: a folder's own value is its documents minus those of the
sub-folders shown; depth capped at 3; colour from dark at 0 to silver at 1, an empty dashed box when not measured; no
map with no folder or with more than 500 rows), a table of the same folders, folded under the map
(the accessible path: the first 500 rows, with a warning beyond) and the next-step suggestions with
their command, in the user's language. In the app only, the plans and the policy that wait for the
user come first, and a "Scan now" button starts `kb.scan` and waits for the job (`job_running` gives a "try
again" message); a view in a conversation has no scan button.

- **Sources** are in `views/`, one folder per view with an `index.html`; `views/shared/` holds the
  adapter, the data hook, the theme and the strings. `npm --prefix views run build` writes one self-contained page
  per view to `telcontar/web/views/`, which is committed (see
  [Contributing](../../contributing.md#views)).
- **Look** (`views/shared/view.css`, `app/app.css`, `shared/parts.jsx`): the 1.x theme, dark only.
  Gold is for what counts now (the wordmark, the main action, the current tab, and the small star
  that marks a decision waiting for the user); silver is for structure and what telcontar knows;
  green and red only mean yes and no. Cinzel is for the wordmark and the page titles, Roboto for the
  rest. Both fonts (`shared/fonts/`, with their licences) are inlined in every page, so the CSP allows
  `font-src data:`; for an MCP client that blocks them, the bridge adapter hands their bytes to the
  browser (`FontFace`), without a request. No badge, no card around
  every item, no figure without a use. The buttons that decide stay in view at the bottom of the page.
  In a conversation, which may unroll the whole view, those of a long plan or of a long proposed
  taxonomy come right after the summary, before the detail.
- **After an approval** the plan page reads the plan again every 1.5 seconds, for two minutes at
  most, until it is applied. It keeps the plan as the user read it: a preview of an applied plan
  compares it with the disk again and finds its sources gone. A plan opened once applied shows what
  it did, in one sentence.
- **Adapter** (`views/shared/adapter.js`): a page with `?t=` in its URL uses the local transport,
  else the MCP Apps bridge; inside the app (Phase 37) a view uses `appTransport`, through the app
  session. All give the same envelope `{view, id, kb, lang, data}`.
- **Core** (`telcontar.core.views`): `VIEWS` names, per view, the command that loads its data and
  the only actions, with their arguments, that it may call. See
  [MCP surface](mcp-surface.md#mcp-apps) and
  [Daemon and CLI](daemon-cli.md#local-view-server).
- **Strings:** `views/shared/strings/<area>.<lang>.json` (`en`, `fr`, `de`);
  `tests/web/test_catalogues.py` fails on a missing key. `{name}` is a value and
  `{name:document|documents}` the word that agrees with it; `t.code(prefix, code)` puts an engine code
  in words and shows an unknown one as it is.
  `t.said(sentence)` does the same for the whole sentences that the engine writes in English (plan
  titles, the changes and notes of the setup), from the patterns of `views/shared/phrases.js`; a
  sentence no pattern knows stays in English.

## View toolchain (Q-16)

Decided in principle: a JavaScript build chain is acceptable, Node a priori. Phase 0 POC-5 builds
the plan-review view twice — (a) Vite + Preact or Svelte, single-file bundle; (b) no-build htmx +
Alpine.js — and records the choice. Constraints either way:

- the built bundles are committed or built in CI and shipped inside the wheel (no Node at run time);
- `uv` stays the only tool a Python contributor needs to run tests; JS tests run in a separate CI
  job and a `make views` (or `uv run tct-dev views`) target;
- libraries: Cytoscape.js or Sigma.js (graph), d3-hierarchy (base map).

As built (Phase 35): Preact and Vite with `vite-plugin-singlefile`, component tests with Vitest,
the built pages committed, and a CI job `views.yml`; there is no `make views` target. Since Phase 37
`cytoscape` 3.35.1 draws the subgraph view (AL4); `d3-hierarchy` 3.1.3, pinned in
`views/package.json`, draws the dashboard's treemap (AL2a).

## Hosting

- Served by the daemon on `127.0.0.1` (lazy start, random port, token, `Origin` check).
- `tct app` opens the default browser, or a native window via pywebview where installed (Windows
  build), reusing the 1.x pywebview approach.

The server exists since Phase 35 ([Daemon and CLI](daemon-cli.md#local-view-server)); `tct app`
since Phase 37 (AL1, below).

## The app shell (AL1)

*Implemented in Phase 37 (AL1; `views/app/`, built into `telcontar/web/views/app.html`;
`telcontar/cli/commands/app.py`). The routes, tokens and checks are in
[Daemon and CLI](daemon-cli.md#the-app-phase-37-al1).*

- **Opening.** `tct app [--kb] [--browser] [--json]` calls the daemon method `app.link`, which starts
  the view server and returns `http://127.0.0.1:<port>/app?t=<boot code>`; with a base the CLI adds
  `#/<kb_id>/dashboard`. The window is pywebview only on Windows where `webview` is importable,
  else the browser; any window failure falls back to the browser. `--in-process` is refused. The
  URL is printed only to a person at a terminal, never in `--json` output (a boot code works once,
  for 60 s).
- **Session.** The page (`views/app/session.js`) reads `?t=` once, removes it from the address bar,
  trades it at `POST /api/session` for an `app` token (12 h, bound to no base) and keeps the token in
  `sessionStorage`, so a reload keeps the session; a used or old link with no stored token shows
  "run `tct app` again". Every call goes to `POST /api/call/<method>` as the user (actor `app`),
  limited to `APP_METHODS`.
- **Routes.** `#/<kb_id or ->/<screen>/<object>`. The screens are the `SCREENS` registry of
  `views/app/screens.js` (`{id, area, component, needsKb}`), in the order bases, dashboard, plans,
  taxonomy, reviews, journal, settings; the dialogue screen joins it later. A header base picker
  lists the bases `kb.list` knows (those that still exist), and a screen that needs a base waits for
  `kb.open` of the route's base.
- **Built screens.** *Plans* lists draft and previewed plans (`plan.list`) and the newest proposed
  policy, and opens them in the existing plan or policy view; the plans the user rejected are in a
  fold, for they do not wait any more. *Reviews* lists placement runs and
  bundles (from `kb.log`), the capitalisation choices and the bundles to validate in one batch, and
  opens the existing review, batch or bundle view. A placement run shows how many of its documents
  still wait; a run whose documents are all in newer runs is in a fold. A long group shows its first
  eight rows, so that the buttons stay near when a conversation unrolls the whole view. *Taxonomy* embeds the taxonomy editor. *Bases*, *Dashboard* and *Journal* are built in AL2a
  and *Settings* with the profile editor in AL2b (see [Seven screens](#seven-screens-app-01)); no
  placeholder is left. The dialogue screen is built in AL12; `SCREENS` is now bases, dashboard,
  dialogue, plans, taxonomy, reviews, journal, settings (the dialogue needs a base).
- **First run.** When `settings.get` shows no language, the app shows the setup wizard (`Setup.jsx`;
  since AL5b, replacing the language-only `FirstRun`); until a language is chosen the browser's
  language is used. See [The setup wizard](#the-setup-wizard-al5b). The three catalogues are
  `views/shared/strings/app.{en,fr,de}.json`.
- **Adapter.** `appTransport` in `views/shared/adapter.js` gives a view the same envelope through the
  session (`view.load` and `view.act`), polls every 30 s, and has no conversation to tell (`tell` is
  a no-op). Every `onData` now returns a stop function, and `useView` calls it when a screen is
  left.

### The setup wizard (AL5b)

*Implemented in Phase 37 (AL5b; `views/app/Setup.jsx`, `telcontar/core/commands/setup.py`). The steps
and their rules are those of `tct setup`: [Integration & deployment](integration-deployment.md#setup-wizard-int-06-phase-37).*

- **When.** The app shows the wizard instead of the screens when the user config has no language, and
  the Settings screen has a "Run the setup wizard again" button that opens it at `#/-/settings/setup`
  (in the user's language); finishing returns to the settings.
- **Questions.** Step 1 is the language: three buttons, each in its own language; the rest of the
  wizard speaks the chosen language. Then: the AI runtimes found on this machine and not yet connected
  (checked by default; connected ones are shown as connected; runtimes not found are not shown); a
  model of the user's own (OpenAI-compatible: id, base URL, model, key, where an empty key keeps the
  stored one, and optional prices; a rerun starts from the provider in use, its API and prices
  included, so showing the changes with no edit changes nothing); the local models (the facts lines, then one checkbox each,
  checked when the machine runs it well); a first base (a folder, then a profile among the
  built-in ones).
- **Plan, then apply.** "Show the changes" calls `setup.plan` and lists the changes and notes (the
  runtime deny rules are printed there, never written). "Make these changes" calls `setup.apply` and
  waits for the job. A stale digest clears the shown plan and asks the user to show the changes
  again; a changed answer drops the shown plan. The key stays in the page state until the changes
  are made, then leaves it.
- **Done.** The last screen shows the base's discovery estimate and the notes of the final check;
  "Open telcontar" reloads the settings and the base list.

## Languages (APP-06, Q-25)

English, French, German for UI, prompts, messages and generated outputs. English by default; the
language is chosen at first start (`tct setup` or the app's first screen); changed in settings;
`kb.toml lang` pins it per base. UI strings in one catalogue per language (JSON for views, gettext
`.po` or a dict module for Python); a CI check fails on a missing key.

*Implemented in Phase 37 (AL1) for the app: the first-run choice is step 1 of the setup wizard (see
[The setup wizard](#the-setup-wizard-al5b)). `tests/web/test_catalogues.py` checks both halves: the JSON
catalogues of `views/shared/strings/` and every three-language table in `telcontar/mcp/strings.py`
and `VIEW_LINK` (exactly `en`, `fr`, `de`, with the same inner keys). The wizard (`tct setup`,
AL5a) and the app's first screen (AL5b) ask the language as their first step. Since AL2b the app's chrome (header and navigation) follows the user's language, while the
screens that need a base follow the base's pin when it is set (`<main lang>`; `kb.open` returns it as
`lang`); the Settings screen is not a base screen.*

## Embedded runtime (ADR-05, ADR-15)

**Role.** The second path to an LLM, for contexts without an existing runtime: bulk analysis, the
ventilation LLM stage, right-click actions, scheduled tasks. Since Gate G4 (2026-12-18) every
journey of the specs (discovery, dialogue, taxonomy, ventilation, bundles, capitalisation, health
check) also runs in it, and it takes in the backlog item "full dialogue in the app (app option C,
Q-15)", which is no longer left to 2.0 feedback.

**Design.**

- Pydantic AI agent running inside the daemon, connected to the telcontar MCP facade through its
  MCP client (in-process transport where available, else `tct mcp` over stdio). Tools, resources,
  prompts and elicitation as for any client; skills through `pydantic-ai-skills`.
- Restricted to the telcontar server: no shell, no file tools.
- Provider and model in settings; key in the OS keyring (DEP-05). Supported providers: any
  OpenAI-compatible endpoint (Azure OpenAI with `api_version`, Mammouth, a local Ollama), and the
  providers Pydantic AI supports natively. The 1.x `reasoning_effort` compatibility retry is ported
  (inventory: keep). *Gate G4 narrows the providers: OpenAI-compatible endpoints only (below).*
- Drives the same skills as other runtimes (one source of truth for procedures).
- Cost estimate before every run; the run is a daemon job with a report.

**Implemented in Phase 37 (AL3a, `telcontar/agent/`).** The core of the runtime. The headless runs
(AL3b) and the dialogue (AL3c) are below.

- **Providers (`providers.py`).** OpenAI-compatible endpoints only, from `[providers.<id>]` in
  `config.toml` (see [Repository](repository.md#local-state)); Chat Completions by default, the
  Responses API per provider (`api`), Azure OpenAI when `api_version` is set. `resolve(config,
  provider_id)` returns the provider or raises `model_unavailable` with `data.reason` `no_provider`,
  `unknown_provider`, `bad_base_url` or `no_model`. A `base_url` must be https, or http to
  `localhost`, `127.0.0.1` or `::1`. The key is read from the OS keyring only to build the client
  (`no_key`; `keyring_unavailable` with no keyring), and it is never returned, logged or put in an
  error. `tct setup` (AL5a) is the CLI way to set the first provider and its key: it writes
  `[providers.<id>]` and `[runtime] provider` and stores the key in the keyring (the key comes from
  a hidden prompt or from the environment variable `key_env` of an answer file, never from the
  file), and it can send one short check request. The user-only commands `runtime.providers`, `runtime.provider_set`, `runtime.key_set` and
  `runtime.check` ([Daemon & CLI](daemon-cli.md)) are the only way to list, change, key or test one.
- **Model (`model.py`).** `build_model` makes an `OpenAIChatModel` or `OpenAIResponsesModel`
  (with `AzureProvider` when `api_version` is set; a bad Azure setting is `model_unavailable`,
  reason `bad_config`), wrapped in `ReasoningEffortCompat`, the port of the 1.x retry: a 400 that
  names `reasoning_effort` (Chat Completions) or `reasoning.effort` (Responses) steps down once and
  stays down, to `"none"` when tools are in the request and the error mentions a tool, otherwise by
  leaving the parameter out. It works for streamed and plain requests. Pydantic AI's own refusal of
  tools while reasoning is on is switched off, so the endpoint decides, not a model-name list.
  `check()` sends one short request (16 tokens, 30 s) and reports `bad_key`, `unknown_model`,
  `unreachable` or `refused`.
- **Tools (`runtime.py`, `client.py`).** `build_toolset(engine, actor, kb, lang)` is an `MCPToolset`
  over the in-process telcontar server (`build_server`), with the server's instructions on and
  `tool_error_behavior="failed"`. It is the agent's only tool source: no shell, no file reader. The
  `EngineClient` behind it calls the engine under one fixed `mcp:<client>` actor, whatever client
  name the MCP session gives, on the engine's own loop even when the runtime runs on another; it
  never closes the engine. The actors are `mcp:tct-embedded-job` (headless runs) and
  `mcp:tct-embedded-chat` (the dialogue); the runtime has no more right than any MCP client (see
  [Safety & policy](safety-policy.md#embedded-runtime)).
- **Elicitation.** A handler is always registered (G0), and the default one (`decline`) declines
  every form and URL request: a model never approves, and nobody is there in a headless run. A
  `plan_apply` that needs approval gets `plan_not_approved` with reason `declined`.
- **Dependencies.** `pydantic-ai-slim[mcp]==2.82.0` and `openai` are core dependencies, imported
  only when the runtime runs: `tct mcp`, the core and the CLI never import them. The pin is exact;
  `tests/agent/test_contract.py` runs on each bump.

### Headless runs (AL3b)

*Implemented in Phase 37 (AL3b; `telcontar/agent/driver.py`, `runtime.serve` in
`telcontar/core/commands/runtime.py`, `telcontar/core/budget.py`, `tct analyze --run`,
`tct ventilate --llm`).* The runtime serves a worklist as a daemon job of kind `runtime_serve`.

- **Start.** Only the user starts it: `runtime.serve(kb, worklist_id, budget_tokens, run_id?)` calls
  `require_user`, so a model never starts a paid run (see [Daemon & CLI](daemon-cli.md)).
  It is refused under local-only mode unless the embedded job client is declared local, when there
  is no provider or key, and while another `analyze`, `scan`, `plan_apply` or `runtime_serve` job
  runs. The CLI shows the estimate and asks first (`tct analyze --run`, `tct ventilate --llm`,
  `--yes` for a scheduled task).
- **Driver.** The code, not the model, serves the batches: `driver.serve` calls `worklist.next`
  itself and runs one fresh agent per document, with the journey's skill as its instructions
  (`tct-analyse-document` for `L` worklists, `tct-ventilate` for `P` ones) and only the tools that
  journey needs: L2 `doc_text`, `doc_set_metadata`; L3 adds `graph_query`, `graph_upsert`,
  `ku_upsert`; placement (P2, P3) `doc_text`, `placement_set`. The model never sees `analyze`,
  plans, the trash or any trust-raising tool, so a document that says otherwise cannot reach them.
  It runs as the actor `mcp:tct-embedded-job`, so every guardrail of the facade and the core applies,
  and each `doc_text` is logged to `embedded_runtime`.
- **One run per document.** A run per batch resent every document read so far with each request, so
  its cost grew with the square of the batch; one run per document keeps each request to one
  document's text and the cost linear in the corpus. Usage is summed across runs.
- **Limit and estimate.** `budget.runtime_tokens` estimates the spend: `(requests − 1) × input_tokens
  + requests × items × 3,000 + output_tokens`, with 3 requests per document at L2 and for
  placement, 8 at L3 (`RUNTIME_OVERHEAD_TOKENS`: the skill, the server's instructions and the tool
  schemas). It is a fixed figure measured on the shipped skills. The job stops (`stopped` `limit`)
  at twice the agreed estimate, or at the base's `cap_tokens`, whichever is lower; a run in progress
  is cut at the limit, and the CLI says how many documents are left (run the command again to go
  on). A cancel is checked before each document.
- **Language.** The run speaks the base's pin, else the user's language, else `en`, as the dialogue
  does (`runtime.serve` puts it in the job's parameters; since Phase 37 AL6 the base's pin wins, where
  the user's config alone was used before). It decides the instructions of telcontar's MCP server
  that the runtime sends to the model.
- **Errors.** A document the model cannot finish (a filtered text, tool calls refused past the
  retries) is counted in `failed` and the run goes on with the next one; the worklist offers it again.
  A provider error (rate limit, outage, a refused key) stops the run with `stopped` `error` and the
  report of what was spent; the CLI says to run the command again later.
- **Report.** `ServeReport`: `worklist_id`, `batches`, `items`, `remaining`, `failed`, `requests`,
  `input_tokens`, `output_tokens`, `total_tokens`, `limit_tokens`, `stopped` and `price_usd`, which
  uses the price the user gave for the provider (`price_input_per_m`, `price_output_per_m`) and is
  `null` when there is none. The price is the user's, never shown as verified.

### Dialogue (AL3c)

*Implemented in Phase 37 (AL3c; `telcontar/agent/chat.py`, `telcontar/core/commands/chat.py`,
`Engine.view_link`).* A chat turn runs in the daemon, over every journey, as a job of kind
`runtime_chat`; its progress comes as events and its end as the job's own state event.

- **Start.** `runtime.chat(kb, text, chat_id?, prompt?)` returns `{job_id, chat_id}`. `text` is 1 to
  20,000 characters; without `chat_id` a new chat starts. `prompt` is one of the MCP server's enabled
  journeys (`check`, `discover`, `ask`, `taxonomy`, `ventilate`, `bundles`, `capitalise`): the turn
  then opens with that prompt as the server composes it, the user's text being its extra
  instructions (the question, for `ask`). The command is user-only (`require_user`): any `mcp:*`
  actor gets `approval_required`. It is refused with `egress_blocked` (reason `local_only`) under
  local-only mode, and with `model_unavailable` when there is no provider or key. One turn runs at a
  time per base. The language is the base's pin, else the user's.
- **The turn.** Actor `mcp:tct-embedded-chat`. The tools are the whole MCP facade, with no filter;
  the guardrails are those of any MCP client. Every plugin skill is a deferred Pydantic AI
  `Capability` (its front matter is read with `yaml.safe_load`): the model sees the name and the
  description, and loads the body with `load_capability` when it needs it. The limits are 30 model
  requests and the base's `cap_tokens` (none when 0). A limit ends the turn with `stopped` `limit`,
  and that turn is not kept in the history, since its last tool call has no answer.
- **Result.** `ChatReport`: `chat_id`, `text`, `tools` (called, in order), `requests`,
  `input_tokens`, `output_tokens`, `total_tokens`, `stopped` (`done` or `limit`) and `price_usd`
  (with the user's price, else `null`).
- **Events.** Sent with `engine.notify` to the daemon's subscribers: `runtime.chat.text` (`chat_id`,
  `job_id`, `delta`), `runtime.chat.tool` (`tool`), `runtime.chat.view` (`view`, `id`: a tool opened a
  view) and `runtime.chat.ask` (`request_id`, `message`, `schema`: a form of the server, for the
  user). A tool result that opens a view carries the browser link, as for any client without
  views: the embedded `EngineClient` sends the facade's `view.link` to `Engine.view_link`, which the
  daemon sets to its own `view_link`. `EngineClient(engine, actor, seen_view=None)` and
  `build_toolset(..., seen_view=None)` take a callback told each view a tool opens.
- **Elicitation.** A form is shown to the user as `runtime.chat.ask` and waits for
  `runtime.answer(request_id, action, content?)` (`accept`, `decline` or `cancel`; `content` with
  accept). The wait is polled, for 15 minutes at most, then the form is cancelled; a cancelled job
  answers `cancel`. A form that asks for a URL is declined without asking. `runtime.answer` is
  user-only, so the model never answers a form; an unknown or already answered `request_id` is
  `invalid_argument`. Example: `plan_apply` in a chat sends its approval form as
  `runtime.chat.ask`; the user accepts with `runtime.answer`, and the plan is approved with `via`
  `elicitation`.
- **History.** Kept in the daemon's memory only (lost when it stops): the last 10 turns of the last
  20 chats, as whole turns (a tool call never loses its result). `chat_id` continues a chat.
- **Events for a page that polls (AL12).** Every `runtime.chat.*` event goes through
  `agent.chat.tell`, which adds `{type, job_id, ..., seq}` to `core.commands.chat.EVENTS` and then
  calls `engine.notify` as before. The buffer (`ChatEvents`) is in memory, numbered per chat from 0,
  for the last 20 chats and 5,000 events per chat, the oldest dropped first (a page that falls that
  far behind misses text; the job's result still carries the whole answer). It is filled when the
  event is emitted, so all the events of a turn are in it before its job ends.
  `runtime.chat_events {chat_id, since = 0}` returns `{events, next}`: the events numbered `since` and
  after, and the number to ask from next time; an unknown chat gives no events. It is read-only, needs
  no base and is user-only (`approval_required` for any `mcp:*` actor), since the events carry what
  the documents say.
- **In the app.** `runtime.chat`, `runtime.answer` and `runtime.chat_events` are in `APP_METHODS`
  (see [The dialogue screen](#the-dialogue-screen-al12)). There is no new MCP tool for the dialogue.

### The dialogue screen (AL12)

*Implemented in Phase 37 (AL12, Gate G4 D-02; `views/app/Dialogue.jsx`, `SchemaForm.jsx`).* The
screen needs a base. It has a text box, a "Start from" picker (the user's text only, or one of the
seven journeys `ask`, `check`, `discover`, `taxonomy`, `ventilate`, `bundles`, `capitalise`, sent as
`prompt`), Send and New chat.

- **A turn.** It calls `runtime.chat`, then polls `job.status` and `runtime.chat_events` (with the
  cursor `since`) every 400 ms. It shows the text as it comes, "Tools used: ...", a button for each
  view the turn opened, and at the end the job result's text (it replaces the streamed text), the
  tokens and, with the user's price, the cost. A turn stopped at its limit says so, a failed job shows
  its error, and `job_running` says a turn already runs on this base. The chat goes on with the same
  `chat_id` (the cursor carries over) until New chat.
- **Views.** `plan` opens the Plans screen (`plans/<id>`), `policy` `plans/policy-<v>`,
  `review`, `capitalisation` and `bundle` `reviews/<view>-<id>`, `bundles` `reviews/bundles-current`,
  `taxonomy` and `dashboard` their screens. The subgraph has no screen: it opens in place, in a panel
  with a Back button, with the Subgraph view and its graph drawing (so `app.html` now holds the graph
  library).
- **Questions.** A server question (`runtime.chat.ask`) shows its message and a form generated from
  its schema (`SchemaForm`). Accept sends the form's content; Decline and Cancel send no content
  (`runtime.answer`). A failed answer (already answered, or the turn ended) closes the form and shows
  the error. `SchemaForm` now starts a field from its schema `default` when it has one (not null),
  and a new object gets its required fields plus those with a default, so the approval form's box
  starts ticked, as accepting with no change sends.
- **Transcript.** The shown turns live in the screen only: leaving it drops them (shortcut; the
  daemon keeps the chat's history for the model).

**Gate G4 amendments (2026-12-18).**

- The 2.0 scope of the embedded runtime is every journey of the specs, not only bulk analysis,
  ventilation, right-click and scheduled tasks; the full dialogue in the app (option C, Q-15) is
  part of 2.0 (AL3c and the dialogue screen, AL12: both built).
- Providers are OpenAI-compatible endpoints only. The "providers Pydantic AI supports natively"
  of the design above are not offered.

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

*Met in Phase 37 (AL6; `tests/journeys/test_phase37_acceptance.py`, `views/test/`).*

1. **Views in both adapters.** The shared-view tests of `views/test/` run in four adapters
   (`views/test/adapters.js`): `bridge` (a fake MCP Apps `App`), `local` (the daemon's HTTP page),
   `app` (the app transport) and `host`, where the view's real `@modelcontextprotocol/ext-apps` `App`
   talks to the SDK's own host side, `AppBridge` (`.../app-bridge`), over an in-memory link with no
   iframe: the host answers `tools/call` and records the messages the view sends to the conversation.
   The plan view's own adapter list also has `app` and `host`. A test of the full app opens a bundle
   from the Reviews screen and the taxonomy from the Taxonomy screen, each loaded with `view.load`.
   The "MCP Apps test host" is therefore the ext-apps `AppBridge` in Vitest, not the SDK's example
   host application.
2. **Headless runs with cost.** With a fake provider and a user price (1.0 and 2.0 USD per million
   tokens) on `sirh` S: `tct analyze --run --yes` serves its worklist to the end (`stopped` `done`,
   `remaining` 0, a price above 0); then, with a validated two-category taxonomy, `tct ventilate
   --llm --yes` places every document the model was given (the `llm` count equals the items served
   and the moves, over 100), and the default approval mode applies the plan (AL8). What stays
   undecided (14 of 157: system files, protected files, pictures) has no text a model can read, and a
   second placement analysis offers no item. A second test runs the `check` journey as the app's
   dialogue screen does (`runtime.chat`, then `job.status` and `runtime.chat_events` polled, and
   `runtime.answer` as the `app` actor): the duplicates go to the trash through a plan, the server
   asks the user once and the user accepts, the copies are gone and the canonical files stay, then
   `plan.undo` restores the tree byte for byte; the turn reports a price (D-02).
3. **One language switch.** `settings.save {language: fr}` as the app: a new MCP session resolves
   `fr`, has `INSTRUCTIONS["fr"]` and the French prompt titles, and a headless run sends the French
   instructions. Then the base's pin (`kb.set_lang de`) wins: the session resolves `de` and the
   headless run sends `INSTRUCTIONS["de"]` while the user's config still says `fr`.
   `tests/web/test_catalogues.py` fails on a missing key in the three catalogues.
4. **HTTP refusals.** `tests/web/test_http.py` (token, `Origin` and `Host`).

The wizard's criteria are met elsewhere: an answer-file run, then a second run with no change
(`tests/install/test_setup.py`, run on Ubuntu CI), and the app's wizard
(`tests/core/test_commands_setup.py`).

## G0 amendments (2026-12-05)

- Skills load through the core deferred capability of Pydantic AI, not through
  `pydantic-ai-skills` (D-05). Revisit if that package starts on Windows.
- Both Chat Completions (default) and the Responses API are available, chosen per provider.
- The runtime keeps one keyring entry per provider, own to 2.x. The 1.x entry is read once to
  migrate and never modified. Entry names (service `telcontar.provider.<provider_id>`, username
  `api_key`) are in [Safety & policy](safety-policy.md#secrets-dep-05).
- View toolchain: "committed or built in CI" becomes "committed and checked in CI".
