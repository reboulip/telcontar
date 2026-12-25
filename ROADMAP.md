# Roadmap

Finished phases are in [docs/ROADMAP-ARCHIVE.md](docs/ROADMAP-ARCHIVE.md). This file holds the open work: the
phase in progress, then the backlog.

*Conventions:*
- *Specification: [Telcontar 2.x — Spécifications initiales](https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q) (French). Developer pages: [docs/developer/v2/](docs/developer/v2/index.md) (overview, [decisions](docs/developer/v2/decisions.md), [architecture](docs/developer/v2/architecture.md), `specs/`). **Sprint planners and forecasters: read the spec pages an item cites before planning it.***
- *Each phase is one sprint. It ends with an **acceptance item** that turns its criteria into tests, on synthetic corpora only (ADR-22).*
- *◆ Gates are user validation points: an unchecked `[gate]` item at the end of a phase, with a checklist block. `/dev-pipeline` never implements one; its phase stays active until the user ticks it and fills its Outcome. A gate may amend later items.*

---

## Phase 39 — The assistant in the app, guided analysis, Windows setup and docs (2.1.0)

*(From the first issues on 2.0.0 and 2.0.1, triaged on 2026-12-24, with the backlog items that touch the same code. Causes marked "read in the code" were not reproduced: write the failing test first. Specs: `specs/app-runtime.md`, `specs/mcp-surface.md`, `specs/profiles.md`, `specs/integration-deployment.md`.)*

**The assistant can work (bugs first)**

- [x] AN1 · Read tool for the base's resources: one read-only MCP tool that returns what `tct://kb/{view}` serves (`profile`, `taxonomy`, `readme`, `glossary`, `memory`, `check`, `policy`), through the same core calls. Today the embedded runtime gets tools only (`build_toolset`, `telcontar/agent/runtime.py`), so the skills stop at "read `tct://kb/profile`". Skills, prompts (`telcontar/mcp/prompts.py`) and server instructions (`telcontar/mcp/strings.py`, < 400 tokens each) name the tool as the way without resources; the "paste the profile" sentence goes. Add it to the `TOOLS` of `telcontar/agent/driver.py`, so that `tct analyze --run` and ventilation see the types and the taxonomy. Document it in `docs/reference/mcp-tools.md` (drift test). [#89]
- [x] AN2 · `doc.set_metadata` refuses a `type` that is not in the profile, with the valid ids in the error (`_problem`, `telcontar/core/commands/doc_write.py`), for every source, `human` included. [#89]
- [x] AN3 · A batch served and never read does not use up its documents: `worklist.next` counts an offer when it serves (`telcontar/core/commands/analyze.py`), and after `MAX_OFFERS` the document is `skipped`. Count the offer when a fragment of the item is read (`doc.text`), and keep a bound for a batch asked again and again without a read. (read in the code) [#89]
- [x] AN4 · Tests through the embedded runtime's own tools: L2 and L3 on a `generic` base, in the dialogue and with `runtime.serve`, with the fake provider and only what `build_toolset` gives. The scripted runtime reads the resource directly, which hid the bug. (requires: AN1, AN2, AN3) [#89]
- [x] AN5 · The assistant knows the app: the chat turn tells the model that it runs in the app, on a base that is open (never ask for its path), and a help skill loaded on demand maps each user action to its screen and its command: the profile editor, approve a plan, undo, empty the trash, set the provider, start an analysis. Screen names in en, fr and de come from `views/shared/strings/`. It says an analysis goes on only when documents progress, else what blocks and what to do. A test checks that every screen, button label and `tct` command it names exists. [#91]
- [x] AN6 · Profile draft, read-only tool: returns the header schema and the base's own profile (`profile.get`), and checks a draft with the checks of `profile.save` (`local_profile`, the machine policy), each error with its place. It writes nothing. [#90]
- [x] AN7 · "Prepare a profile" journey: a skill and a prompt that start from the identity sheet and a sample, extend a shipped profile and write only the differences. The checked draft opens in the profile editor of the app, filled in; the user saves (`profile.save` stays user-only). The next analysis uses the new types. (requires: AN1, AN6) [#90]

**Conversation**

- [x] AN8 · One paragraph per message: a new text part after a tool call starts on a new line. `say()` in `telcontar/agent/chat.py` glues the parts together; put the break there, so that the stream, the final text and the kept conversation agree. [#87]
- [x] AN9 · Composer (`views/app/Dialogue.jsx`): a journey starts with no text (also `runtime.chat` and the prompts, when a journey is given; free text still needs words, and "Ask" needs a question); Ctrl+Enter (Cmd+Enter) sends, Enter keeps its new line; the shortcut is shown. [#85]

**Guided analysis**

- [x] AN10 · `runtime.serve` reports its progress (documents done out of the worklist's total, with the failed ones), through `JobContext.progress`. [#88]
- [x] AN11 · Analysis in the app: start L2 or L3 from the dashboard and from the dialogue's list of journeys; preparation, estimate (tokens, price when known), the user's agreement, then `runtime.serve`. A progress bar, cancel, and the end report; leaving the screen and coming back finds the running job. The new methods go into `APP_METHODS`. (requires: AN1, AN10) [#88]
- [x] AN12 · Parallel model calls: `driver.serve` runs one document after the other. First a measured trial, end to end, on `sirh` S with a fake provider that waits, then (at Gate G6) with a real one: time, tokens, rate-limit answers, budget overrun, order of the writes. If it holds, a small fixed number of documents at once; the token limit counts the runs in flight, cancel stops them all, and a provider that refuses stops the run. If not, write why in `specs/app-runtime.md`. The outcome also says whether separate calls save tokens. (requires: AN4, AN10) [#88]
- [x] AN13 · Reads that do not load the whole base (P1 of `docs/developer/v2/performance-backlog.md`): each document of an analysis calls `doc.text`, which reads every row. Steps 1 to 3 of that page, with its "done when"; step 4 (`kb.status`) only if a measurement asks for it.

**Windows and setup**

- [x] AN14 · Explorer menu in the setup: `tct setup`, its answer file (`explorer`) and the app's wizard offer the right-click menu on Windows, ticked by default, listed among the changes before they are made, recorded for `tct uninstall`; nothing is shown on other systems. Reuse `telcontar/install/explorer.py`. The installation page says how to add and remove it with the CLI (`tct install explorer`), in three languages. [#83]
- [x] AN15 · Folder picker in the app (asked in issue #84): choose the folder of a new base in the system's dialog instead of typing its path; the text field stays.
- [x] AN16 · Protected folders, a base that exists already (issue #84): when `tct.exe` has lost its permission, a scan or a plan ends on `internal` or `os_error`. Say `write_refused` there too, with the same "allow" button.

**Documentation and clean-up**

- [x] AN17 · Docs languages: `site_url` is missing in `mkdocs.yml`, so the home page links to `/fr/` instead of `/telcontar/fr/` (404). Set it, make the language selector easy to see, and check in CI that the language links of the built site exist, developer pages included. [#82]
- [x] AN18 · Translate the reference pages (`docs/reference/mcp-tools.md`, `docs/reference/profile-schema.md`) into French and German; the drift test covers the three files. The developer pages stay in English. (requires: AN1, AN6, AN17) [#82]
- [x] AN19 · OneNote, study only (issue #80): local notebooks or online ones; reading `.one` files, an export by OneNote (docx, PDF), or online access, against ADR-19 and the "all local" principle; libraries, licences, Windows only or not. The outcome is an ADR with a recommendation, and no code. Post it on the issue, which stays open.

- [x] AN20 · Phase 39 acceptance: the criteria of issues #89, #90, #91, #88, #87, #85, #83 and #82 as tests, with the fake provider. (requires: AN4, AN5, AN7, AN8, AN9, AN11, AN12, AN14, AN17, AN18)
- [x] AN21 · ◆ Gate G6 — release 2.1.0: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G6 — release 2.1.0
>
> - With a real provider, on a real folder in the `generic` profile: start an L2 then an L3 analysis from the app, follow the bar, cancel once and go on. Compare the time with and without parallel calls (AN12).
> - In the dialogue: "how do I activate a profile?" gets the right screen in the first answer; "prepare a profile for this base" leads to a draft that you save in the editor.
> - On Windows: a fresh install offers the Explorer menu; the folder picker opens; a base in a protected folder gives a clear message.
> - On the published site: switch languages from the home page and from a developer page.
> - End of the 1.x maintenance, once the docs without links to `maint/1.x` are published: put the annotated tag `maint-1.x-final` on its last commit (`b449ef9`, a fix that `v1.3.0` does not have), then delete the branch, locally and on GitHub. The migration code stays in the product.
>
> **Outcome:** closed 2026-12-24 by the user, without the test run of this block: "no need for a full acceptance run, you can prepare the release". ADR-43 (OneNote) is accepted. What was not checked by hand is in the backlog ("Not checked at Gate G6").

---

## Phase 40 — Navigation, review and renaming without friction (2.2.0)

*(From issues #92, #94, #95, #96 and #97, triaged on 2026-12-24, with the backlog items that touch the same code. Causes marked "read in the code" were not reproduced: write the failing test first. Specs: `specs/app-runtime.md`, `specs/mcp-surface.md`, `specs/integration-deployment.md`, and ADR-40 for the renames.)*

**Navigation of the app**

- [x] AO1 · Full pass over the app's journeys with Chromium (issue #95), on a synthetic corpus with the fake provider: first setup, new base, analysis, question, an old conversation, a plan approved then undone, profile, settings, change of base; also the browser's Back button, a reload, the keyboard alone and 390 px. Note what works and what does not, with captures and the number of clicks; then a critical analysis of each improvement (gain, cost, risk, what not to do). Post it on the issue. The user keeps, postpones or rejects each one, with the reason; what is kept becomes an item of this phase. No product code here.
- [x] AO2 · Way back in the app: from a conversation, a visible control returns to the list of conversations (`views/app/Dialogue.jsx`); "Back to the conversation" (`views/app/App.jsx`) shows only when the user comes from one. A conversation has its own address, so the browser's Back returns to the list and a reload keeps it; a conversation whose first turn still runs is in the list (kept after AO1). The "allow this folder" panel (`refused`, `views/app/App.jsx`) is cleared when the screen or the base changes. (requires: AO1) [#95]
- [x] AO3 · The journeys (`JOURNEYS`, `views/app/Dialogue.jsx`) are offered on the dashboard too, from one shared list; the "Dialogue" screen is named "Conversations" in en and fr, "Gespräche" in de (user decision, 2026-12-24), in the docs and in the `tct-help` skill. (requires: AO1, AO2, AO6) [#95]
- [x] AO15 · A new base added from the app is opened by its folder: "Add and scan" fails since 2.0.0, because `views/app/Bases.jsx` opens it by an id that nothing has recorded yet (reproduced in AO1; the test hides it with a fake `kb.open`). The setup ends in the base it created, not on the list of bases. (kept after AO1) [#95]
- [x] AO16 · The empty "Plans" and "Filing" screens have a button that starts the journey they talk about; the page of an applied plan has an "Undo" button. (kept after AO1; requires: AO3) [#95]
- [x] AO17 · An unsaved profile is kept when the user leaves the screen (`views/app/Profile.jsx`); the next step "Analyse the N new documents" no longer counts the documents already analysed (`_suggestions`, `telcontar/core/commands/status.py`). (kept after AO1) [#95]
- [x] AO4 · Analysis screen and report (review leftovers of Phase 39): a Stop that fails can be tried again and the keyboard focus is kept in an analysis found again (`views/app/Analysis.jsx`); `failed` counts document ids, a document cut by a stop is not counted as read, and `served_lines` (`telcontar/cli/commands/analyze.py`) no longer promises another try; the estimate adds the length of `driver.reference` when `embedded` (`RUNTIME_OVERHEAD_TOKENS`, `telcontar/core/budget.py`).

**Dashboard map**

- [x] AO5 · The documents at the root of the base get their own box in the map and their row in the table, also when the base has no folder. `layout` (`views/dashboard/treemap.js`) leaves them out on purpose and returns nothing below two rows. `kb.status` gives the reliability of these documents. [#92]
- [x] AO6 · Switch the map between the number of documents and the number of knowledge units, shown only when the base has units; `kb.status` gives the units per folder, the root included. (requires: AO5) [#92]

**Claude Desktop**

- [x] AO7 · Tools before resources: the prompts (`telcontar/mcp/prompts.py`), the server instructions (`telcontar/mcp/strings.py`, < 400 tokens each), the tool descriptions (`telcontar/mcp/server.py`) and the skills name `kb_read` first and `tct://kb/<view>` as the other way; the same for `tct://doc`, `tct://concept`, `tct://bundle` and `tct://job` where a tool already gives their content. The runtimes page says how to approve telcontar's tools once for all, and the Claude Desktop install steps give the config path of the Store version and the current menu names (Gate G4, R-00), in three languages. Move the `shortcut:` comment of `WAIT_POLLS` to its line in `server.py`. [#94]
- [x] AO8 · Review view (`views/review/BatchReview.jsx`): the proposed folder is preselected; accepting it or picking another one only ticks the row; nothing is saved and the list does not move before the single button at the bottom, which says what it does ("Confirm 12 placements"), then what comes next. The "File" button of the row goes; a row without a proposal is ticked when a folder is picked; the documents that the policy leaves to the user are shown as waiting, not as filed (`review_get`); the group boxes and "select all" stay. Same gestures for capitalisation and bundles, and in the app (`views/app/Reviews.jsx`). Tests: no gesture on a row saves; both gestures tick it. [#96]
- [x] AO9 · One review view per placement run, opened when the run is ready to review: `placement_set` opens it again at each batch today (`telcontar/mcp/server.py`; read in the code). `capitalise_set` has the same defect and the same fix. The skill and the prompt follow. Test: a run in several batches shows one view. (requires: AO7, AO8) [#96]

**Renaming by convention**

- [x] AO10 · ADR-44 and the core rule: a naming convention can be approved alone, without a taxonomy (`structure` becomes optional, `telcontar/core/policy.py`), by the user only. A plan made only of renames that follow it is a decision already taken, as in ADR-40: it needs no other approval, except in `always` mode or under a stricter machine policy. For renames only, a field filled by a model counts from `rename_min_confidence` (`VERIFIABLE_SOURCES`, `telcontar/core/conformance.py`). A plan that mixes renames and moves keeps today's rule: every operation must conform, a rename on model-read fields included. `{type}` gives the label of the type in the language of the base, not its id. A policy approved before this change does not get wider without a new approval. Tests: a name that differs from the convention, or that rests on a missing field or one below the threshold, is never applied without approval. (user decisions, 2026-12-24) [#97]
- [x] AO11 · Rename journey, the core and the CLI: `naming.apply` renames by the approved convention and reports, `policy.propose` gives the examples, `tct rename`. (requires: AO10) [#97]
- [x] AO18 · Rename journey, for the assistants and the app, on AO11: the assistant proposes a convention with before / after examples from the base, the user approves or corrects it, telcontar renames. The plan stays internal (journal, undo) and is not shown. The report says how many files are renamed, which are left aside and why, the least sure names, and how to undo. A taken name gets a suffix; `tct undo` gives all the old names back. The `tct-check` skill proposes the convention instead of a "rename plan". User docs in three languages. (requires: AO9, AO11) [#97]
- [x] AO12 · `tct ventilate` and `placement_plan` also rename the documents they file, with the approved convention, in the same plan: this is how documents added later get their name. A document whose fields are missing or not sure enough is filed and keeps its name. (requires: AO10, AO18) [#97]

**New documents and map** *(asked by the user on 2026-12-25)*

- [x] AO19 · `tct ventilate` gives the new documents their conventional name even when it cannot file them, or when their fields came after they were filed; `tct rename` stays the command for the whole base. (requires: AO12) [#97]
- [x] AO20 · After a filing, `tct ventilate` and the `ventilate` journey complete the registers exported before with what the new documents add (`kb.export`, `refresh`); a register edited by hand, or exported into a folder of the base, is only reported, with its number of missing lines. The command says how many new documents are not analysed.
- [x] AO21 · The dashboard map is browsed folder by folder, with the mouse on the map and with the keyboard in the table, and a path to go back; the titles take several lines. (requires: AO6) [#92]

- [x] AO13 · Phase 40 acceptance: the criteria of issues #92, #94, #95, #96 and #97 as tests, with the fake provider. Time a large plan of renames in `ci-windows.yml` and write the figure in the performance backlog page: `plan.apply` took 15 minutes for 1707 moves on a Windows PC at Gate G4, and its fix of 2026-12-24 was never measured there. (requires: AO2, AO3, AO4, AO6, AO7, AO9, AO11, AO12, AO15, AO16, AO17, AO18)
- [x] AO14 · ◆ Gate G7 — release 2.2.0: light user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G7 — release 2.2.0
>
> - In Claude Desktop (Claude Work): reading the base asks for no approval, or only once for all (#94); a filing in several batches shows one review view, and only the bottom button saves (#96).
> - In the same session: make an MCP form fail and keep `mcp-server-telcontar.log` (backlog, "MCP forms in Claude Desktop").
> - Optional, at the same time: the points "Not checked at Gate G6" of the backlog.
>
> **Outcome:** closed 2026-12-25 by the user, without the test run of this block: "no need for a manual gate, go for the release". What was not checked by hand is in the backlog ("Not checked at Gate G7").

---

## Backlog (not scheduled)

*(From the specification's sections 6.7, 11, annex C and the register. Move an item into a numbered phase to schedule it.)*

- Apply the naming convention to the whole base without a terminal (user request, 2026-12-25): today only `tct rename` does it (`naming.apply`). A small button on the dashboard, such as "Apply the naming convention", shown only when a convention is approved and documents do not follow it (`survey`, `telcontar/core/commands/naming.py`, gives the count); the result says how many files are renamed or left aside, and offers Undo. The assistant gets the same as an MCP tool; ADR-44 says today that no tool is `naming.apply`, so update it.
- Not checked at Gate G7 (the user skipped the run, 2026-12-25): in Claude Desktop, how often reading a base asks for approval (#94) and one review view for a filing in several batches (#96); on a real base, the names and the registers after `tct ventilate`. The screenshots `dashboard.png`, `dialogue.png` and `plan.png` of the docs show the screens of 2.1.
- Not checked at Gate G6 (the user skipped the run, 2026-12-24): with a real provider, the time and the refusals with `[runtime] parallel` 1 and 4 (AN12), and the assistant's answers on the app and on a profile (AN5, AN7); on a Windows PC, the folder dialog in front of the browser, the Explorer menu offered by the setup, a base in a protected folder.
- OneNote (issue #80, ADR-43 accepted 2026-12-24): today the user exports sections to Word or PDF. Reading `.one` files is taken up when the occasion comes; the ADR lists what a proof of concept must show first (licence, both storage formats, the reader process on Windows x64 and ARM64).
- Two slow tests fail (seen on 2026-12-24, before Phase 39 too): `test_the_discovery_samples_covers_and_survives_a_restart[M]` counts 1,989 documents where it allows 1,940; `test_twenty_starts_stay_near_the_budget` has a median of 2.2 to 2.5 s for 2 s in the dev container.
- Windows ARM64, `relate-db`: no `win_arm64` wheel on PyPI, so a plain install fails there (alpha: the procedure is on the installation page). Wait for the upstream wheel, else build it and ship it in or beside the bundle (AM3) (user decision, Gate G3).
- Windows, other-user refusal of the daemon named pipe: proven at each run of `ci-windows.yml` (a second local account, on Windows Server x64); not repeated on a client PC (Gate G5: one account on the laptop).
- One tab for the app (Gate G5 second run, R-03): `tct app` and the right-click menu open a new browser tab each time. A program cannot bring a browser tab to the front, and a page cannot either without a click in it. The way is a window of our own (pywebview in the packages, one instance that the next launch reuses).
- Windows 11 modern right-click menu (Gate G5 second run, R-03): the entry is under "Show more options". The first level needs an `IExplorerCommand` DLL in a signed MSIX package, so code signing first (ADR-20).
- Mistral Vibe Work (Gate G5 second run, R-02): it takes remote MCP servers only (HTTPS). It would need an HTTP transport, authentication and a public address for a server that reads local files: an ADR on the "all local" principle first.
- Presentation video of telcontar (Gate G5, R-11): the user gives the instructions later.
- First `search` of a session takes minutes on `sirh` M (Gates G3 and G4). To measure again: the index work of 2026-12-22 (`search_row`) removed the slow part of an index refill.
- Performance, the change of architecture (user decision, 2026-12-22; measurements, target, steps, risks and acceptance in `docs/developer/v2/performance-backlog.md`), in this order (P1 is AN13):
  - P2: load the CLI commands on demand (0.73 s before a command starts, 0.39 s possible). Small.
  - P3: the MCP server inside the daemon, `tct mcp` as a light relay (80 MB and 2.3 s a session today). Large, high risk: a Windows proof of concept and an ADR first.
  - P4: MinHash signatures in Rust, only if they take more than half of a `bundle.candidates` run on a real base (19 % on the synthetic corpus).
- MCP forms in Claude Desktop (Gate G4 second run, R-04): the only form tried failed; find why (Claude Desktop's `mcp-server-telcontar.log`, not collected at Gate G7). Trust writes outside the views (`graph_upsert` validated, `placement_set` human, `doc_set_metadata` human, `bundle_upsert` validated, `contradiction_resolve`) still depend on forms.
- Capitalisation agreement 0.518 on `sirh` M with Claude (Gate G4 second run): contextual and no_value are confused both ways; review the value guidance.
- Discovery: one correction round cost 210 tool calls on `sirh` M (Gate G4 first run); bound it.
- `sirh` M truth, payroll history years: a document dated 12 November 2026 still says three years while the truth says five replaced three (Gate G4 first run, R-05 Q3); check the generator's dates.
- winget manifest for the unsigned Windows package: needs a published stable URL and an external review, so it comes after the 2.0.0 release (moved out of AM3).
- Review leftovers of Phase 38 (ponytail review, 2026-12-20; the rest was fixed on 2026-12-21):
  - Machine policy: an untrusted policy file (owner or folder not an administrator's) is ignored with a note in Settings, not fatal. Failing closed instead would let any other user of a shared machine stop telcontar for everyone by planting a file: decide only if an audit asks.
  - Windows: the key last-write stamp of the policy registry key, the folder-owner check and the registry-subkey refusal are written but run only in the next Windows CI run.
  - Release: the `mcpb` packer has 6 `npm audit` advisories in its dependencies (build time, our own manifest): review at each `mcpb` release.
  - Tests (need the user's approval): `test_the_app_wizard_applies_the_plan_it_showed_and_keeps_the_key_out_of_jobs` fails on Windows with `PermissionError` (reads a file the daemon holds); the Phase 38 pruning review lists 7 redundant tests, no coverage loss.
- Code signing of Windows builds through SignPath Foundation, and the MSIX package with it. The application was refused on 2026-11-29: the project is not yet adopted widely enough. Apply again when adoption has grown; the steps are in the SignPath setup checklist of `specs/integration-deployment.md` (ADR-20, Q-17).
- Review of the SDK v2 workarounds (error codes, subscriptions, approval path, startup) at each SDK release; keep the list current (D-02).
- Retry `pydantic-ai-skills` if the package is patched and starts on Windows (D-05).
- Windows ARM64: LadybugDB has no extensions for `win_arm64` (upstream issue LadybugDB#560); revisit LadybugDB there when they appear (D-14).
- Own export and quantisation of the tier-0 models (was AH4b): export, int4/q8 quantisation, fidelity test against fp32, hosting, manifest swap with a new producer string, threshold re-fit on S.
- Local inference tier 1 (small local LLM for extraction and graph population via llama.cpp / Ollama / LM Studio) — scope cut from 2.0, see ADR-14.
- Semantic search (vector index in the graph engine or sqlite-vec), Q-20.
- Continuous feeding: watched drop box with automatic ventilation and a digest of proposals (MEC-17).
- Scheduled health check; handover file; expected-documents completeness check; final-archiving preparation; save points (metadata snapshots before/after each structuring operation).
- Nested bases composing search, graph and dashboards (MEC-20).
- Merging a bundle into a consolidated document (Q-11).
- MSI per machine if not done.
- Export of metadata into documents (Office custom properties / XMP `tct:` prefix, SharePoint columns) as an approved plan operation.
- Docling for complex PDFs, tables and OCR.
- Remote sources through their MCP servers (MediaWiki, EDMS), read-only first — annex C, ADR-19.
- Jev (TypeSafe) as an optional classifier stage if a server-side endpoint is ever accepted (Q-05, Q-13).
