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
| 5 | Reviews: the identity sheet, placements, bundles, capitalisation, documents to read by hand | `ui://tct/review`, `ui://tct/bundle` (not the last) |
| 6 | Journal and undo | – (undo is the user's only) |
| 7 | Settings and profile editor | – |

An eighth screen, the [dialogue](#the-dialogue-screen-al12), came later, then the
[explore screen](#browsing-the-graph-bl56-a-trial), a trial with no tab. The **subgraph view**
(`ui://tct/subgraph`) has no screen of its own: it opens in the dialogue, on the nodes that an answer
cited, and in the explore screen. It draws these nodes and their direct neighbours with Cytoscape, and lists them as buttons too. A
click opens the record or the passage. It is read-only. See [MCP surface](mcp-surface.md#graph_show).

Every screen follows three rules:

- the state comes first: no action without the starting state and the resulting plan (APP-03);
- the provenance is visible on every field (APP-04);
- the cost and the duration are announced before any bulk action (APP-05).

**Bases.** The list of `kb.list`; a base whose folder is missing is shown but cannot be opened. "New
base" takes an absolute folder path, a name and a built-in profile, then runs `kb.init`, `kb.open` (by
the folder: an id is known only once its base was opened) and `kb.scan`. A 1.x folder gets an offer to
migrate it (`kb.migrate`), then the scan.
On Windows, "Choose the folder…" under the path field opens the system's folder dialog
(`kb.pick_folder`) and fills the path; the setup wizard has the same button. Elsewhere, or when the dialog
fails, the user types the path.

**Protected folder.** When a call, or the job it asks about, fails with `write_refused` and
`can_allow`, the app shows the panel that runs `kb.allow_folders` (see [`tct
allow-folders`](daemon-cli.md#install-and-run)). It shows at the top of any screen of an open base,
until the user goes to another screen or another base; the bases screen shows its own, for a new base.

**Journal.** The applied plans with an Undo button, the trash batches with a Restore button, and the base
history, 50 events a page. There is no purge here: only the dashboard offers to [empty old trash](#old-trash),
and `tct purge` does the rest.

**Settings** (route `#/<kb or ->/settings`) holds:

- the language of the app and, with a base open, the language pin of the base;
- the approval mode (`settings.save`, for the user only);
- with a base open, after how many days in the trash the dashboard offers to delete files (`trash.remind`:
  30, 60, 90, 180, 365, the current value, or never);
- the routing per task, the egress mode and the list of local runtimes. A value that the [machine
  policy](safety-policy.md#enterprise-policy-dep-04) imposes is disabled and marked "locked", and a line
  names the source;
- the providers, with the state of their key and the Use, Check and Edit buttons;
- a form to add a provider (a name already in the list is refused), and a key form. The key leaves the page
  as soon as it is sent, goes to the system keyring, and is never shown again;
- "Edit" opens the same form filled in, with the focus on the address and without the name: save, cancel, or
  remove the service and its key (`runtime.provider_remove`);

- a "Run the setup wizard again" button (AL5b, see [The setup wizard](#the-setup-wizard-al5b));
- "See the errors" (BL50): `#/<kb or ->/settings/errors` (`views/app/Errors.jsx`) shows the text of
  `logs.report` with "Copy", a plain link to the public report form on GitHub, and the path of the full
  log. Nothing is sent from the app, and the text is never in the link. When a call or a job fails with
  `internal`, the header shows a "See the errors" button that opens this page.

Errors show in the user's language, then their code in parentheses (`problem()` in `views/shared/i18n.js`): the sentence of that refusal when `phrases.js` knows it, else the one of its code; the engine's own words then go to the browser console. The **profile editor** (route `#/<kb>/settings/profile`) is a form
generated from the header schema (`profile.get`'s `json_schema`), with the page's own names and order
for the fields and with folded lists, and a Markdown text area for the
body, with Save (`profile.save`). It says whether the base uses its own profile or that saving
creates `.tct/profile.md` extending the built-in one, and shows a `stale_digest` message or the list
of `profile_validation` errors (pointer and message). Text not saved is kept when the user leaves the
screen, and is back on the next visit, as long as the app's page is not reloaded. It keeps the digest
of the file it was written on, so a file changed since is not overwritten (`stale_digest`; the next
visit then shows the new file). Details:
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

*The review page (`views/review/`) serves a placement run, capitalisation, bundles and the identity sheet
(`SheetReview.jsx`, section by section: [ADR-48](../decisions.md#adr-48-the-identity-sheet-is-for-its-readers)). A gesture on a row
only ticks it, and one button at the bottom saves; see [MCP surface](mcp-surface.md#mcp-apps). Validating
a bundle moves its files at once ([ADR-46](../decisions.md#adr-46-a-reviewed-bundle-acts-at-once)).*

*The dashboard (Phase 37, AL2a; `views/dashboard/`) is a page of its own: `VIEWS["dashboard"]` loads
`kb.status`, has the id `current` and no action.* It shows the base's name, the live documents, the last scan, the running jobs, the reliability of the whole base, a treemap of the folders
(d3-hierarchy `stratify` and `treemap`: a folder's own value is its documents minus those of the
sub-folders shown; the documents at the root of the base have their own box, "Not in a folder", from
`reliability.at_root`; two levels at a time; colour from dark at 0 to silver at 1, an empty dashed box when not measured; a title takes as many lines as its box allows; no
map with no live document or with more than 500 rows), a table of the same rows, folded under the map
(the accessible path: the first 500 rows, with a warning beyond) and the next-step suggestions with
their command, in the user's language. A click on a folder of the map, or on its row, shows the inside of that folder in
both (a folder that holds none opens the one it is in), and a path above the map leads back. When the map is drawn and a folder has knowledge units, a "Size of
the boxes" switch makes the areas follow the documents (the default) or the units; a folder with none of
what is counted has no box. With units, the table also has their column. In the app only, the plans and the policy that wait for the
user come first, and a "Scan now" button starts `kb.scan` and waits for the job (`job_running` gives a "try
again" message); a view in a conversation has no scan button. In the app only, when the approved naming
convention would rename documents (`naming.survey`), a row says how many and has **Apply the naming
convention** (`naming.apply`, `views/app/Naming.jsx`): it opens the plan when it waits for approval, else it
follows the job and offers **Undo**. In the app only, between the next steps and
the map, "Ask the assistant" lists the eight journeys by title (`views/app/journeys.jsx`, the list the
Conversations screen uses too); each opens that screen on the journey.

**Health line** (app only, `views/app/Health.jsx`, BL11). Above the analysis button's panel and the next
steps, one line "New in this base: …" says what `kb.check_new` found
([Workflows](workflows.md#health-check-tct-check-prompt-check)). It names two kinds and counts the others
("N more points"); with exactly three, it names all three. Each part opens where the kind is dealt with, and
is then not said again. Names are left out when the naming convention row shows. The line is empty when
nothing is new or the check fails, and its height is kept, so nothing moves. The check runs once for each
base while the app's page is open, after a scan that already runs, and again after "Scan now". Opening a
base starts no scan.

<a id="old-trash"></a>
**Old trash** (app only, `views/app/Trash.jsx`, BL53,
[ADR-47](../decisions.md#adr-47-the-app-may-empty-old-trash)). One row, only when `trash.old` finds files
that have been in the trash for longer than the base's limit. "Empty…" asks a question with the number of
files, then "Delete N files" calls `trash.empty_old` with the batches that were counted; "Keep" leaves them.
Nothing is deleted without that second click, and nothing brings the files back.

**Analysis panel** (app only, `views/app/Analysis.jsx`). "Analyse the documents", beside "Scan now",
opens it at `#/<kb>/dashboard/analyse`; so do the analysis suggestions (`tct analyze`) and an entry
in the list of journeys of the Conversations screen.

1. **Choose** an excerpt (`L2`) or the full documents (`L3`). Without an active provider that has a key,
   the panel sends the user to the settings.
2. **Prepare:** `kb.analyze` with `embedded: true`. Nothing is sent to the model.
3. **Agree:** the documents to read, the tokens, the price at the user's price if set, and the counts
   left out (`blocked`, `failed`, `skipped`, `duplicate`, `current`). Nothing is sent before "Start". The
   `failed` and `skipped` counts open the [documents to read by hand](#documents-to-read-by-hand-bl46).
4. **Run:** `runtime.serve` with `budget_tokens` = the estimate, so the run stops at twice that or at
   the cap. The panel shows the progress, and "Stop" calls `job.cancel`; if that call fails, the user
   can press it again.
5. **Report:** how it ended, the documents read, not finished and left, the tokens and price spent, and
   "Go on" when the run did not end by itself (`stopped` is not `done`).

The jobs run in the daemon: on coming back, or after a reload while one runs, the panel finds them.
An analysis prepared elsewhere (it may serve a placement) shows its progress only. The dashboard
leaves `analyze` and `runtime_serve` jobs out of its job lines in the app.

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
  `app` token (bound to no base), kept in `sessionStorage`. So a reload keeps the session. An open page
  renews it every minute, also after a restart of the daemon, so it does not expire while it is open
  ([renewal](daemon-cli.md#the-app-phase-37-al1), BL57). An old link says "run `tct app` again".
- **Window.** On Windows the app has one window of its own; the next launch shows its screen there
  ([`tct app`](daemon-cli.md#tct-app)).
- **Calls** go to `POST /api/call/<method>` as the user (actor `app`), limited to `APP_METHODS`.
- **Routes** are `#/<kb_id or ->/<screen>/<object>`. The screens are the `SCREENS` registry of
  `views/app/screens.js` (`{id, area, component, needsKb}`, and `tab: false` for a screen with no
  tab). A header base picker
  lists the bases `kb.list` knows (those that still exist), and a screen that needs a base waits for
  `kb.open` of the route's base.
- **Built screens.** *Plans* lists draft and previewed plans (`plan.list`) and the newest proposed
  policy, and opens them in the existing plan or policy view; the plans the user rejected are in a
  fold, for they do not wait any more. With nothing to approve, a button starts the filing journey. The
  page of an applied or partly applied plan has an **Undo** button (`plan.undo`; a refusal is shown on the
  page). Only the app has it: a view inside a conversation, or opened from a link, cannot undo, which is a
  user-only command. *Reviews* lists the identity sheet
  ("What this base is", first), one entry for the bundles (the batch review), the capitalisation choices, placement
  runs (from `kb.log`) and the
  [documents to read by hand](#documents-to-read-by-hand-bl46), and
  opens the existing review or batch view. In the batch of bundles, "Compare" opens one bundle, and Back
  returns to the batch. After a validation moves files, these two views follow the job and offer **Undo**
  (`views/shared/Moved.jsx`). A placement run shows how many of its documents
  still wait; a run whose documents are all in newer runs is in a fold. A long group shows its first
  eight rows, so that the buttons stay near when a conversation unrolls the whole view. *Taxonomy* embeds the taxonomy editor; with no taxonomy yet, a button starts the taxonomy journey. *Bases*, *Dashboard* and *Journal* are built in AL2a
  and *Settings* with the profile editor in AL2b (see [Seven screens](#seven-screens-app-01)); no
  placeholder is left. The dialogue screen is built in AL12; `SCREENS` is now bases, dashboard,
  dialogue, plans, taxonomy, reviews, journal, explore (no tab), settings (the dialogue needs a base).
- **First run.** When `settings.get` shows no language, the app shows the [setup
  wizard](#the-setup-wizard-al5b). Until a language is chosen, it uses the one of the browser.
- **Adapter.** `appTransport` gives a view the same envelope through the session, polls every 30 s, and
  has no conversation to tell. `onData` returns a stop function, which `useView` calls when the user
  leaves the screen.

### Documents to read by hand (BL46)

*Code: `views/app/ByHand.jsx`, `core/commands/by_hand.py`. Route `#/<kb>/reviews/hand`, in the app only.*

- **The list** (`doc.by_hand`, user only): the documents below `L3`, one for each content, those that could not be read
  first. Set-aside, missing and `_archive/` documents are left out. At most 500; it is read once, so it does
  not move under the user.
- **The reason** of each: the failure of the reader (`encrypted`, `corrupt`, `too_large`, `unsupported`, ...),
  `no_text` (opened, nothing in it), `no_result` (a model was offered it twice without a result), else `weak`
  (read, but not enough).
- **One document at a time:** "Open the file" (`doc.open`), then the fields of the profile, filled with what
  telcontar has (`doc.get`) and saying where each value comes from. "Save and next" sends every filled field
  as `human` (`doc.set_metadata`), so it outranks a model's reading. "Skip" saves nothing.
- **`doc.open`** is for the user only: a model never opens a window. It refuses programs and scripts (see the
  [security model](../../security-model.md)), and answers `not_supported` when the computer has nothing to
  open files with. Not proven on Windows.

### Browsing the graph (BL56, a trial)

*Code: `views/app/Explore.jsx`, `graph.names` in `core/commands/subgraph.py`. Route `#/<kb>/explore`, in the app
only, reached from the dashboard ("Browse the graph (trial)").*

- **Search** a concept, a person or an organisation by name or alias (case and accents are ignored). The
  first 50 matches are listed.
- **Open** one: it is the middle of the subgraph view, and the view's panel says what it is. A click on a
  neighbour makes it the new middle. The breadcrumbs go back.
- **Limits.** The way is lost on a reload. Events, documents and folders are reached as neighbours but not
  searched.

### The setup wizard (AL5b)

The steps and their rules are those of `tct setup` ([Integration &
deployment](integration-deployment.md#setup-wizard-int-06)). *Code: `views/app/Setup.jsx`.*

- **When.** At the first run, and from the button of the Settings screen (`#/-/settings/setup`).
- **Questions:** the language, which the rest of the wizard then speaks; the AI runtimes found and not
  yet connected; on Windows, the right-click menu of Explorer (ticked until it is installed, then shown
  as there); a model of the user's own (an empty key keeps the stored one); the local models that the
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
  Finishing opens the dashboard of the base of the answers (`kb_id` in the job's result); without one,
  a run started from Settings goes back to Settings.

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
| `model.py` | the model client, the check request, the `reasoning_effort` retry, the rate-limit waits |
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
- **Rate limits (BL58).** On a 429 that comes before any token, the client waits and sends the request
  again: the provider's `Retry-After`, else 10, 20, 40, then 60 s each time, at most 300 s in all for one
  request; a longer wait is an error at once. Requests that share the model (the documents of an analysis)
  wait together. A spent quota is not waited for, and the OpenAI SDK's own 429 retries are off. A cancel
  works during a wait, and the job shows the wait in [`waiting`](daemon-cli.md#jobs-plans-and-trash).
  `runtime.check` does not wait.
- **Tools.** The in-process server is the only source of tools (`tool_error_behavior="failed"`). Whatever
  name the MCP session gives, the calls run as `mcp:tct-embedded-job` or `mcp:tct-embedded-chat`.
- **Skills** are those of the other runtimes. They load through the deferred `Capability` of Pydantic AI:
  the model sees the name and the description, and loads the body when it needs it.
- **Dependencies.** `pydantic-ai-slim[mcp]==2.84.0` and `openai` are core dependencies, imported only
  when the runtime runs. The pin is exact; `tests/agent/test_contract.py` runs on each bump. fast-agent
  is the alternative if the MCP client of Pydantic AI lags behind.

### Headless runs

`runtime.serve` serves a worklist as a job. `tct analyze --run` and `tct ventilate --llm` start it. The
parameters, the refusals and the `ServeReport` are in [Daemon & CLI](daemon-cli.md#the-embedded-runtime).

- **The code serves the batches, not the model.** `driver.serve` calls `worklist.next` and does one fresh
  agent run per document. Its instructions are the skill of the journey (`tct-analyse-document` or
  `tct-ventilate`) and what the skill says to read first, and it has only the tools of that journey
  (`kb_read` is not one of them):

    | Worklist | Tools |
    |---|---|
    | `L2` | `doc_text`, `doc_set_metadata` |
    | `L3` | these, and `graph_query`, `graph_upsert`, `ku_upsert` |
    | `P2`, `P3` (placement) | `doc_text`, `placement_set` |

- **Read once per worklist.** For `L2` and `L3`, the profile: `document_types`, `fields` (without
  `importance` and `version`) and `body`; `L3` adds `concept_types`, `roles` and `ku_types`. For
  placement, the categories of the run's taxonomy version (`id`, `name`, `parent`, `definition`,
  `unless`). In the instructions, this costs no request per document.
- **Why one run per document.** A run per batch sends every document read so far again with each request,
  so its cost grows with the square of the batch. One run per document keeps the cost linear.
- **A few at once.** The first document of a run is read alone, then up to `[runtime] parallel` at once
  (`config.toml`, default 4, 1 to 8; no screen). All share one MCP session. A batch ends before the next
  begins. In a trial with a fake provider that takes 0.3 s an answer (`sirh` S, a limit of 200,000 tokens,
  15 documents), 4 at once took 7.0 s against 14.8 s, with the same tokens per document. No real provider
  has been measured yet (Gate G6).
- **Estimate.** `(requests − 1) × input_tokens + requests × items × (3,500 + reference) + output_tokens`,
  with 3 requests per document (8 at `L3`). The 3,500 tokens cover the skill, the server instructions and
  the tool schemas (about 3,450 measured at `L2`). `reference` is the real length of the profile or the
  categories that each request sends (characters / 4).
  `kb.analyze` with `embedded` puts the figure (`runtime_tokens`) and its price (`runtime_price_usd`) in
  the job's estimate; `tct analyze --run`, `tct ventilate --llm` and the app's panel use them.
- **Limit.** The job stops at twice the agreed estimate, or at `cap_tokens`, whichever is lower. Run the
  command again to go on. The limit counts the tokens of the documents in flight, and near it fewer run
  at once.
- **Progress and cancel.** The job counts the documents done out of those in the worklist, the failed
  ones included, each once. A cancel is checked all along the run, at least every 0.2 s while documents
  are in flight: they are stopped, what they spent is counted, and the job ends `succeeded` with `stopped`
  `cancelled`.
- **Errors.** A document that the model cannot finish, or that loops past its own request limit, is
  counted in `failed`, once whatever the number of tries; the worklist offers it again and the run goes
  on. `items` counts the documents the model is done with, the failed ones included; a document that a
  stop cut is in neither. An error of the provider (outage,
  refused key, spent quota) starts no other document and stops the run with `stopped` `error` and the
  report of what was spent; a rate limit that outlasts the waits does the same with `rate_limit`. A
  document that a stop cut off (cancel, limit, provider) gets its reading back, so stops never leave it
  out; one whose request the provider rejected does not.
- **Price.** It is the price that the user gave for the provider, never one shown as verified.

### Dialogue

`runtime.chat` runs one turn as a job. Its text, tools, views and questions come as events. The
parameters, the events and the `ChatReport` are in [Daemon & CLI](daemon-cli.md#the-embedded-runtime).

- **Start.** Without `chat_id` a new chat starts. `prompt` starts from a journey (`ask`, `check`,
  `discover`, `taxonomy`, `ventilate`, `bundles`, `capitalise`, `profile`): the turn opens with that prompt, and the
  user's text is its extra instructions. That text may be empty for every journey but `ask`; the
  conversation then shows the journey's title as the user's words.
- **What the turn is told** (`chat.INSTRUCTIONS`): it is the assistant of the app's Conversations screen; the
  base is chosen and open, so it leaves `kb` out and never asks for it; before a question about telcontar
  itself, it loads the skill `tct-help` and names only the screens and commands listed there (menu and
  settings in the app's language, the screens of the base in the base's); it says that it did something
  only when a tool did it, offers to go on only when a step would change something, and answers briefly.
- **The turn** has all the tools of the MCP server. It stops at 30 requests or at `cap_tokens`. A turn
  cut by a limit is not kept in the history, because its last tool call has no answer. Each message the
  model writes in a turn is its own paragraph, in the stream, the result and the kept conversation.
- **Rate limit that lasts.** The job fails with `model_unavailable`, `data.reason` `rate_limited`. The
  conversation keeps the messages of the turn (every tool call has its result), so the user can say "go
  on".
- **Views.** A tool that opens a view gives the browser link, as for any client without views.
- **Profile draft.** A `profile.check` that passes has no page of its own: it travels as the view
  `{view: "profile", id: "draft", draft: {header, body, digest}}`, in the event and the kept turn. A turn keeps
  the last one. "Open the profile" fills the editor with it; it then stays as unsaved text (see the
  profile editor above), and only the user's Save writes it.
- **Questions.** A form of the server goes to the user and waits for `runtime.answer`, 15 minutes at
  most; then it is cancelled. For example, `plan_apply` sends its approval form: the user accepts, and
  the plan is approved with `via` `elicitation`.
- **History.** Each conversation is a file, `TCT_HOME/kbs/<id>/chats/<chat_id>.json`: what the user said
  and saw, and the messages the model needs to go on. The model sees the last 10 whole turns. The files
  hold document text (tool results), so they stay in the user's local state, never in `.tct/`.
  `runtime.chats` lists the last 30, and first those with a turn running, a new conversation whose file
  is not written yet included; `runtime.chat_get` gives one back, with its running turn. Nothing
  removes a conversation but `tct uninstall --all --remove-data`. *Code: `telcontar/core/chats.py`.*
- **Events for a page that polls.** `runtime.chat_events {chat_id, since}` returns the events from
  `since` on, and `next`. The buffer keeps the last 20 chats and 5,000 events per chat. A page that falls
  further behind misses text, but the result of the job has the whole answer. All the events of a turn
  are in the buffer before its job ends.

### The dialogue screen (AL12)

The screen is named "Conversations" ("Gespräche" in German); its route, ids and skill stay `dialogue`.
A text box, a "Start from" list (the user's text only, or one of the eight journeys), Send and New chat.
The list of journeys also has "Analyse the documents", which opens the dashboard's [analysis
panel](#shared-views-app-02) instead of starting a turn.
While a turn runs, "Stop" calls `job.cancel`, and during a rate limit the line says how long telcontar
waits (the analysis panel says it too).
It needs a base. *Code: `views/app/Dialogue.jsx`, `SchemaForm.jsx`.*

- **The composer.** Ctrl+Enter (Cmd+Enter on a Mac) sends and Enter adds a line. The shortcut is shown
  beside Send, but not on a narrow or touch screen. With no text, Send starts a journey other than `ask`;
  otherwise the page asks for the question or the text.

- **A turn.** The page polls the job and the events every 400 ms. It shows the text as it comes, the
  tools used, a button for each view that the turn opened, and at the end the tokens and the cost at the
  user's price. It says so when a turn stopped at its limit, or when another one runs on this base.
- **Views** open their own screen; the subgraph opens in place, with a Back button. A link in the answer
  to a view of the local page opens the same screen. Any other address stays text: a document can make a
  model write one.
- **Address.** A conversation is at `#/<kb>/dialogue/<chat_id>`; a new one gets it with its first turn.
  A journey name in the same place (`#/<kb>/dialogue/discover`) preselects that journey instead. So the
  browser's Back returns to the list, and a reload keeps the conversation.
- **The list.** Without an id, the screen starts a new conversation and lists the past ones; a row whose
  turn runs says "Answering now". In a conversation, "All conversations" stays in sight under the header,
  and it and New chat lead back to the list.
- **Leaving** a conversation does not stop its turn. Opening it again shows it as it was, follows the
  running turn and shows a question that waits.
- **Back to the conversation.** A screen reached from a conversation, on the same base, has this button;
  it stays while the user remains on that screen.
- **A decision** (a taxonomy validated, a plan approved or rejected) leaves its sentence in the text box
  of the last open conversation only: the user sends it, because a turn is paid.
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
