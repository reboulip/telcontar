# Spec — Local app and embedded runtime

The app is a minimal console: it shows the state of a base, gets proposals validated, and leaves the
reasoning to the runtime. The embedded runtime is the model access for a user who has no AI runtime of
their own. Both run in the daemon.

*References: APP-01 to APP-06, Q-15, Q-16, Q-25, specification 7.2, ADR-05, ADR-15, ADR-41.*

## Seven screens (APP-01)

| # | Screen | Also an MCP App |
|---|---|---|
| 1 | Bases: the known bases, and a new one | – |
| 2 | Dashboard: status, reliability map, suggestions | `ui://tct/dashboard` |
| 3 | Plans: approve a policy, review a plan | `ui://tct/plan` |
| 4 | Taxonomy editor | `ui://tct/taxonomy` |
| 5 | Reviews: placements, bundles, capitalisation | `ui://tct/review`, `ui://tct/bundle` |
| 6 | Journal and undo | – (undo is the user's only) |
| 7 | Settings and profile editor | – |

An eighth screen, the [dialogue](#the-dialogue-screen-al12), came later. The **subgraph view**
(`ui://tct/subgraph`) has no screen of its own: it opens in the dialogue, on the nodes that an answer
cited. It draws these nodes and their direct neighbours with Cytoscape, and lists them as buttons too. A
click opens the record or the passage. It is read-only. See [MCP surface](mcp-surface.md#graph_show).

Every screen follows three rules:

- the state comes first: no action without the starting state and the resulting plan (APP-03);
- the provenance is visible on every field (APP-04);
- the cost and the duration are announced before any bulk action (APP-05).

**Bases.** The list of `kb.list`; a base whose folder is missing is shown but cannot be opened. "New
base" takes an absolute folder path, a name and a built-in profile, then runs `kb.init`, `kb.open` and
`kb.scan`. A 1.x folder gets an offer to migrate it (`kb.migrate`), then the scan.

**Journal.** The applied plans with an Undo button, the trash batches with a Restore button, and the base
history, 50 events a page. There is no purge: it stays in the terminal, with its confirmation.

**Settings** (route `#/<kb or ->/settings`) holds:

- the language of the app and, with a base open, the language pin of the base;
- the approval mode (`settings.save`, for the user only);
- the routing per task, the egress mode and the list of local runtimes. A value that the [machine
  policy](safety-policy.md#enterprise-policy-dep-04) imposes is disabled and marked "locked", and a line
  names the source;
- the providers, with the state of their key, a Use button and a Check button;
- a form to add or replace a provider, and a key form. The key leaves the page as soon as it is sent,
  goes to the system keyring, and is never shown again;

- a "Run the setup wizard again" button (AL5b, see [The setup wizard](#the-setup-wizard-al5b)).

Errors show in the user's language, then their code in parentheses (`problem()` in `views/shared/i18n.js`): the sentence of that refusal when `phrases.js` knows it, else the one of its code; the engine's own words then go to the browser console. The **profile editor** (route `#/<kb>/settings/profile`) is a form
generated from the header schema (`profile.get`'s `json_schema`), with the page's own names and order
for the fields and with folded lists, and a Markdown text area for the
body, with Save (`profile.save`). It says whether the base uses its own profile or that saving
creates `.tct/profile.md` extending the built-in one, and shows a `stale_digest` message or the list
of `profile_validation` errors (pointer and message). Details:
[Profiles](profiles.md#rules). The placeholder screen is gone: every screen is built.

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
  The documentation site has the same look (`docs/assets/telcontar.css`, with copies of the fonts): when a
  colour changes in `view.css`, change it there too.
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

Preact and Vite, with `vite-plugin-singlefile`. Vitest runs the component tests. `cytoscape` 3.35.1 draws
the subgraph, and `d3-hierarchy` 3.1.3 the map of the dashboard. POC-5 compared this with a no-build
stack ([report](../poc/view-toolchain.md)).

- The built pages are committed and shipped in the wheel: no Node at run time. The CI job `views.yml`
  checks that they are up to date.
- `uv` stays the only tool that a Python contributor needs to run the tests.

## The app shell

*Code: `views/app/`, `telcontar/cli/commands/app.py`. The routes, tokens and checks are in [Daemon and
CLI](daemon-cli.md#the-app-phase-37-al1); the command in [`tct app`](daemon-cli.md#tct-app).*

- **Session.** The page reads the code `?t=` once, removes it from the address bar, and trades it for an
  `app` token (12 h, bound to no base), kept in `sessionStorage`. So a reload keeps the session. An old
  link says "run `tct app` again".
- **Calls** go to `POST /api/call/<method>` as the user (actor `app`), limited to `APP_METHODS`.
- **Routes** are `#/<kb_id or ->/<screen>/<object>`. The screens are the `SCREENS` registry of
  `views/app/screens.js` (`{id, area, component, needsKb}`). A header base picker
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
- **First run.** When `settings.get` shows no language, the app shows the [setup
  wizard](#the-setup-wizard-al5b). Until a language is chosen, it uses the one of the browser.
- **Adapter.** `appTransport` gives a view the same envelope through the session, polls every 30 s, and
  has no conversation to tell. `onData` returns a stop function, which `useView` calls when the user
  leaves the screen.

### The setup wizard (AL5b)

The steps and their rules are those of `tct setup` ([Integration &
deployment](integration-deployment.md#setup-wizard-int-06)). *Code: `views/app/Setup.jsx`.*

- **When.** At the first run, and from the button of the Settings screen (`#/-/settings/setup`).
- **Questions:** the language, which the rest of the wizard then speaks; the AI runtimes found and not
  yet connected; a model of the user's own (an empty key keeps the stored one); the local models that the
  machine runs well; a first base and its profile. A new run starts from the provider in use, so showing
  the changes with no edit changes nothing.
- **Plan, then apply.** "Show the changes" calls `setup.plan`. "Make these changes" calls `setup.apply`
  and waits for the job. A changed answer, or a stale digest, drops the shown plan. The key stays in the
  page only until the changes are made.
- **Check, before saving.** Under the user's own model, "Check" calls `setup.check`: one short request
  with what the form holds. Nothing is stored.
- **Progress.** While the job runs, the page lists the steps that change something: done, in progress or
  to do (`progress` of the job counts them).
- **Done.** The last screen shows the estimate of the discovery and the notes of the final check.

## Languages (APP-06, Q-25)

The interface, the prompts, the messages and the generated texts exist in English, French and German. The
user chooses at the first start and changes it in the settings. `lang` in `kb.toml` pins the language of
one base.

- The header and the navigation follow the user's language. The screens that need a base follow the pin
  of that base.
- `tests/web/test_catalogues.py` fails on a missing key, in the JSON catalogues of
  `views/shared/strings/` and in the tables of `telcontar/mcp/strings.py`.

## Embedded runtime (ADR-05, ADR-15)

A Pydantic AI agent in the daemon, connected to the telcontar MCP server like any other client. It runs
every journey: discovery, dialogue, taxonomy, ventilation, bundles, capitalisation and health check. It
has no shell and no file tool. Its rights and limits are in [Safety &
policy](safety-policy.md#embedded-runtime).

| Module of `telcontar/agent/` | Role |
|---|---|
| `providers.py` | which endpoint, and its key |
| `model.py` | the model client, the check request, the `reasoning_effort` retry |
| `runtime.py`, `client.py` | the tools: the telcontar server in process, under one fixed actor |
| `driver.py` | headless runs |
| `chat.py` | the dialogue |

- **Providers.** OpenAI-compatible endpoints only, from `[providers.<id>]` in `config.toml`: Chat
  Completions by default, the Responses API per provider (`api`), Azure OpenAI when `api_version` is set.
  The key is read from the OS keyring only to build the client. The settings screen, the `runtime.*`
  commands and `tct setup` are the ways to set a provider and its key. The refusals are listed in [Daemon
  & CLI](daemon-cli.md#status-app-settings-and-providers).
- **`reasoning_effort`.** When the endpoint refuses it with a 400, the client steps down once and stays
  down: to `"none"` when the request has tools and the error names a tool, else by leaving the parameter
  out. Pydantic AI's own refusal of tools with reasoning is switched off, so the endpoint decides.
- **Tools.** The in-process server is the only source of tools (`tool_error_behavior="failed"`). Whatever
  name the MCP session gives, the calls run as `mcp:tct-embedded-job` or `mcp:tct-embedded-chat`.
- **Skills** are those of the other runtimes. They load through the deferred `Capability` of Pydantic AI:
  the model sees the name and the description, and loads the body when it needs it.
- **Dependencies.** `pydantic-ai-slim[mcp]==2.82.0` and `openai` are core dependencies, imported only
  when the runtime runs. The pin is exact; `tests/agent/test_contract.py` runs on each bump. fast-agent
  is the alternative if the MCP client of Pydantic AI lags behind.

### Headless runs

`runtime.serve` serves a worklist as a job. `tct analyze --run` and `tct ventilate --llm` start it. The
parameters, the refusals and the `ServeReport` are in [Daemon & CLI](daemon-cli.md#the-embedded-runtime).

- **The code serves the batches, not the model.** `driver.serve` calls `worklist.next` and runs one fresh
  agent per document. Its instructions are the skill of the journey (`tct-analyse-document` or
  `tct-ventilate`), and it has only the tools of that journey:

    | Worklist | Tools |
    |---|---|
    | `L2` | `doc_text`, `doc_set_metadata` |
    | `L3` | these, and `graph_query`, `graph_upsert`, `ku_upsert` |
    | `P2`, `P3` (placement) | `doc_text`, `placement_set` |

- **Why one run per document.** A run per batch sends every document read so far again with each request,
  so its cost grows with the square of the batch. One run per document keeps the cost linear.
- **Estimate.** `(requests − 1) × input_tokens + requests × items × 3,000 + output_tokens`, with 3
  requests per document (8 at `L3`). The 3,000 tokens are the skill, the server instructions and the tool
  schemas, measured on the shipped skills.
- **Limit.** The job stops at twice the agreed estimate, or at `cap_tokens`, whichever is lower. Run the
  command again to go on. A cancel is checked before each document.
- **Errors.** A document that the model cannot finish is counted in `failed`, and the worklist offers it
  again. An error of the provider (rate limit, outage, refused key) stops the run with `stopped` `error`
  and the report of what was spent.
- **Price.** It is the price that the user gave for the provider, never one shown as verified.

### Dialogue

`runtime.chat` runs one turn as a job. Its text, tools, views and questions come as events. The
parameters, the events and the `ChatReport` are in [Daemon & CLI](daemon-cli.md#the-embedded-runtime).

- **Start.** Without `chat_id` a new chat starts. `prompt` starts from a journey (`ask`, `check`,
  `discover`, `taxonomy`, `ventilate`, `bundles`, `capitalise`): the turn opens with that prompt, and the
  user's text is its extra instructions.
- **The turn** has all the tools of the MCP server. It stops at 30 requests or at `cap_tokens`. A turn
  cut by a limit is not kept in the history, because its last tool call has no answer.
- **Views.** A tool that opens a view gives the browser link, as for any client without views.
- **Questions.** A form of the server goes to the user and waits for `runtime.answer`, 15 minutes at
  most; then it is cancelled. For example, `plan_apply` sends its approval form: the user accepts, and
  the plan is approved with `via` `elicitation`.
- **History.** Each conversation is a file, `TCT_HOME/kbs/<id>/chats/<chat_id>.json`: what the user said
  and saw, and the messages the model needs to go on. The model sees the last 10 whole turns. The files
  hold document text (tool results), so they stay in the user's local state, never in `.tct/`.
  `runtime.chats` lists the last 30, `runtime.chat_get` gives one back, with its running turn. Nothing
  removes a conversation but `tct uninstall --all --remove-data`. *Code: `telcontar/core/chats.py`.*
- **Events for a page that polls.** `runtime.chat_events {chat_id, since}` returns the events from
  `since` on, and `next`. The buffer keeps the last 20 chats and 5,000 events per chat. A page that falls
  further behind misses text, but the result of the job has the whole answer. All the events of a turn
  are in the buffer before its job ends.

### The dialogue screen (AL12)

A text box, a "Start from" list (the user's text only, or one of the seven journeys), Send and New chat.
It needs a base. *Code: `views/app/Dialogue.jsx`, `SchemaForm.jsx`.*

- **A turn.** The page polls the job and the events every 400 ms. It shows the text as it comes, the
  tools used, a button for each view that the turn opened, and at the end the tokens and the cost at the
  user's price. It says so when a turn stopped at its limit, or when another one runs on this base.
- **Views** open their own screen; the subgraph opens in place, with a Back button. A link in the answer
  to a view of the local page opens the same screen. Any other address stays text: a document can make a
  model write one.
- **Back to the conversation.** The other screens of the base have this button while a conversation is
  open. The screen shows it again as it was, its running turn included. A decision (a taxonomy validated,
  a plan approved or rejected) leaves its sentence in the text box: the user sends it, because a turn is
  paid. With no conversation open, the screen lists the past ones.
- **Questions** show a form built from the schema of the server. A field starts from its `default`, so
  the box of an approval form starts ticked. Accept sends the form; Decline and Cancel send nothing.

## Acceptance criteria

1. Each shared view renders in the local app and in an MCP Apps test host with the same component tests
   passing in both adapters. Here the host is the `AppBridge` of the ext-apps SDK in Vitest, not its
   example application ([Views](testing-validation.md#views)).
2. The embedded runtime, with a fake provider, completes the ventilation journey headless (`tct
   ventilate`) on a synthetic corpus, with a cost report.
3. Switching the language changes the interface, the prompts and the server instructions; no key is
   missing in the three catalogues.
4. The HTTP server refuses requests without the token and with a foreign `Origin`.

They are met by [the Phase 37 scenario](testing-validation.md#phase-37-app-and-embedded-runtime),
`views/test/` and `tests/web/test_http.py`.
