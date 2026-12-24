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

## Backlog (not scheduled)

*(From the specification's sections 6.7, 11, annex C and the register. Move an item into a numbered phase to schedule it.)*

- Not checked at Gate G6 (the user skipped the run, 2026-12-24): with a real provider, the time and the refusals with `[runtime] parallel` 1 and 4 (AN12), and the assistant's answers on the app and on a profile (AN5, AN7); on a Windows PC, the folder dialog in front of the browser, the Explorer menu offered by the setup, a base in a protected folder.
- OneNote (issue #80, ADR-43 accepted 2026-12-24): today the user exports sections to Word or PDF. Reading `.one` files is taken up when the occasion comes; the ADR lists what a proof of concept must show first (licence, both storage formats, the reader process on Windows x64 and ARM64).
- Review leftovers of Phase 39 (ponytail review, 2026-12-24):
  - The estimate ignores the size of the profile or of the categories sent with each request (`RUNTIME_OVERHEAD_TOKENS`, `telcontar/core/budget.py`): too low with a long one, so the run stops at `limit`. Add the length of `driver.reference` when `embedded`.
  - `failed` counts a document twice when it fails twice, and `served_lines` (`telcontar/cli/commands/analyze.py`) promises that "the next run tries again", which is false after two readings. Count document ids, and drop the promise.
  - The "allow this folder" panel stays above another base (`refused`, `views/app/App.jsx`): clear it when the screen changes too.
  - `views/app/Analysis.jsx`: a Stop that fails cannot be tried again (`stopping` stays true); the keyboard focus is lost in an analysis found again.
  - `telcontar/mcp/server.py`: the `shortcut:` comment of `WAIT_POLLS` sits above `JOB_WAIT_SECONDS`.
- Two slow tests fail (seen on 2026-12-24, before Phase 39 too): `test_the_discovery_samples_covers_and_survives_a_restart[M]` counts 1,989 documents where it allows 1,940; `test_twenty_starts_stay_near_the_budget` has a median of 2.2 to 2.5 s for 2 s in the dev container.
- Windows ARM64, `relate-db`: no `win_arm64` wheel on PyPI, so a plain install fails there (alpha: the procedure is on the installation page). Wait for the upstream wheel, else build it and ship it in or beside the bundle (AM3) (user decision, Gate G3).
- Windows, other-user refusal of the daemon named pipe: proven at each run of `ci-windows.yml` (a second local account, on Windows Server x64); not repeated on a client PC (Gate G5: one account on the laptop).
- One tab for the app (Gate G5 second run, R-03): `tct app` and the right-click menu open a new browser tab each time. A program cannot bring a browser tab to the front, and a page cannot either without a click in it. The way is a window of our own (pywebview in the packages, one instance that the next launch reuses).
- Windows 11 modern right-click menu (Gate G5 second run, R-03): the entry is under "Show more options". The first level needs an `IExplorerCommand` DLL in a signed MSIX package, so code signing first (ADR-20).
- Mistral Vibe Work (Gate G5 second run, R-02): it takes remote MCP servers only (HTTPS). It would need an HTTP transport, authentication and a public address for a server that reads local files: an ADR on the "all local" principle first.
- Presentation video of telcontar (Gate G5, R-11): the user gives the instructions later.
- `plan.apply` speed on Windows: 1707 moves took 15 minutes on the x86 work PC, 8 ms a move on Linux (Gate G4 first run). Done for 2.0.0 (2026-12-24, Gate G5 D-02): the undo journal stays open, and only the steps that crash recovery needs are flushed to the disk. On Linux, 400 moves went from 1.83 s to 1.35 s, with 40 % fewer flushes. **Not measured on Windows**: time a large plan there before any more work.
- First `search` of a session takes minutes on `sirh` M (Gates G3 and G4). To measure again: the index work of 2026-12-22 (`search_row`) removed the slow part of an index refill.
- Performance, the change of architecture (user decision, 2026-12-22; measurements, target, steps, risks and acceptance in `docs/developer/v2/performance-backlog.md`), in this order (P1 is AN13):
  - P2: load the CLI commands on demand (0.73 s before a command starts, 0.39 s possible). Small.
  - P3: the MCP server inside the daemon, `tct mcp` as a light relay (80 MB and 2.3 s a session today). Large, high risk: a Windows proof of concept and an ADR first.
  - P4: MinHash signatures in Rust, only if they take more than half of a `bundle.candidates` run on a real base (19 % on the synthetic corpus).
- Plan view, drag and drop in the Claude Desktop frame does not work (Gate G4 second run, R-03); the keyboard path does. The rest of the plan view lines was closed on 2026-12-24: documents are grouped by the folder that receives them.
- Claude Desktop install is laborious (Gate G4 second run, R-00): Store version config path, menus that differ from the docs; consider a Desktop extension bundle (`.mcpb`) installed in one click.
- MCP forms in Claude Desktop (Gate G4 second run, R-04): the only form tried failed; find why (Claude Desktop's `mcp-server-telcontar.log`). Trust writes outside the views (`graph_upsert` validated, `placement_set` human, `doc_set_metadata` human, `bundle_upsert` validated, `contradiction_resolve`) still depend on forms.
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
