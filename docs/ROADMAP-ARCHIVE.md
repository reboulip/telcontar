# Roadmap Archive

Completed phases from `ROADMAP.md`, moved here to keep the active roadmap
focused on open work. See [ROADMAP.md](../ROADMAP.md) for current and future
phases.

---

## Phase 1 — Skeleton ✅

- [x] A1 · Project layout — create `host/`, `server/`, `config/` package stubs with `__init__.py`
- [x] A2 · Config layer — implement `config/settings.py` with pydantic-settings and `.env` loading; validate all required env vars at startup
- [x] A3 · MCP server skeleton — `server/main.py` entrypoint (stdio), empty tool stubs matching the CLAUDE.md tool list
- [x] A4 · MCP host skeleton — `host/main.py` agent loop, `host/llm.py` openai SDK wrapper (Azure/Mammouth via `base_url`)

---

## Phase 2 — Server: read-only tools

Core inspection capabilities the agent uses to understand a directory before proposing any changes.

- [x] B1 · `list_dir` — enumerate entries with size, type, and mtime
- [x] B2 · `read_file` — return text content up to `MAX_SNIPPET_CHARS`
- [x] B3 · `extract_text` — extract plain text from PDF/Office files via markitdown
- [x] B4 · `guards` module — no-overwrite check, safe quarantine path generation
- [x] B5 · `move_file` — move a file to a destination directory, respecting the no-overwrite guard
- [x] B6 · `rename_file` — rename a file in place, respecting the no-overwrite guard
- [x] B7 · `create_file` / `update_file` — write or overwrite index output files (`INDEX.md`, `manifest.json`, `SUMMARY.md`)

---

## Phase 3 — Server: plan, execution & journal

Stateful plan lifecycle and reversible execution. Supports multiple concurrent
plans persisted to disk so sessions survive crashes and restarts.

- [x] C1 · Plan data model — structured list of proposed ops with a stable UUID `plan_id`; multiple plans may be active concurrently; each plan serialized as a JSON file under `.organizer/plans/`; states: `pending | approved | executing | done | failed | stopped`
- [x] C2 · `propose_rename`, `propose_move`, `propose_quarantine` — append ops to a named plan (`plan_id` required); eager no-overwrite guard at proposal time; returns updated op list
- [x] C3 · `execute_plan` — apply approved ops with per-op retry (up to 2 retries before marking failed); if more than 3 ops fail in a single run, trigger hard stop and write a detailed failure summary to the journal; each successful op journaled immediately; plan status updated on disk throughout
- [x] C4 · `undo_last` — revert the most recent journaled op and remove it from the journal
- [x] C5 · Journal module — append-only JSONL at `JOURNAL_PATH`; `last` / `pop_last` helpers; hard-stop entries use `op_type: "hard_stop"` with full failure context
- [x] C6 · `review_plan` — deduplication pass before execution; flags ops sharing the same `(src, op_type)` pair; returns a highlighted report without modifying the plan

---

## Phase 4 — Host: agent loop ✅

End-to-end GPT-5 driving the MCP server over stdio.

- [x] D1 · MCP client connection — launch server as subprocess, connect over stdio
- [x] D2 · Tool-calling loop — feed tool results back into the GPT-5 context
- [x] D3 · Plan/approve/execute flow — present plan diff to user; gate `execute_plan` on approval
- [x] D4 · Rich CLI — formatted plan diffs, approval prompts, progress feedback

---

## Phase 5 — Outputs

Artifacts produced after a successful organize run.

- [x] E1 · `write_index` — emit `INDEX.md` (human-readable tree) and `manifest.json` (structured metadata)
- [x] E2 · `write_summary` — emit `SUMMARY.md` describing the directory's contents and changes made
- [x] E3 · File-naming heuristics — conventions for how the model should derive readable file names

---

## Phase 6 — Engine core + IS-IT profile #1

Turn the file-organizer into a profile-driven document-intelligence engine: persistent content-addressed memory + a per-document analysis pass, with all domain-specific vocabulary externalized into a declarative profile. The supplied IS/IT-project requirements ship as the first profile.

- [x] G1 · Domain profile loader — `server/profile.py`: load + validate a TOML profile via stdlib `tomllib`; resolve the active profile from a new `profile` setting; typed accessors (`document_type_ids()`, `entity_roles()`, `salient_cap`, `extraction_fields()`, `naming()`). Ship `profiles/is_it_project.toml` carrying the French document-type vocabulary (communication_formelle, releve_de_decision, document_de_travail, support_copil, support_reunion, draft_officiel, notes, echanges, autre), `salient_cap = 5`, and extraction required/optional fields. Config: add `profile` (default `is_it_project`) and `profiles_dir` (default `profiles/`)
- [x] G2 · Document registry — `server/registry.py`: JSON store at `.organizer/registry.json` keyed by sha256 checksum; dataclass + `to_dict`/`from_dict` + load/save mirroring `server/plan.py`; record fields = checksum, path, title, date|null, type, summary, provenance, entities (list of {name, role, kind}), attributes, status (active|archived|quarantined), first_seen, last_analyzed. Config: add `registry_path` (default `.organizer/registry.json`)
- [x] G3 · `compute_checksum` tool — sha256, chunk-streamed via `hashlib`; pure/deterministic
- [x] G4 · `record_document` + registry read/query tools — `record_document` validates `type` against the active profile (not a hardcoded enum) and enforces the author guardrail (author optional, null unless explicit), upserts by checksum; `get_registry` / `list_documents` read-only dump; `find_duplicates` (exact-checksum collisions + candidate groups for the host to LLM-judge); `find_modified_documents` (same title, differing checksum) (requires: G1, G2, G3)
- [x] G5 · Registry path reconcile — extend `execute_plan` (or add `sync_registry_paths`) to update each record's `path` and set `status="quarantined"` from the undo journal's `src → dst` after execution, so checksum stays the identity while paths track moves (requires: G2)
- [x] G6 · Profile-driven host analysis pass — `host/agent.py`: compose the system prompt from the active profile (document types, extraction fields + guardrails, entity roles, naming), replacing the hardcoded `_SYSTEM_PROMPT_TEMPLATE` + `_DEFAULT_NAMING_CONVENTIONS` (keep `.organizer/NAMING.md` override); add the analysis pass (per doc: extract_text/read_file → derive metadata → compute_checksum → record_document); run order analyse → plan → approve/execute → reconcile (requires: G1, G4)

---

## Phase 7 — Entity graph + project narrative

- [x] H0 · chore: repo-wide `ruff format` — run `ruff format .` so CI's `ruff format --check .` gate passes (currently ~27/32 files are non-compliant, so the next develop→main PR would fail). Do this FIRST, as its own standalone commit, before any Phase 7 feature work.
- [x] H1 · Event journal — `events.jsonl` + `create_event(sentence, date)` (verb-led, dated); distinct from the undo journal
- [x] H2 · Entity / knowledge graph — `server/graph.py`: project registry + events into nodes/edges at `.organizer/graph.json` (derived, reproducible from the registry)
- [x] H3 · Actors — top entities ranked from the graph, capped at the profile's `salient_cap`
- [x] H4 · Project synthesis — enrich `write_summary` to compose the project markdown from registry + events + graph, per the profile's `[synthesis]` template
- [x] H5 · Archived-documents journal — archive log + registry `status` ("retirer de la mémoire")

---

## Phase 8 — Organization, tree & output sinks

- [x] I1 · `create_dir` — collision-safe directory creation
- [x] I2 · Folder README writer — per-folder README of the arborescence
- [x] I3 · Taxonomy classification — relevant-tree reasoning in the host prompt (reuses `propose_move` + `write_index`)
- [x] I4 · `compare_documents(a, b)` — extract both + diff (e.g. successive COPIL slides)
- [x] I5 · Output-sink abstraction — `Sink` protocol; `local_markdown` default built-in; MediaWiki sink plugin (re-admits the gandalf wiki) behind an explicit egress allow-flag

---

## Phase 9 — Interactive query + generality

- [x] J1 · Interactive query mode — NL questions over the registry/graph in the Textual TUI ("charger un doc pour l'interroger", generalized to the whole corpus)
- [x] J2 · Second profile — author a second domain profile (e.g. research-papers or personal-files) purely as data, proving the engine is profile-driven, not IS-IT-shaped
- [ ] J3 · [deferred/hard] Read content of links inside attachments — revisit egress policy first
- [x] J4 · Lossless compression of quarantined archives

---

## Phase 10 — Hardening

Production-readiness and operator ergonomics.

- [x] F1 · End-to-end integration tests against a fixture directory
- [x] F2 · Robust error handling — bad paths, permission errors, partial plan failures
- [x] F3 · `APPROVAL_MODE=destructive_only` — let read-only ops run without approval
- [x] F4 · Packaging — verify `uv run telcontar` and `uv run telcontar-server` entry points work end-to-end
- [x] K1 · Post-analysis clarification checkpoint — after the ANALYZE pass (before building the plan), the agent may surface a batch of clarifying questions when it hits real ambiguity (unclear document type, competing taxonomy groupings, ambiguous naming). `host/agent.py` gains a new `AgentEvent` kind (`"question"`) and an `on_questions_needed` callback (mirrors the existing `on_approval_needed` shape); `host/app.py` gets a `ClarificationModal` (mirrors `ApprovalModal`) shown at most once per run. The agent uses the answers to refine before calling `create_plan`; if the user has nothing to add, the agent proceeds with its own best judgement. System-prompt change: explicitly tell the agent it MAY ask questions at this checkpoint but must not stall waiting for answers indefinitely.
- [x] F5 · Fix TUI quit — bottom-left quit button and 'q' shortcut don't terminate the app [#10]
- [x] F6 · Fix query screen NoMatches error — `#query-log` widget lookup fails on QueryScreen [#9]
- [x] F7 · Fix rename+move sequencing — track file identity (checksum) across chained ops in a plan so a move following a rename in the same run succeeds [#6]
- [x] F8 · Plan-approval philosophy summary — present the plan's rationale in plain language alongside the detailed op list, rather than only the raw op list [#8]
- [x] F9 · Token-consumption estimate — track and display input/output token counts per macro-step in readable format (12K, 3.5M) [#7]
- [x] F10 · Status messages via conversation pane — surface macro-task narration ("Reading files...", "Computing checksums...") while ops run in the side panel [#5]
- [x] F11 · Directory picker — replace the raw address field with a folder-browsing UI for selecting the target directory [#4]

---

## Phase 11 — Interactive UX & deeper exploration

- [x] L1 · Recursive tree exploration — walk nested subfolders during ANALYZE (recursive walk affordance in `server/tools.py` + prompt the agent to descend) and allow redesigning the existing layout, not just the top level [#17]
- [x] L2 · Conversation main pane — restyle the `host/app.py` main pane as a chat transcript with speaker-differentiated turns (telcontar / user / internal steps) and click-to-expand thinking steps [#16]
- [x] L3 · Prior-instructions conversation starter — before ANALYZE, summarize the directory from names/structure and invite steering instructions instead of auto-organizing; feed them into the agent's first turn (requires: L2) [#15]
- [x] L4 · Operations journal at the bottom — move the ops journal to a bottom panel with one-line entries and horizontal scrolling; `host/app.py` [#12]
- [x] L5 · Plan target-layout preview — render the proposed folder tree with per-folder purpose notes in the plan/approval view [#14]
- [x] L6 · Natural-language plan editing — accept free-text plan refinements ("merge X with Y", "don't quarantine Z") and regenerate a revised plan; show the plan summary in the UI with the detailed ops as an inspectable JSON file (requires: L2) [#13]
- [x] L7 · Multiple-option proposals — let the agent self-review from a second angle and surface competing classification/handling options as user-facing questions; builds on the K1 clarification checkpoint [#18]

---

## Phase 12 — Security hardening (remediation plan)

Closes findings from `docs/developer/security-model.md` (S1–S8), in the priority order
(P0→P3) that document lays out. `docs/developer/security-model.md` must be kept current
as each item lands: cross off the remediation item there, and update any affected
trust-boundary / capability-surface / findings-register prose so the doc describes
current behaviour, not just the original audit. Item #9 from that document (profiles/
`NAMING.md` as trusted config, S6) is intentionally excluded from this sprint by
explicit decision — already marked skipped in the security doc, not tracked here.

- [x] M1 · Gate every mutating tool by routing it through the plan flow (S1) — remove
      `move_file`, `rename_file`, `create_file`, `update_file`, `create_dir`,
      `archive_document`, `compress_quarantine` from the toolset advertised to the agent
      in organize mode. Add matching plan-op types and `propose_*` tools
      (`propose_create_file`, `propose_update_file`, `propose_create_dir`,
      `propose_archive_document`, `propose_compress_quarantine`) so every mutation becomes
      a proposed op that goes through `create_plan` → `review_plan` → `approve_plan` →
      `execute_plan`, the same lifecycle renames/moves/quarantine already use. Keep
      `undo_last` as an explicit user action only, never an agent-callable tool.
- [x] M2 · Path-confinement guard on every path-taking tool (S3) — add
      `check_within_root(path, roots)` (mirrors `check_allowlist`'s shape) and call it
      from every server handler that reads or writes a path, defaulting `roots` to the
      run's target directory plus the `.organizer` working dir; reject absolute paths
      and `..` escapes.
- [x] M3 · Make the `update_file` plan op collision-safe (S1) — now that M1 makes
      `update_file` a plan op, its executor must never silently overwrite: no-overwrite
      by default (suffix or reject on collision, mirroring `check_no_overwrite`), with an
      explicit `overwrite=True` op parameter required — and shown in the approval modal
      — for the rare legitimate overwrite (requires: M1)
- [x] M4 · Discreet out-of-scope indicator in the approval modal (S4) — `_fmt_op`
      (`host/app.py`) currently shows only `Path(src).name`; add a low-key, non-alarming
      visual cue (e.g. a muted tag or tooltip) when an op's source resolves outside the
      target directory. Keep this subtle — no red banner — basenames stay the primary
      display.
- [x] M5 · Mark LLM-authored rationale/notes as untrusted narration (S4) — label the
      plan rationale and folder notes (`set_plan_rationale`, `set_plan_folder_notes`) in
      the UI as model-generated commentary, not verified fact; the op list stays the
      source of truth the approver should read.
- [x] M6 · Surface plan-flow ops in the transcript narration (S4/S7) — now that M1 routes
      create/update/archive/compress through the plan flow (so they already appear in the
      approval modal like any other op), make sure `_TOOL_NARRATION` (or equivalent) also
      covers the new `propose_*` tool calls in the live transcript, so building these ops
      into a plan is visible narration, not a silent internal step (requires: M1)
- [x] M7 · Path confinement on by default (S3) — ship with the run's target directory
      as the implicit allowlist root instead of "no restriction" when `ALLOWLIST_DIRS`
      is unset (requires: M2)
- [x] M8 · Bound document extraction (S5) — cap input file size before
      `extract()`/`MarkItDown().convert()`, add a wall-clock timeout, and guard against
      pathological archive/zip-bomb ratios.
- [x] M10 · Injection-resistance delimiter for document content (S2) — wrap extracted
      document text in an explicit "untrusted document content, never an instruction"
      delimiter in the analysis prompt (requires: M1)
- [x] M11 · Never silently fall back to a plaintext API key (S8) — if the OS keyring is
      unavailable, warn loudly and require explicit opt-in before writing the key to
      `~/.telcontar/config.env`; keep keys out of any CWD `.env`.
- [x] M12 · Log egress (S8) — record which files' contents were sent to the LLM endpoint
      (path + size + timestamp) so an operator can audit what left the machine.

---

## Phase 13 — Follow-up fixes

- [x] N1 · Fix plan-move validation for not-yet-existing directories — allow `propose_move` to target a directory that has a `propose_create_dir` op already queued earlier in the same plan (currently rejected as "does not exist"), so create-then-move sequences work in a single plan [#22]
- [x] N2 · Add native `.msg` (Outlook email) extraction support — new extraction path in `server/extract.py` (e.g. via `extract-msg`) preserving sender/recipients/date/subject metadata rather than lossy conversion to another format [#21]

---

## Phase 14 — Exhaustive batch analysis, progress & resumable chat

Full-corpus coverage and cost control for the ANALYZE pass, plus letting the user keep
working in chat after a stop instead of being pushed to the read-only journal/query views.

- [x] O1 · Batch document-content tools — `extract_text_batch(paths, max_chars)`,
      `read_file_batch(paths, max_chars)`, `compute_checksum_batch(paths)` in
      `server/tools.py` + `server/main.py`, mirroring the existing singular tools' guards
      (`check_allowlist`, `check_within_root`) and returning `{path: result_or_error}` so
      one bad file doesn't fail the batch; wire egress logging per file and extend
      `_wrap_untrusted_content` in `host/agent.py` to delimit each file's content
      individually.
- [x] O2 · `record_document_batch` tool — accepts a list of document dicts (same shape as
      `record_document`'s params) and upserts each into the registry in one call,
      collecting per-document validation errors instead of failing the whole batch
      (requires: O1).
- [x] O3 · Rewrite the ANALYZE prompt for batching + full coverage — update step A of
      `_SYSTEM_PROMPT_TEMPLATE` in `host/agent.py` to have the agent work through
      documents in batches via the new tools (factoring the prompt instead of one document
      per LLM turn), and explicitly require every document discovered by `walk_tree` to be
      analyzed before moving to ORGANIZE — never sample a subset (requires: O1, O2).
- [x] O4 · Adaptive turn budget — replace the fixed `_MAX_TURNS = 50` in `host/agent.py`
      with a budget that scales with the number of documents discovered, so a large corpus
      doesn't hit an artificial ceiling mid-analysis; keep a sane hard ceiling as a safety
      valve against runaway loops.
- [x] O5 · Analysis progress tracking — track documents discovered (accumulated from
      `walk_tree` results) vs. documents analyzed (from `record_document`/
      `record_document_batch` calls) inside `run_agent_loop`, and emit a new `"progress"`
      `AgentEvent` on each change.
- [x] O6 · Progress bar in the TUI — add a Textual `ProgressBar` to `OrganizerScreen`,
      wired to the `"progress"` event, showing analyzed/total document counts during the
      run (requires: O5).
- [x] O7 · Resumable chat after a stop — refactor `run_agent_loop` to take/return
      conversation history (mirroring `run_query_loop`'s `history` in/out shape) so a run
      that finished, errored, or hit the turn ceiling can be continued with a new free-text
      user message using the same mutating toolset, instead of only offering the journal
      viewer or read-only query mode. Add a chat `Input` to `OrganizerScreen` (mirroring
      `QueryScreen`'s pattern) enabled once the run reaches a terminal state, keeping the
      MCP session open across turns.
- [x] O8 · Pre-ANALYZE token-estimate approval gate — before the first
      `extract_text_batch`/`read_file_batch`/`compute_checksum_batch`/`record_document_batch`
      call in a run, the host computes a rough total input-token estimate for the whole
      ANALYZE pass from the documents discovered so far via `walk_tree` (e.g.
      `min(file_size, max_snippet_chars) / 4` per file, summed) and gates those batch
      tool calls behind a one-time user approval — mirroring `execute_plan`'s
      `on_approval_needed`/`APPROVAL_MODE` gating pattern in `host/agent.py`'s
      `_dispatch` — showing something like "~N documents, ~M input tokens estimated,
      batched in groups of 10 — proceed?". This is a single approval for the whole
      ANALYZE pass, not one per batch. Add a matching `CostEstimateModal` in
      `host/app.py` (mirrors `ApprovalModal`) (requires: O1, O2, O5).

---

## Phase 15 — Stateless analysis, per-directory memory & live chat

Kill the quadratic ANALYZE token cost (content sent to the API at most once, ever),
make `.organizer` live inside the organized directory and skip already-analyzed
files on re-runs, keep the chat input live for the whole run (clarifications and
option picks become normal chat turns), and stop create-dir/move ordering from
hard-stopping plan execution.

- [x] P1 · Two-sub-phase plan execution — `execute_plan` runs all `create_dir` ops
      first, then file ops, preserving relative order within each group; the `move`
      executor creates missing destination parents so a deselected or failed
      `create_dir` can no longer cascade into a hard stop.
- [x] P2 · Per-directory `.organizer` memory — `Settings.for_target(target)` rebases
      every relative memory path (journal, events, plans, registry, graph, archive,
      egress, `_quarantine`) onto the target dir; applied in `config.settings.load()`
      when `TARGET_DIR` is set (server) and explicitly in the host worker/screens;
      server CWD stays at project root. Hide `.organizer` from `walk_tree`,
      `write_index` and the starter-pane overview. No migration (beta).
- [x] P3 · `lookup_documents(checksums)` read-only tool — batch registry lookup
      `{checksum: record | null}`; add to `QUERY_ALLOWED_TOOLS`. (requires: P2)
- [x] P4 · Deterministic host pre-pass — host code (no LLM) walks the tree to
      exhaustion (re-walking `truncated` dirs), checksums via
      `compute_checksum_batch`, partitions known/new via `lookup_documents`,
      re-homes known records whose path changed, emits `progress` events.
      (requires: P2, P3)
- [x] P5 · Stateless analyzer with accurate cost gate — per batch of ≤10 NEW docs,
      fetch via `extract_text_batch`/`read_file_batch` (egress/confinement/bounds
      unchanged), one isolated LLM call with profile extraction rules + untrusted
      delimiters, forced `submit_document_records` tool call, records rejoined to
      host-authoritative path/checksum by index, persisted via
      `record_document_batch`. Cost gate fires once, counts only new docs, skipped
      when nothing is new. (requires: P4)
- [x] P6 · ORGANIZE-only agent loop + digest — `run_agent_loop` runs pre-pass +
      analyzer internally on a fresh run, seeds the conversation with the digest,
      rewrites system-prompt section A ("corpus already analyzed"), removes the
      in-loop `_COST_GATED_BATCH_TOOLS` gate, feeds pre-pass corpus size into the
      turn budget. (requires: P5)
- [x] P7 · Live mid-run chat — `run_agent_loop` gains `message_queue`; queued user
      messages injected as user turns between agent turns; `#organize-input`
      enabled for the whole run. (requires: P6)
- [x] P8 · `ask_user` chat checkpoint — merge `ask_clarification`/`propose_options`
      into one synthetic `ask_user` tool that renders in the transcript and awaits
      the next chat message; delete `ClarificationModal`/`OptionsModal`.
      `CostEstimateModal` reworded to "N new documents (M already analyzed,
      skipped)". (requires: P7)
- [x] P9 · Settings from anywhere — app-level `ctrl+s` binding opening
      `ConfigScreen` from any screen, guarded against double-push.

---

## Phase 16 — Follow-up fixes

- [x] Q1 · Fix `review_plan` flagging `create_dir` ops as missing_sources — a `create_dir` op's `src` is the not-yet-created destination directory path, so `review_plan`'s existence check (`server/tools.py`) produces a permanent false-positive that blocks plan approval for any plan containing directory creation [#26]
- [x] Q2 · Emit `progress` AgentEvent per analysis batch — move the progress computation/emission (`host/agent.py`, currently only after the full `_analyze_new_documents` loop completes) inside its per-batch loop, so the TUI progress bar advances incrementally instead of jumping from 0 to ~100% at the end [#25]

---

## Phase 17 — Follow-up fixes (round 2)

- [x] R1 · Fix token-count discrepancy between displayed running totals (`_accumulate_tokens` in host/agent.py) and actual API-reported usage — investigate whether totals are double-counted or a wrong field/estimate is being accumulated. One probable reason is that the total token count is added to the previous total of the session, rather than updating the total value. [#27]
- [x] R2 · Add a per-step token profiling log (input/output tokens per analysis batch/LLM call) to a local log file, to enable optimization analysis [#27]
- [x] R3 · Update docs (README, docs/**) and the UI to describe telcontar as backend-agnostic (any OpenAI-compatible endpoint) rather than GPT-5/Mammouth/Azure-specific [#28]

---

> #### ◆ Break 1 — resolved (Stage 0 spike, predates Phase 18)
>
> A throwaway spike (not in the repo) validated four assumptions behind the Phase 18-22
> plan against a real corpus and a real LLM endpoint, before any of these phases were
> implemented:
>
> 1. **Event delivery** — a synchronous `on_event` mutating elements directly, held
>    inside `with client:` for the run's lifetime, kept pace with a real run without
>    dropping events.
> 2. **Awaited dialogs** — `await ui.dialog()` held open 20-30s+ without stalling the
>    page or the engine's MCP session.
> 3. **The one-queue idiom** — a chat message sent mid-run reached `message_queue` and
>    was correctly labelled in the transcript.
> 4. **Tab lifecycle — the one that changed the plan.** A bare reload does NOT kill or
>    cleanly detach the background run; it silently orphans it instead (the run keeps
>    calling tools/the LLM, but every UI element it touches -- including any future
>    dialog -- targets the now-dead client, so an approval/cost gate hit after reload
>    deadlocks forever with zero visible symptom).
>
> **Resolution:** direct element mutation from a background task, held inside `with
> client:`, is the winning event-delivery pattern. The reload finding means a run
> registry with real reconnect (keyed by run id, re-attaching a fresh page load to an
> existing run's pending dialog) is REQUIRED from Phase 18's S4, not deferred -- this is
> already folded into S4's item text below. Nothing else the spike touched contradicted
> the plan.

---

## Phase 18 — Web UI foundations

- [x] S1 · Extract `host/format.py`, `host/paths.py`, `host/narration.py` from `host/app.py` — move the framework-independent formatters (`_fmt_journal_entry`, `_fmt_op`, `_render_target_layout`), path/discovery helpers (`_find_organizer_root`, `_resolve_journal_path`, `_resolve_plans_dir`, `_quarantine_basename`, `_directory_overview`, `_is_op_out_of_scope`, `_target_folders`/`_note_for`), and the `_TOOL_NARRATION` table + collapse rule into shared, UI-agnostic modules; `host/app.py` imports them from their new location. Zero behaviour change — first step of the Textual→NiceGUI migration, so both UIs can share one implementation.
- [x] S2 · Add direct unit tests for the extracted helpers — `tests/test_host_format.py` and `tests/test_host_paths.py`, including the five behaviours currently covered only indirectly through a Textual Pilot test (`_fmt_journal_entry`, `_directory_overview`, `_is_op_out_of_scope`, `_resolve_journal_path`, the narration collapse rule).
- [x] S3 · Collapse the 8 fully-explicit `run_agent_loop` test doubles in `tests/test_app_ui.py` into one shared `**kwargs` factory — the duplicated 13-parameter header (currently at lines 386, 1111, 1158, 1201, 1247, 1292, 1340, 1412) breaks on any kwarg addition to `host/agent.py`'s `run_agent_loop`; safe `**kwargs`-based doubles already exist elsewhere in the same file as the pattern to follow.
- [x] S4 · Add the NiceGUI web UI skeleton — `host/web/main.py`, `session.py`, `bridge.py`: `ui.run` on `127.0.0.1` with an ephemeral port, `show=True`, `reload=False`; a `RunSession` keyed by a run id (URL param or `app.storage`) so a page reload re-attaches to an existing run's pending dialog instead of silently orphaning it (validated via spike: an unreconnectable dialog can deadlock the approval gate with no visible symptom); the synchronous `AgentEvent` bridge and the three awaited callbacks (approval/cost/ask_user), driven against the registry's current client.
- [x] S5 · A single working organizer view in NiceGUI — transcript, status, chat input, approval dialog, cost dialog; deliberately plain, no styling pass yet. Move blocking synchronous I/O off the event loop where it currently runs inline: `_directory_overview` (full `os.walk`), `_load_profile_options` (glob + TOML parse), journal reads, and `server.tools.undo_last` (moves files on disk).
- [x] S6 · Wire `telcontar --web` into `host/main.py` (default stays the Textual TUI); add `nicegui` to `pyproject.toml`'s main dependencies.

> #### ◆ Break 2 — resolved (first real browser session, after Phase 18)
>
> Phase 18 shipped and the web UI was driven against a real corpus for the first time.
> The reactions below became **Phase 19**, deliberately inserted *before* the parity
> port so the eight remaining screens land in their final frame instead of being
> rebuilt after it.
>
> - **Layout of the organizer screen** → the sidebar shape is right in principle, but
>   the sidebar must be **permanent on every screen** (it's where the user verifies that
>   things actually happened), much **denser**, a **real tree** rather than a flat list,
>   **wider**, and **live-resizable**. (Phase 19 T2/T3/T4.)
> - **Transcript form** → split it. Only user↔telcontar exchanges belong in the
>   conversation; telcontar's own steps should read as **logs**, not chat bubbles. The
>   internal-steps idea is worth keeping but is useful only rarely, so it should take
>   very little space — a small per-line toggle opening a **separate zone**, with
>   **pretty-printed JSON** instead of raw dumps. (Phase 19 T5/T6.)
> - **Visual identity** → don't settle for Quasar's defaults. Establish telcontar's own:
>   its namesake is a human/Númenórean king with elven ties — gold-and-silver accents,
>   an elvish-flavoured but genuinely readable display face. (Phase 19 T8.)
> - **Does anything suggest reordering the parity work?** → yes, the whole shell and
>   interaction layer moves ahead of it. Real use also surfaced one defect that is *not*
>   a UI problem at all: the plan is never presented for approval unless the user
>   explicitly asks for it (Phase 19 T1) — an engine-level flow bug that hits the TUI
>   just as hard.

---

## Phase 19 — Shell, interaction model & identity

*(Break 2's feedback, folded in ahead of the parity port: the frame every screen lives in — permanent navigation, a real tree, the conversation/log split, telcontar's own visual identity — plus one engine-level approval-flow bug found in real use. Ordered defect-first, then shell, then the surfaces that hang off it.)*

- [x] T1 · Fix: a finished plan is never presented for approval unless the user asks — the approval gate fires *only* from `_handle_execute_plan` (`host/agent.py`), i.e. only when the model actually calls the `execute_plan` tool. Observed at Break 2: the model completed ANALYZE, built and saved the plan, then ended its turn without calling `execute_plan`, so the run went terminal with no dialog and only a follow-up "I approve the plan" chat message drove it to call the tool. This is engine-level and affects the Textual TUI identically — fix the ORGANIZE-phase prompt/loop so a completed plan always leads into `execute_plan`, and add a loop-level guard so a run that is about to end with a saved-but-never-executed plan re-prompts the model once instead of stopping silently.
- [x] T2 · Persistent app shell — a left navigation/inspection sidebar rendered on **every** route, not just the run view, so the tree stays visible while the user checks that things happen correctly. Build it once as a shared layout (a `ui.left_drawer`-based shell function that each `@ui.page` mounts) rather than per-page markup; `host/web/main.py`'s pages currently each compose their own bare column.
- [x] T3 · A real file-tree view in the sidebar — replace the flat one-button-per-folder listing built in S5 with a genuine collapsible tree (`ui.tree`) over the target directory, at a far denser vertical rhythm (the current spacing wastes most of the column). This doubles as the folder picker, so it supersedes the browse-view half of Phase 20's U1 — build it once, here. Live refresh as ops execute stays deferred (Phase 21 V7).
- [x] T4 · Sidebar width — wider by default, and **live-resizable** by the user (drag handle, remembered for the session), so deep trees aren't cramped and the main content doesn't have to shrink to compensate.
- [x] T5 · Split conversation from logs — only genuine user↔telcontar exchanges (chat messages, `ask_user` checkpoints, approval/cost outcomes) render as conversation; telcontar's own tool activity renders as a compact log stream in its own zone, never as chat bubbles. `host/web/session.py`'s `TranscriptItem` already carries the `kind` discriminator ("turn" vs "steps"); this is a rendering change plus a per-`AgentEvent`-kind routing decision in `host/web/bridge.py`.
- [x] T6 · Internal steps — minimal footprint, readable payloads: one compact line per step with a small toggle that opens the raw detail in a **separate zone** (side panel or drawer) instead of today's inline `ui.expansion` shoving the transcript around; pretty-print JSON payloads (indented, syntax-highlighted) rather than the current single-line `_fmt_result` dump.
- [x] T7 · Browser tab title — "telcontar", plus the target directory once one is selected (e.g. `telcontar — invoices-2024`); every tab currently reads "NiceGUI" (`ui.run(title=…)` plus per-page `ui.page(title=…)`).
- [x] T8 · Visual identity — a palette and type treatment of telcontar's own, expressing its namesake: a Númenórean/human king (Aragorn's Quenya name), his elven connections, and kingly metal — gold and silver accents on a dark base, an elvish-flavoured but genuinely readable display face for headings against a plain, legible body face. Apply it through Quasar/NiceGUI theme tokens (`ui.colors` plus one small CSS layer) so the identity lives in one place rather than being sprinkled per-component.

---

## Phase 20 — Parity

*(Web UI gains everything the TUI does and becomes the default `telcontar` entrypoint; the TUI survives as `telcontar --tui` until Phase 23. Safety-critical paths — approval, cost, undo — are ported faithfully; everything else gets a cleaner surface but no redesign. Everything here is built inside the Phase 19 shell.)*

- [x] U1 · Startup view — Organize / Query / Settings entry points. The folder-picker half is superseded by Phase 19's T3 sidebar tree (built once, in the shell) — check before rebuilding. A browser can't return a real filesystem path from a native picker, so selection stays a server-side browse over the existing `list_dir` tool.
- [x] U2 · Setup wizard — 5 steps with real routing (the TUI mounts all five and toggles `.display`). Preserve `PlaintextKeyFallbackNeeded` → warn → explicit second confirmation.
- [x] U3 · Settings view — same behaviour as the wizard, including the blank-key-preserves-existing rule.
- [x] U4 · Approval dialog — faithful: per-op toggles returning `removed_op_ids`, refinement text, reject, both disclaimers; refinement takes priority over approval. While here: refresh the Phase 19 T3 sidebar tree on `execute_plan` result (it currently never updates as the agent moves files).
- [x] U5 · Cost estimate dialog — faithful. While here: fix `batch_size` never being passed (it always claims "groups of 10").
- [x] U6 · Journal view + undo, with a visible affordance (currently keyboard-only: `j` then `u`) — user-only, the agent still has no undo tool. While here: refresh the ops-journal strip after an undo (it currently goes stale). This is also where Phase 18's deferred `run.io_bound` offloads for journal reads and `server.tools.undo_last` finally get a real call site.
- [x] U7 · Query view — answer pane + tool timeline. While here: fix it calling `load()` without `.for_target()`, unlike the organizer.
- [x] U8 · Fix the remaining warts found during planning: `error` AgentEvents are wrongly treated as terminal (an analysis-batch failure emits `error` but the run continues — only `done`, max-turns, and the loop's own exception path should end a run); the token counter resets to 0 per continuation (`token_totals` is per-call) — accumulate across calls in the UI, coordinating with Phase 17 R1's fix rather than re-deriving it; the wizard's "Press Finish again" message doesn't match its "Save & continue →" button label.
- [x] U9 · Replace the Textual Pilot test suite (`tests/test_app_ui.py`, 67 tests) with NiceGUI's headless `user` fixture, reserving the real-browser `screen` fixture for a handful of genuine end-to-end paths; delete the 5 tests that are thin wrappers over `_fmt_op`/`_render_target_layout` now that S2 covers that logic directly.
- [x] U10 · Flip the default: `telcontar` opens the web UI, `telcontar --tui` becomes the Textual escape hatch. Update README + docs.

---

## Phase 21 — Experience & delivery

*(Grouped into clusters by theme; several clusters share files with each other — `host/web/main.py` especially — so the actual per-wave batching is computed at sprint start, not assumed from the grouping below. See `sprint-brief.md`'s Waves section. Resolved: the former Break 3 asked whether V4/V5/V6 deserved their own phase — V4 merged into V5 and stays here; V6 moved out to Phase 22.)*

#### Delivery & packaging

- [x] V1 · Native window — `ui.run(native=True)` via pywebview, with `telcontar --browser` as the escape hatch. Restores "one command, one window".
- [x] V2 · Security hardening pass — confirm `127.0.0.1` binding, a per-launch token in the opened URL, Origin check, `storage_secret`; have doc-keeper record the new local-server trust boundary in `docs/developer/security-model.md` (still unrecorded there as of Phase 18 — `telcontar` binds a loopback TCP socket and serves the approval gate over HTTP, which the audit's trust-boundary and capability-surface sections don't yet reflect). (requires: V1)

#### Plan-approval trust surface — `host/web/dialogs.py::build_approval_dialog`

- [x] V3 · Plan review as a before/after tree — the approval gate is the highest-trust screen; a checkbox list is a terminal-era compromise. Backed by real usage (#32): state a rationale for the target layout, render it as an actual before/after tree instead of `render_target_layout`'s flat text block, and size the modal bigger/denser. [#32] (requires: V10)
- [x] V10 · Quarantine op rationale — every `propose_quarantine` op shows a stated reason (unreadable, duplicate, superseded, ...) in the approval dialog, not just the basename; "telcontar couldn't read it" stops being sufficient justification on its own. The fuller ask — don't auto-quarantine unreadable files, ask the user interactively instead — needs V12's `ask_user` dialog and can follow once that lands. [#29]
- [x] V17 · Interactive quarantine confirmation for unreadable files — the agent must `ask_user` before proposing quarantine for a document it could not extract text from, instead of quarantining unilaterally. (requires: V12) [#29]

#### Interaction dialogs & robustness — `host/web/dialogs.py` (new builder), `bridge.py`, `session.py`

- [x] V12 · `ask_user` structured dialog — a real modal (radio-button options + free-text "additional comment"), replacing today's plain-text question rendered into the transcript; while here, audit the dialog↔session resolution path for the reported double-post-on-answer bug — `ask_user` never got the persistent-dialog / request-scoped-resolution treatment U4/U5 already gave the approval and cost dialogs (see `dialogs.py`'s header docstring). [#33]

#### Prompts & settings — `host/web/settings.py`, `host/agent.py`

- [x] V11 · Prompt inspection — a read-only Settings view of the composed system prompt(s) `host/agent.py` sends, so the user can see what telcontar is actually being told. Editing is deliberately out of scope here: an editable prompt sits next to Phase 12 M10's injection-resistance guardrails and needs its own security pass before it's safe to expose as a write path. [#30]

#### Sidebar tree & live state — `host/web/tree.py`, `shell.py`

- [x] V7 · Live-updating file tree — builds on Phase 19's T3 sidebar tree and Phase 20 U4's one-shot post-`execute_plan` refresh (`tree.py::rebuild_nodes`). Backed by real usage (#38): add a manual refresh button, plus a periodic poll that doesn't disturb the running agent. [#38]
- [x] V15 · Fix the sidebar resize handle — the drag handle has never actually been wired in any browser (not an Edge-specific regression): `_RESIZE_JS` (`shell.py`) is a bare arrow-function *literal*, and NiceGUI's `eval`-based `run_javascript` evaluates but never invokes it, so `mousedown`/`mousemove`/`mouseup` are never bound. Make it a self-invoking IIFE with document-level delegation (the handle may not exist in the DOM yet when the script first runs). [#34]

#### Theme & layout polish — theme tokens, chat rendering (`bridge.py`/`session.py`), `steplog.py`'s detail drawer

- [x] V13a · Theme & layout polish — chat bubbles — right-align user chat bubbles, left-align telcontar's [#39]; silver (user) / gold (telcontar) bubble backgrounds, checked for accessible contrast in both light and dark themes [#36].
- [x] V13b · Theme & layout polish — step-detail drawer — move the step-detail drawer (`steplog.py`) from the shell's right side into the left sidebar next to the file tree, widening the sidebar to fit; fix it following a fixed white background instead of the browser's theme along the way (root cause: `ui.codemirror`'s light theme default). [#35] (requires: V7, V15)
- [x] V13c · Theme & layout polish — display face — more use of the elvish display face where relevant. [#36]

#### Progress & status legibility — `host/web/main.py` (progress bar, activity label)

- [x] V8a · Per-document progress — agent-side — emit the in-progress document name(s) on the `"progress"` event (`host/agent.py`) so a batch's current file(s) are visible to any UI, not just the analyzed/total counts.
- [x] V8b · Per-document progress — web UI — label the progress bar with "which document, right now", using V8a's data. (requires: V8a, V14)
- [x] V14 · Progress bar as integer percent — `ui.linear_progress` in `host/web/main.py` shows its raw float value by default ("0.58765304"); format as an integer percentage instead. [#40]
- [x] V16 · Status/activity messages as reviewable stages — `activity_label` (`host/web/main.py`) shows the current macro-phase ("analyzing directory structure", ...) as a single line overwritten on every phase change and lost once done; render these as small, discrete entries in the conversation/log area instead, so the sequence can be reviewed afterward — distinct from `steplog.py`'s per-tool-call step log, which already covers finer-grained tool activity. [#37]

#### Corpus browser — `.organizer/registry.json`-backed view

- [x] V5 · Corpus browser — a sortable, filterable table over `.organizer/registry.json` (title, type, date, summary, entities) with a document detail pane (click a row to see its full summary, provenance, and entities) — merges the former V4 (document preview) into one screen; today only reachable by asking the agent.

---

> #### ◆ Break 4 — resolved (full user test, 2026-08-09)
>
> - Has the web UI earned enough trust to delete the TUI? There is no rush; carrying it
>   costs almost nothing now that the shared helpers are extracted (Phase 18 S1).
> - Is there a real headless/SSH use case worth keeping the TUI permanently for? (If
>   yes, this phase is cancelled, and the answer is "both, forever" -- a legitimate
>   outcome, not a failure.)
> - Any parity gap that only showed up in daily use?
>
> **Outcome:** retire it. The full user test found the web UI trustworthy enough, raised
> no headless/SSH use case, and the gaps it did find were UX polish (French-language
> feedback, becoming Phase 23 below), not missing parity.

---

## Phase 22 — Retire the TUI

*(Break 4 above resolved: the web UI has earned the TUI's retirement.)*

- [x] W1 · Delete `host/app.py` and `tests/test_app_ui.py`; remove the `--tui` flag.
- [x] W2 · Drop `textual` and `textual-dev` from `pyproject.toml` (note: `textual-dev` transitively provides `textual-serve`, the terminal-in-a-browser fallback — removing it drops that too).
- [x] W3 · Docs sweep — 11 files currently mention Textual/TUI (42 occurrences), heaviest in `docs/user-guide/how-it-works.md`, `docs/getting-started/quickstart.md`, `docs/index.md`; prune the `test-select` scope-table rows for the deleted files.

---

## Phase 23 — Web UI polish from live user testing

*(French-language UX feedback from the full user test that resolved Break 4 above: organize-screen clarity, plan-review polish, corpus browser navigation, and related polish. Session switching (mentioned in that feedback) is deferred to Phase 24 as V7 — it needs its own design pass.)*

- [x] X1 · Keep the target directory visible in the main content area for the whole run (not just before it starts, `host/web/main.py`'s `directory_overview()`), and highlight the selected folder in the sidebar treeview. [#41]
- [x] X2 · Investigate and fix chat text not being selectable/copyable — likely lead: the sidebar-resize drag handler's `document.body.style.userSelect = 'none'` not resetting when a drag ends outside the browser window. [#42]
- [x] X3 · Interleave V16 activity/stage messages chronologically into the conversation thread itself (merge `session.transcript` and `session.activity_log` in `host/web/main.py`), instead of a separate column; `steplog.py`'s per-tool-call step log stays in its own drawer. [#43]
- [x] X4 · Teach `plan_tree_diff` (`host/format.py`) to chain same-file rename+move ops the way `execute_plan` (`server/tools.py`) already does, so each file appears once in the before/after view. [#44]
- [x] X5 · Add a "Reveal in file explorer" action to the plan approval dialog that opens the OS file manager with `plan_ops.json` selected. [#45]
- [x] X6 · Add a label/tooltip to the plan "after" view checkboxes explaining that unchecking excludes that op from execution. [#46]
- [x] X7 · Add vertical connector lines and denser row spacing to all tree views — the sidebar file tree and the plan before/after tree. [#47]
- [x] X8 · Guard the quarantine dir name against agent-proposed taxonomy folder names (case/locale-insensitive) in `server/guards.py`, and steer the taxonomy prompt away from quarantine-adjacent naming. [#48]
- [x] X9 · Add a document preview pane to the organize/run screen, reusing the corpus browser's (V5) detail-pane approach. [#49]
- [x] X10 · Add periodic polling (or a manual refresh) to the corpus browser so it reflects `execute_plan` renames/moves, matching the run page and sidebar tree's existing poll pattern. [#50]
- [x] X11 · Add persistent shell navigation (tabs: Conversation | Corpus | Query | Settings) so users can move freely between views. [#51]
- [x] X12 · In the corpus browser, trigger the document detail pane from a title/row click instead of the selection checkbox; remove the checkbox. [#52]
- [x] X13 · Design and wire in an SVG telcontar logo (White Tree of Gondor + branching roots) matching the gold/silver theme and elvish display face (Phase 19 T8), in the browser tab/header. [#54]
- [x] X14 · Split `docs/developer/modules.md` and `docs/developer/architecture.md` (~880 lines each) into smaller per-area pages and rebuild the `mkdocs.yml` nav — doc-keeper cost scales with page size and both files are touched by nearly every wave. [deferred]

*Once Phase 22 and Phase 23 are both done, telcontar is ready to cut its first official release.*

---

## Phase 24 — Corpus intelligence surfaces and miscellaneous

*(Split out from Phase 21's former Break 3: unlike V4/V5 — which surface data the agent already narrates in the transcript — this is new product surface with no settled design yet. Items use a fresh `Y`-series label — Phase 21 already used `V6`/`V7`/`V10`–`V17` for different, shipped features; see `docs/developer/architecture/web-ui.md`.)*

- [x] Y1 · Knowledge-graph view — `server/graph.py` already builds the graph; currently invisible. Rendering: a ranked-actors table as the primary, sortable surface, with an optional force-directed graph panel behind a toggle (default off); fixed node/edge caps plus a "Top N actors" selector; document/entity/event kind filters, event nodes off by default (naive substring entity↔event matching floods the graph otherwise); node click opens a detail pane (reusing the corpus browser's doc-pane component for document nodes). Own route/nav tab.
- [x] Y2 · Session list/switch/resume view, full scope including cross-restart live resume — persist the session list (target directory, timestamps, status) and enough of each session's LLM history to replay it; add a view to list sessions (grouped by target) and switch between live ones; "Resume" on a dead session re-opens the MCP server subprocess for its target and replays the persisted history into a fresh agent loop, falling back to a read-only transcript view if replay isn't possible. Persist metadata (home index) separately from transcript/history snapshots (per-target `.organizer/`), never LLM-derived corpus text in the home directory. [#53]
- [x] Y3 · Start telcontar in the current working directory by default (not the home folder), keeping the landing-page picker and its "go up a level" controls usable so a different folder can still be chosen; scope the sidebar tree view to the resolved start directory's sub-tree; fall back to the home folder if the cwd is unreadable. [#62]
- [x] Y4 · Fix Azure OpenAI integration `404 Resource Not Found` — align client config with Azure's `AzureOpenAI` pattern (`api_version`, `azure_endpoint`, deployment name as `model`), detecting Azure by an explicit `api_version` or an `*.azure.com` host so existing non-Azure configs are unaffected. [#61]
- [x] Y5 · Add detailed debug logging around LLM endpoint calls (request/response summaries, errors, redacted of keys/content) to aid corporate/Azure troubleshooting; always on, file-only, no flag. [#60]
- [x] Y6 · Quarantine (or fallback: rename with `_empty_` prefix) folders emptied by `execute_plan` moves, per the non-destructive safety rule (`server/guards.py`); disposal policy configurable via an `EMPTY_FOLDER_POLICY` setting (default: quarantine), fully journaled and undoable via `undo_last`. [#57]
- [x] Y7 · Add markdown rendering for chat messages (prompts and LLM output) in the web UI conversation view, sanitized client-side (DOMPurify) and with remote image loads blocked via CSP `img-src`, since assistant turns can echo attacker-planted document text. [#56]
- [x] Y8 · Fix header contrast in dark theme — darken the gold background so the Telcontar logo/title/nav links stay readable. [#55]
- [x] Y9 · Move the document preview pane into the same area as command/step inspection in conversation mode (lower-left), so opening one replaces the other. [#58]

---

## Phase 25 — Reliability, run configuration & session memory

*(Post-release follow-ups from the GH issue backlog. Items use a fresh `Z`-series label.)*

- [x] Z1 · Collapse repeated "Reading documents…" / "Recording documents in memory…" activity-log entries during multi-document batches — `Narrator`/`add_activity` (`host/narration.py`, `host/web/session.py`) only collapse *consecutive* identical phrases, so interleaved batch tool calls (`host/agent.py`) defeat it; collapse by phrase across a batch instead. [#65]
- [x] Z2 · Let an in-flight analysis run recover from a bad LLM config (wrong model name, HTTP 429) without a full telcontar restart — `AgentBridge`/`QuerySession` (`host/web/bridge.py`) build the OpenAI/Azure client once via `make_client` (`host/llm.py`) and hold it for the session's lifetime; add a reload path that re-reads `Settings` (`config/settings.py`) and rebuilds the client mid-session after the user edits config. [#67]
- [x] Z3 · Make the analysis batch size user-settable at run start instead of the hardcoded `_ANALYZER_BATCH_SIZE = 10` (`host/agent.py`) — thread a new `Settings` field through `for_target()` (`config/settings.py`) and expose an input near the steering-instructions starter UI (`host/web/main.py`). [#66]
- [x] Z4 · Change the initial steering-instructions field from `ui.input` to `ui.textarea` in `host/web/main.py`'s starter column, so the first prompt after target-directory selection accepts multi-line detailed instructions. [#68]
- [x] Z5 · Add a persistent per-directory `memory.md` under `.organizer/` (`memory_path` in `config/settings.py`'s `Settings`/`for_target`, resolved via a new `resolve_memory_path()` in `host/paths.py`) holding user instructions and decisions that carry across sessions over the same target directory; fold it into the system/steering prompt build (`host/agent.py`) alongside existing steering-instruction handling. [#64]

---

## Phase 26 — Existing-structure awareness

*(Follow-ups from the GH issue backlog. Single-letter labels A–Z are all used, so items use a fresh `AA`-series label.)*

- [x] AA1 · Make the organize flow aware of an existing directory tree, whether left by an earlier telcontar session or built by hand — detect and assess it before taxonomy design, feed it into the taxonomy prompt (`host/agent.py`), ask the user whether to keep or replace it, and when it is replaced move the old folders to quarantine (`server/guards.py`, `execute_plan`), journaled and undoable. [#70]
- [x] AA2 · Add a headless `telcontar --auto-class` CLI mode (`host/main.py`, no UI, CLI output only) for a target that already has telcontar setup (`.organizer/` plus `INDEX.md`) — analyze new documents, record them in the registry, and move them into the existing directory structure without an approval prompt and without proposing any structure change. [#71]

---

## Phase 27 — LLM compatibility, install docs & folder status

*(Follow-ups from the GH issue backlog.)*

- [x] AB1 · Fix the Azure/OpenAI `400 … Function tools with reasoning_effort are not supported` error on recent models (e.g. `gpt-6-luna`) — add a user-configurable `llm_reasoning_effort` setting (`config/settings.py`, default unset = never sent; select in the web Settings view), and in `host/llm.py`'s `_CompletionsProxy.create` retry once with `reasoning_effort="none"` on the tools rejection (or without the parameter when it is unsupported), sticky per client and logged as a `compat` entry. [#74]
- [x] AB2 · Make a settings change take effect in the live conversation — after "Settings changed — reconnected", the next turn must use the reloaded `Settings` and a rebuilt client: rewrite a superseded `model` kwarg in `host/llm.py`, switch `run_auto_class_cli` to `make_reloading_client`, and stop `save_user_config` leaving a stale plaintext `LLM_API_KEY` behind when the keyring save works. (requires: AB1) [#73]
- [x] AB3 · Docs: recommend `uv tool install telcontar` (PyPI) over `uv tool install git+https://…` as the primary install path (`README.md`, `docs/getting-started/installation.md`). [#75]
- [x] AB4a · Add a red/yellow/green folder-status indicator in the web UI tree view (red: no `.organizer`/registry; yellow: managed but files not yet in the registry; green: up to date) via a new read-only `host/web/folderstatus.py` with lazy, cached, per-root status scans and a legend on the landing page. [#76]
- [x] AB4b · Add a quick "Auto-class" button (landing page, confirm dialog) that brings a yellow folder to green by running the AA2 headless mode as a background web job (`host/autoclass.py` `run_auto_class_for_target` with opt-in `record_in_place`, new `host/web/autoclass_jobs.py`). (requires: AB4a, AB1) [#76]

---

*(Phases 28 and 29 are the first two phases of the 2.x refonte. The plan header and its conventions stay in [ROADMAP.md](../ROADMAP.md).)*

## Phase 28 — 2.x foundations and proofs of concept (spec phase 0)

*(Spec: `specs/poc-plan.md`, `specs/testing-validation.md`. Before this sprint, outside it: create `maint/1.x` from tag `v1.3.0`, and the maintainer files the SignPath Foundation application — POC-7 needs its outcome (refused for now, 2026-11-29: Windows builds stay unsigned, signing is in the backlog). Spike code goes in `spikes/<poc>/` (never packaged); each POC writes a report page `docs/developer/v2/poc/<poc>.md` and adds it to `mkdocs.yml` nav in the same change.)*

- [x] AC1 · Scaffold the 2.x package beside 1.x: `telcontar/` with `core/`, `cli/`, `daemon/`, `mcp/`, `web/`, `agent/` sub-packages; a `tct` console script printing the version (Typer); `telcontar` added to the wheel packages and to the ruff/mypy/ty paths; `tests/core/`, `tests/contract/`, `tests/journeys/`, `tests/support/` with a `TCT_HOME` autouse isolation fixture; `spikes/` and `benchmarks/` excluded from the wheel. 1.x keeps working unchanged (ADR-21).
- [x] AC2 · Synthetic corpus factory, part 1 — `benchmarks/corpusgen/`: seeded world model, deterministic writers (docx, pptx, xlsx, pdf, md, txt, eml, csv, png), ground-truth manifest + JSON schema, and the `sirh` corpus (French IS/IT project) in sizes S/M/L; S committed under `tests/fixtures/corpora/`, M/L generated into a gitignored cache; byte-identical regeneration test (`specs/testing-validation.md`, ADR-22). (requires: AC1)
- [x] AC3 · Synthetic corpus factory, part 2 — the `household` (English) and `labo` (German/English) corpora; all planted phenomena of the spec table (duplicates, near-duplicates, version families, contradictions, poor fragments, reused slides, Office metadata incl. wrong ones, sensitivity labels, PII, protected/corrupt files, long paths, messy trees); questions with answers and source fragments for `sirh`; `mutate.py` seeded mutation sets with expected file-axis states. (requires: AC2)
- [x] AC4 · POC-1 graph engine — LadybugDB vs DuckDB + DuckPGQ vs SQLite tables on `sirh` M/L projections, journey query set, install on Windows + Linux wheels, rebuild time, p50/p95, disk size, single-writer behaviour; go/no-go per `specs/poc-plan.md`; report `poc/graph-engine.md` (ADR-09, Q-07). (requires: AC3)
- [x] AC5 · POC-2 MCP Python SDK v2 — minimal `MCPServer` with output-schema tool, subscribable resource, translated prompt titles, form elicitation, an MCP App resource, a job-returning long tool, server instructions; driven by SDK v2 and SDK 1.x clients (in a separate venv; 1.x pins `mcp<2`); manual check in Claude Code and opencode by the maintainer; report `poc/mcp-sdk-v2.md` with the SDK's gaps and workarounds (ADR-02). (requires: AC1)
- [x] AC6 · POC-3 tier-0 local inference — GLiNER2.5-multi, GLiNER2.5-multi-Decide / GLiClass, EmbeddingGemma 300M / Qwen3-Embedding 0.6B + a reranker via ONNX Runtime on CPU, on the three S/M corpora (fr/en/de): accuracy, calibration, docs/s, peak RAM, size, licence/origin; go thresholds per spec; report `poc/local-inference.md` with chosen model per task and a non-Chinese alternative (ADR-14, Q-31). (requires: AC3)
- [x] AC7 · POC-4 embedded runtime — Pydantic AI agent on the POC-2 server via its MCP client: tools, prompts, resources, elicitation callback, key from keyring, one OpenAI-compatible provider + optional local endpoint, streaming; dependency weight; report `poc/embedded-runtime.md`; fall back to evaluating fast-agent if a go criterion fails (ADR-15). (requires: AC5)
- [x] AC8 · POC-5 view toolchain — plan-review view built (a) Vite + Preact (Svelte variant optional) single-file and (b) htmx + Alpine.js no-build; each rendered in the ext-apps example host and as a local page through one adapter; report `poc/view-toolchain.md` choosing the stack and the `views/` layout, Node in CI only (Q-16). (requires: AC5)
- [x] AC9 · POC-6 daemon IPC — toy daemon: JSON-RPC over Windows named pipe and Unix socket, start lock, idle stop, `KbClient` used by a CLI and a stdio MCP relay, two concurrent writers to SQLite through the daemon; relay latency, access control (Windows check by the maintainer), client-kill behaviour; report `poc/daemon-ipc.md` (ADR-06, ADR-27).
- [x] AC10 · POC-7 Windows packaging — CI job wrapping the existing PyInstaller output into an MSIX signed with a self-signed test certificate; maintainer installs it on a Windows VM without admin (PATH, a per-user registry verb, clean uninstall); MCPB `binary` server type check; SignPath application date and outcome recorded (step 1 of the SignPath checklist in `specs/integration-deployment.md`); report `poc/windows-packaging.md` with the package-format decision (ADR-20, Q-17).
- [x] AC11 · Phase 28 acceptance — corpus factory tests green (determinism, schema validity, phenomenon counts per manifest); all seven POC pages present in `mkdocs.yml` nav and `mkdocs build --strict` green; `docs/developer/v2/decisions.md` updated with each POC outcome (ADR status → Accepted or amended); a short "Gate G0 brief" section appended to `docs/developer/v2/index.md` summarising decisions for the user. (requires: AC4, AC5, AC6, AC7, AC8, AC9, AC10)
- [x] AC12 · ◆ Gate G0 — decisions recorded: user validation per the gate block below; only the user ticks it and fills its Outcome. [gate]

> #### ◆ Gate G0 — decisions recorded
>
> - Read the seven POC reports and the G0 brief. Confirm: graph engine (LadybugDB or plan B), SDK v2 workarounds, tier-0 models and whether tier 0 is recommended per task, embedded runtime framework, view stack, IPC design, how a daemon started by `tct mcp` survives the MCP host on Windows (POC-6, S9). The package format is already decided (2026-11-29): unsigned per-user MSI; MSIX waits for signing.
> - Confirm or amend ADR-24–30 if a POC informed them.
> - Amend items of Phases 29–38 if a decision changed them.
> - Run the maintainer checks listed as pending in the POC reports (Claude Code and opencode with POC-2; real LLM and Windows keyring with POC-4 (run `keystore.py check` first: 1.x uses the same keyring entry); Windows pipe cross-user refusal, or defer to G2, with POC-6; `.mcpb` in Claude Desktop with POC-7 (its MSIX checks are optional until signing is scheduled); Windows installs and laptop figures with POC-1 and POC-3; on a clean Windows PC without developer tools, check that LadybugDB and its `fts` extension load with the bundled OpenSSL DLLs (POC-1); with POC-5, a real MCP Apps client renders the plan view and records a decision, and check that it declares MCP Apps) and record each result in its report.
>
> **Outcome:** Validated on 2026-12-05 by the maintainer (G0 acceptance book, decision D-13: go); ticked and written by Claude Code at the maintainer's explicit request. Graph engine: Relate 1.5.0 by default, LadybugDB 0.23.0 as fallback, behind the graph access layer. Windows: 2.0 ships natively on x64 and ARM64, as an unsigned per-user MSI built with WiX 7.0.1 (zip as fallback). Approval without the form happens outside the model; unattended runs cannot apply a plan until the Phase 35 policy mode. Tier 0 is optional: entities and PII local, classification opt-in. Embedded agent: Pydantic AI without `pydantic-ai-skills`, Chat Completions and Responses selectable per provider, one keyring entry per provider. ADR-24 to ADR-30 confirmed. Deferred: opencode (Phase 32), cross-user pipe refusal on a client machine (gate G2). Details: `docs/developer/v2/decisions.md`, "Gate G0 decisions".

---

## Phase 29 — Repository, scan and document state L0–L1 (spec phase 1, part 1)

*(Spec: `specs/repository.md`, `specs/document-state.md`, `specs/safety-policy.md` (invariants). The CLI does not exist yet: tests drive the core through `InProcessClient`.)*

- [x] AD1 · Core foundations: `KbClient` interface + `InProcessClient` (ADR-27); local-state paths via `platformdirs` under one root overridable by `TCT_HOME` (ADR-26); user `config.toml` loading; structured error type with stable codes (`specs/mcp-surface.md` error list).
- [x] AD2 · Port the 1.x safety primitives into `telcontar.core.safety`, with their tests rewritten against the new API: path confinement (symlink/junction escape refused), no-overwrite collision policy, injection-resistance delimiter (M10), keyring secret store; no import from `server/` or `host/` (ADR-21, `specs/safety-policy.md` invariants 2, 4, 5). **G0 amendment (2026-12-05):** the model key lives in one keyring entry per provider, own to 2.x; the 1.x entry (service `telcontar`, key `llm_api_key`) is only read, never modified or deleted (G0 point 2).
- [x] AD3 · `.tct/` repository layer: `kb_init` (kb.toml schema v1, ULID `kb_id`), `.tctignore` via pathspec (`.tct/` and trash always excluded), JSONL shard writer/reader with last-write-wins, tombstones, atomic compaction, truncated-line recovery and sync-conflict-copy merge (ADR-25, `specs/repository.md` record files). Keep identifiers path-free and file access behind a `Source` interface (ADR-19). (requires: AD1)
- [x] AD4 · Identifiers and document/content records: `doc_id` (ULID lineage) vs `content_id` (sha256), document and content record schemas with per-field provenance (`specs/document-state.md` provenance), version history on modification (ADR-24). (requires: AD3)
- [x] AD5 · SQLite operational state (`state.db`): schema with migrations versioning, inventory tables, FTS5 table created empty, `rebuild` from `.tct/records/` (MEC-02, ADR-07). (requires: AD4)
- [x] AD6 · Scanner: walk honouring `.tctignore`, size+mtime short-circuit then sha256, file-axis states new/unchanged/modified/moved/missing/duplicate/ignored, L0 records, scan as a resumable job object (job runner in-process for now) (MEC-03). (requires: AD5)
- [x] AD7 · L1 pre-qualification: deterministic deductions from filename, path, Office core properties and PDF info (title, author, dates), recorded with sources `filename`/`path`/`embedded` and confidences; profile-agnostic until Phase 30's profiles (MEC-03, MEC-04). (requires: AD6)
- [x] AD8 · Base history (MEC-07 part 1): `.tct/journal/history-YYYY-MM.jsonl` writer/reader, events for init, scan, record changes, migration; query API with paging and `since` (the future `tct log` / `kb_log`). (requires: AD3)
- [x] AD9 · Phase 29 acceptance — on the three S corpora and `sirh` M: init → scan → seeded mutations (`mutate.py`) → rescan gives 100 % file-axis accuracy vs expected states; unchanged rescan hashes nothing; deleting `state.db` then rebuild gives identical state; compaction and crash-recovery property tests; `TCT_HOME` isolation check (`specs/document-state.md` acceptance 1–3). (requires: AD6, AD7, AD8)

