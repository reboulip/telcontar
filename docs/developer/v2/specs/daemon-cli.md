# Spec — Daemon, IPC and CLI

Covers ARCH-01, ARCH-05, Q-06, MEC-17 (file watching), DEP-02, ADR-06, ADR-27. Implemented in
Phases 29–30 (in-process `KbClient`, CLI) and 31 (daemon, IPC, `tct mcp`).

## `KbClient` interface

*Accepted — ADR-27; checked on Windows and Linux by
[POC-6](../poc/daemon-ipc.md), with one open Windows case.*

Every facade calls the core through one interface, `telcontar.core.client.KbClient`: open/close a
base, run a command, start/poll/cancel a job, subscribe to change events. Two implementations:

| Implementation | Used by | Phase |
|---|---|---|
| `InProcessClient` | unit and integration tests; `tct --in-process` | 29 |
| `DaemonClient` | CLI (the default), `tct mcp`, app (via HTTP bridge) | 31 |

The CLI gets its client from `telcontar.cli.app.make_client()`, which calls
`telcontar.core.client.connect()`; tests replace that one function. The hidden root option
`--in-process` (or the environment variable `TCT_IN_PROCESS=1`) keeps the core in the CLI process
instead of using the daemon: the test suite sets it, and the daemon tests unset it. Business code
never knows which implementation runs.

`KbClient` is a `typing.Protocol`. Results are plain JSON-ready dicts; a failure raises a
`TctError` (see [Error codes](mcp-surface.md#error-codes)). `InProcessClient` and `DaemonClient`
(`telcontar.daemon.client`) both implement it.

| Member | Purpose |
|---|---|
| `call(method, params=None)` | Run one core command, named `<object>.<verb>`; return its result dict. |
| `open_kb(path)` | Shorthand for `call("kb.open", {"path": str(path)})`. |
| `close_kb(kb)` | Shorthand for `call("kb.close", {"kb": kb})`. |
| `job_status(job_id)` | `job.status`: the job record (state, progress, result, error). |
| `job_cancel(job_id)` | `job.cancel`: ask the job to stop at its next safe point; return its record. |
| `job_wait(job_id, timeout=None)` | Poll `job_status` until the state is final (`succeeded`, `failed`, `cancelled` or `interrupted`) and return the record. Raise `TimeoutError` after `timeout` seconds. |
| `subscribe()` | Async iterator of change events: dicts with `type`, `kb` and `at`, plus type-specific keys. The job runner emits `job.state` and `job.progress`, both with the job `kind`. |
| `aclose()` | Release the client. `InProcessClient` cancels running jobs, stops the workers and closes every open base (the engine's `aclose(interrupt=True)` interrupts them instead, so they resume; the daemon uses it). `DaemonClient` only disconnects. |
| `async with` | `__aenter__` returns the client; `__aexit__` calls `aclose()`. |

Eighty-seven core commands exist (Gate G5 first run: `kb.forget`; Phase 37: AL4 added `graph.subgraph` and AL3b `runtime.serve`; AL9 added `bundle.review` and `bundle.decide`; AL1 added `kb.list`, `plan.list`, `settings.get` and `settings.save`; AL3a added `runtime.providers`, `runtime.provider_set`, `runtime.key_set` and `runtime.check`; Phase 36: AK1 added `bundle.candidates` and `bundle.page`, AK2 `bundle.upsert` and `bundle.get`, AK5 `kb.check`, AK4 `kb.export`, AK3 `capitalise.page`, `capitalise.set`, `capitalise.review`, `capitalise.decide` and `capitalise.plan`; Phase 35: AJ1 added `taxonomy.save` and `kb.taxonomy`, AJ5 `view.token`, `view.load` and `view.act`, AJ3 `placement.suggest`, `placement.page` and `placement.plan`, AJ2 `policy.propose`, `policy.approve`, `policy.revoke` and `kb.policy`, AJ4 `placement.calibrate`, `placement.set`, `review.get` and `review.decide`, AJ6 `plan.amend` and `plan.reject`), all in the table below. The daemon also answers
`rpc.hello`, `daemon.status`, `daemon.stop`, `view.link` and (Phase 37) `app.link` itself. The commands are modules of
`telcontar/core/commands/`: `kb.init`, `kb.open`, `kb.close`, `kb.list` and `kb.forget` are in `kb.py`, `plan.list` in `plan_list.py`, `settings.get` and `settings.save` in `settings.py`, `kb.log` in `history.py`, `kb.rebuild` in
`rebuild.py`, `kb.scan` in `scan.py`, `kb.analyze` and `worklist.next` in `analyze.py`, `kb.diff` in `diff.py`, `kb.search` in `search.py`, `kb.profile` in `profile.py`, `kb.stats` in `stats.py`, `kb.status` in
`status.py`, `kb.migrate` in `migrate.py`, `kb.duplicates` in `duplicates.py`, `kb.memory` and
`note.save` in `notes.py`, `doc.list` and `doc.get` in `doc.py`, `doc.text` in `doc_text.py`,
`doc.set_metadata` and `doc.set_state` in `doc_write.py`, `job.status` and `job.cancel` in `job.py`,
`plan.create`, `plan.add_ops` and `plan.preview` in `plan.py`, `plan.apply`, `plan.undo` and
`plan.approve` in `plan_apply.py`, `plan.amend` and `plan.reject` in `plan_amend.py`, `plan.migrate_quarantine` in `migrate_plan.py`, `taxonomy.save` and `kb.taxonomy` in `taxonomy.py`, `view.token`, `view.load` and `view.act` in `view.py`, `placement.suggest`, `placement.page`, `placement.plan`, `placement.calibrate` and `placement.set` in `placement.py`, `review.get` and `review.decide` in `review.py`, `policy.propose`, `policy.approve`, `policy.revoke` and `kb.policy` in `policy.py`, `bundle.candidates` and `bundle.page` in `bundle_candidates.py`, `kb.export` in `export.py`, the five `capitalise.*` commands in `capitalise.py`, `bundle.upsert`, `bundle.get`, `bundle.review` and `bundle.decide` in `bundles.py`, `kb.check` in `check.py`, the five `runtime.*` commands in `runtime.py`, `graph.subgraph` in `subgraph.py`, and `trash.list`,
`trash.restore` and `trash.purge` in `trash.py`. `open_kb` and `close_kb` wrap `kb.open` and
`kb.close`:

| Command | Params | Result |
|---|---|---|
| `kb.init` | `path`; `name` (default: the folder name); `profile` (default `generic`); `portable` (default `false`) | `kb_id`, `root`, `name`, `profile`, `schema_version`, `created` |
| `kb.open` | `path`: a folder inside a base, or a base id | `kb_id`, `root`, `name`, `profile`, `schema_version`, `read_only`, `read_only_reason`, `lang` (the base's language pin, `null` when none; Phase 37, AL2b) |
| `kb.set_lang` | `lang` (`en`, `fr`, `de`; `null` removes the pin) | `kb_id`, `lang` (write, user only). It writes `lang` in the base's `kb.toml` (`null` removes the key) and refreshes the open base's settings. `kb_read_only` on a read-only base, `approval_required` for any `mcp:*` actor. Phase 37, AL2b |
| `kb.close` | none: the base is named by the `kb` argument | `kb_id`, `closed` |
| `kb.log` | `since`, `until`, `kinds` (a list), `limit` (1 to 500, default 50), `cursor`, `order` (`desc` by default, or `asc`); all optional | `events` (each `{v, id, at, by, actor, kind, data, summary}`), `next_cursor` |
| `kb.rebuild` | `scope`: `index` (default), `graph` or `all` | `scope`, `shards_replayed`, `documents`, `contents` (index scopes; it also refills the search index, see `kb.search`), `nodes`, `relations`, `skipped` (graph scopes); a field is null when its scope was not rebuilt |
| `kb.search` | `query` (1 to 500 characters); `mode` (`all`, the default: every word must match; or `any`: at least one, best first); `limit` (1 to 100, default 20) | `query`, `hits` (each `{kind, doc_id, node_id, validity, superseded_by, path, content_id, locator, fragment_id, snippet, score}`; `kind` is `content`, `fragment`, `note`, `concept`, `entity` or `ku`; since Phase 34 a unit hit has `node_id`, `validity` and `superseded_by`, a concept or entity hit has `node_id`; see [MCP surface](mcp-surface.md#dialogue-tools)). Read-only. Ranked by BM25 (`score`: lower is better; ties by `ref` then `locator`), over live documents only (not missing, not trashed); notes belong to the base. A fragment hit has `fragment_id` and `locator` but never a text or a snippet (read it with `doc.text`); a content or note hit has a one-line snippet of at most 200 characters, left out for a non-local actor when local-only mode withholds text. A query with no word character is `invalid_argument` (see [Safety and policy](safety-policy.md#search-ah7)) |
| `kb.scan` | none | `job_id` |
| `kb.analyze` | `depth` (`L2` default, or `L3`); `selection` (`docs`, `state`, `path_prefix`, `stale`, `reproduce_by`, `retry_failed`, `placement_run`; all optional); `batch_tokens` (1000 to 200000, default 30000); `model` (the runtime's model id) | `job_id`. A write command, task-capable, that never calls a model. The job result is `{worklist_id, depth, estimate, batches, items, counts, local_cpu_minutes, warnings, schema_ref}`. `kb_read_only` on a read-only base; `job_running` while an `analyze`, `scan` or `plan_apply` job runs; an `interrupted` analyze job is resumed under the same id only when the new parameters equal the stored ones, otherwise it is marked failed ("replaced by an analysis with other settings") and a new job starts. See [MCP surface](mcp-surface.md#analysis-contract) |
| `discovery.sample` | `session_id` (optional: resume it; absent, the open session or a new one) | `session_id`, `round`, `resumed`, `picks` (each `{doc_id, path, zone, reason, detail, state}`), `population`, `zones` (each `{zone, documents, read}`), `hypotheses`, `stop` (`{zones_covered, uncovered, stable, agreed, done}`), `sheet_version`. Write command (it records the round); `invalid_argument` with the hint `kb_scan` when the base has no document to sample. See [MCP surface](mcp-surface.md#discovery-tools) |
| `discovery.save` | `session_id`; `read` (doc ids); `skipped` (each `{doc_id, reason}`); `hypotheses`; `sections`; `close`; `reason` | `session_id`, `round`, `read`, `skipped`, `hypotheses` (each `{id, status}`), `sections` (each `{name, changed}`), `dropped`, `readme` (the rendering outcome), `sheet_version`, `stop`. Write command; all items validated first (`data.errors`); `confirmed` and `human` come from a person, or from a model relaying the user's chat answer (producer `chat`, gate G4). See [MCP surface](mcp-surface.md#discovery-tools) |
| `kb.readme` | none | `text` (the sheet block with pending user edits; wrapped untrusted for a non-local actor), `version`, `sections` (each `{name, status, source, at}`), `readme` (the file state), `pending_edits`. Read-only; the MCP resource `tct://kb/readme` serves it |
| `profile.get` | none | `profile` (the `kb.toml` value: a built-in id or `local`), `header` and `body` (of `.tct/profile.md` as written, never the merged profile; with no file a new child that extends the built-in one), `digest` (SHA-256 of the file, `null` when none), `builtins`, `json_schema` (`schema-v1.json`) (read-only). Phase 37, AL2b. See [Profiles](profiles.md#rules) |
| `profile.save` | `header` (an object); `body` (at most 500,000 characters); `digest` (what `profile.get` gave; `null` when there was no file) | the `profile.get` result after the change (write, user only). Checked as loading checks it, nothing written on `profile_validation`; `invalid_argument` with `data.reason` `stale_digest` when the file changed; `kb_read_only` on a read-only base. It switches `kb.toml` to `profile = "local"` and records a `profile.saved` event. Phase 37, AL2b |
| `kb.profile` | none | `id`, `version`, `label`, `document_types` (each `{id, label}`), `fields` (each `{name, required, importance, evidence_required, version, label, description}`), `concept_types` (strings; empty when the profile defines none), `ku_types` (the common unit types plus the profile's), `roles` (strings), `body` (the guidance text). Read-only; the MCP resource `tct://kb/profile` serves it |
| `worklist.next` | `worklist_id` | `worklist_id`, `depth`, `source`, `producer`, `schema_ref`, `items`, `tokens`, `remaining`. Not read-only: it marks items and logs offers. Empty `items` means all served; an unknown id is `invalid_argument`. See [MCP surface](mcp-surface.md#analysis-contract) |
| `doc.list` | `state` (a list of file states), `level` (`L0` to `L4`), `path_prefix`, `cursor`, `limit` (1 to 500, default 50); all optional | `items` (each `{doc_id, path, state, duplicate, content_id, from, level}`), `next_cursor` |
| `doc.get` | `doc`: a document id or a base-relative path with `/` separators | `doc_id`, `path`, `state`, `duplicate`, `content_id`, `from`, `level`, `size`, `first_seen`, `last_change`, `missing`, `versions`, `locations`, `fields`, `proposals`, `markers`, `embedded`, `same_content` |
| `doc.text` | `doc`: a document id or a base-relative path; `fragments`: fragment ids or locators (`page=3`; all when omitted); `cursor`: the `next_cursor` of the last answer; `max_chars` (1000 to 200000, default 40000) | `doc_id`, `content_id`, `chars` (of the whole text), `fragment_count`, `fragments` (each `{fragment_id, locator, index, text_hash, tokens, chars, text}`), `next_cursor` (null on the last page). Whole fragments only, at least one per page, never cut; there is no top-level `text`. Read-only; `invalid_argument` for an unknown or missing document, one changed since the scan, one with no text, an unknown fragment or a cursor of another document. For an actor that is not local (`in-process`, `cli`, `app` and `daemon` are) it applies the egress and sensitivity policy, logs one `egress` row per fragment, may refuse with `egress_blocked` (`data.reason`) and wraps each served text in the untrusted-content delimiter; see [MCP surface](mcp-surface.md#rules-for-every-tool) and [Safety and policy](safety-policy.md#egress-dep-03) |
| `doc.set_metadata` | `doc`: an id or a path of a live document; `fields`: a map of field name to `{value, source, confidence?, evidence, producer?}`; `reason` (optional, at most 500 characters, kept in the `doc.metadata` history entry); `via` (`elicitation`, set by the MCP facade only) | `doc_id`, `fields` (each `{field, changed}`). Write command; a field outside the profile raises `invalid_argument` with `data.errors` and nothing is written; a `human` source needs a person, a form, or the user's word relayed in the chat by an `mcp:*` actor (producer `chat`, gate G4). See [Document state](document-state.md#provenance-per-field-mec-04) |
| `doc.set_state` | `doc`; `state` (`exclude`, `quarantine`, `include`, `release` or `validate`); `reason`; `via` | `doc_id`, `state`, `changed`. Write command; `include`, `release` and `validate` raise trust, see [Safety and policy](safety-policy.md#trust-rule) |
| `note.save` | `kind` (`note` or `memory`); `text`; `name` (a note only) | `kind`, `path`, `chars`. Write command; see [Repository](repository.md#notes-and-memory-tctnotes-tctmemorymd) |
| `kb.memory` | none | `text`, `chars` (read-only: the content of `.tct/memory.md`) |
| `kb.glossary` | none | `concepts` (each `{id, pref_label, alt_labels, definition, concept_type}`), `count`, `truncated`. Read-only; the validated root concepts with their effective aliases, at most 500. The MCP resource `tct://kb/glossary` serves it. See [Knowledge model](knowledge-model.md#concepts-and-entities-mec-10) |
| `concept.get` | `concept`: a concept id | `id` (the root), `requested`, `pref_label`, `alt_labels`, `definition`, `concept_type`, `status`, `merged` (ids merged into it), `source`, `confidence`. Read-only; follows `merged_into`; an unknown id is `invalid_argument`. The MCP resource `tct://concept/{concept}` serves it |
| `ku.upsert` | `units` (at most 50), `contradictions` (at most 20), `reason` (at most 500 characters) | `units` (each `{id, created, changed, validity}`), `contradictions` (each `{id, status, created, changed}`). Write command, idempotent; all items are validated first (`invalid_argument` with `data.errors`, nothing written); a unit has no `human` source and no `validated` status. See [Knowledge model](knowledge-model.md#knowledge-units-mec-11-q-08) |
| `contradiction.list` | `status` (`open` default, `resolved` or `all`); `limit` (1 to 200, default 50) | `items` (each `{id, status, why, kus [{id, type, statement, validity, fragment}], proposed, resolution, matters}`; `matters` is true when the contradiction changes which document to read, Phase 37), `count`, `truncated`. Read-only; strings on one line, cut, forged delimiters removed. `id` (optional) keeps that contradiction only (the `status` filter still applies) |
| `contradiction.resolve` | `id`; `outcome` (`winner` or `both_valid`); `winner` (one of the two units; none for `both_valid`); `justification` (1 to 2,000 characters); `bundle_id` (the contradiction must be one of that bundle's); `via` | `id`, `outcome`, `winner`, `changed`. Write command, a person or a form (`approval_required` for another actor; `via` `elicitation`, set by the MCP facade, or `view`); the losing unit becomes `replaced`. See [Knowledge model](knowledge-model.md#contradictions-q-29) |
| `graph.query` | `cypher` (1 to 4,000 characters); `params` (a map, at most 50, plain-word names); `limit` (1 to 200, default 200); `view` (`paths` or `mermaid`, optional) | `engine`, `columns`, `rows`, `truncated`, `subgraph` (`{nodes, relations}`), `paths`, `view_text` (the subgraph as text when `view` was given, else null). Read-only; needs a writable base (`kb_read_only` otherwise); one read statement, checked by an allow-list, at most 4 hops, 2 s; refusals are `invalid_argument` with `data.reason`. See [MCP surface](mcp-surface.md#graph-tools) |
| `graph.upsert` | `nodes`, `relations` (at most 500 items in all); `reason` (at most 500 characters); `via` (`elicitation`, set by the MCP facade only) | `nodes` (each `{id, type, created, changed, similar}`; `similar` is up to 5 `{id, name, score, rule}` candidates for a person or organisation), `relations` (each `{id, created, changed}`). Write command, idempotent; all items are validated first and any problem raises `invalid_argument` with `data.errors`; `human`, `validated` and `rejected`, an unmerge of a merge a person made, and a merge below confidence 0.8 or over a node a person validated need a person, a form, or the user's word relayed in the chat by an `mcp:*` actor (`status_by` and `merged_by` `chat`, gate G4); another actor gets `approval_required`. See [MCP surface](mcp-surface.md#graph-tools) |
| `kb.duplicates` | none | `groups` (each `{content_id, canonical {doc_id, path}, copies [{doc_id, path}], paths}`), `files`, `extra` (read-only; see [Workflows](workflows.md#health-check-tct-check-prompt-check-phase-32-partial-phase-36-full)) |
| `job.status` | `job_id`; needs no base argument | the job record: state, progress, result, error (read-only) |
| `job.cancel` | `job_id`; needs no base argument | the job record (write; the job stops at its next safe point) |
| `plan.create` | `title` (1 to 200 characters); `rationale` (optional, at most 500 characters, default empty; stored as `Plan.rationale`); `taxonomy_version` (optional: the taxonomy version the plan applies; it must be readable) | `plan_id`, `title`, `state`, `revision`, `op_count` (write) |
| `taxonomy.save` | `version`, `updated_at` (the value read: a taxonomy written since is refused, `data.reason` `stale`), `taxonomy`, `template`, `status` (`draft` default, or `validated`), `reason`, `via` (`elicitation`, set by the MCP facade, or `view`, set by `view.act`) | `version`, `status`, `created`, `changed`, `file`, `summary`, `warnings`, `policy` (the policy version this validation put in force, else `null`; Phase 37) (write; validating needs a person or a form). See [MCP surface](mcp-surface.md#taxonomy-tools) |
| `kb.taxonomy` | `version` (default: the latest); `limit` (1 to 5,000, default 200) | `version` (0: none), `status`, `taxonomy`, `versions`, `target_version`, `templates`, `summary`, `gaps`, `truncated`, `problems`. Read-only; the MCP resource `tct://kb/taxonomy` serves it |
| `plan.add_ops` | `plan_id`; `ops` (1 to 1,000 typed ops) | the same as `plan.create` (write; one bad op rejects the whole call with `data.errors`) |
| `plan.preview` | `plan_id`; `limit` (1 to 5,000, default 200) | `plan_id`, `revision`, `state`, `confirm_token`, `ok`, `counts`, `changes`, `checks`, `truncated`, `approval` (`{mode, required, decided}`: `decided` when every operation carries out a decision the user took, Phase 37), `title`, `rationale`, `rejected`, `folders`, `intents` (a plan under a taxonomy: per category `{category, name, folder, definition, why, unless, documents}`, largest first; `counts` also holds `by_code`, the number of checks per code) (write: it stores the state and the token) |
| `plan.state` | `plan_id` | `plan_id`, `revision`, `state`, `rejection`, `approved_via`, `job_id`: where a plan stands, without a new preview (`plan_wait` polls it) (read-only) |
| `plan.apply` | `plan_id`; `confirm_token` | `plan_id`, `job_id`, `state` (write, task-capable: the plan runs as a job of kind `plan_apply`) |
| `plan.approve` | `plan_id`; `confirm_token`; `via` (`elicitation`, set by the MCP facade, or `view`, set by `view.act`) | `plan_id`, `state`, `approved_by`, `via` (write; a person, the facade after a form, or a view) |
| `plan.amend` | `plan_id`; `revision`; `remove` (operation numbers); `retarget` (`{seq, dest_dir}`, moves only); `via` (`view`) | `plan_id`, `revision`, `state` (write; a person or a view; no tool exposes it). See [Safety and policy](safety-policy.md#plan-lifecycle) |
| `plan.reject` | `plan_id`; `revision`; `note` (at most 500 characters); `via` (`view`) | the same as `plan.amend` (write; a person or a view; no tool exposes it) |
| `policy.propose` | `policy` (the rules), `rationale` (1 to 500 characters) | `version`, `digest`, `status`, `created` (write, any caller) |
| `policy.approve` | `version` (default: the newest proposal), `digest`, `via` (`elicitation` or `view`) | `version`, `digest`, `status` (write, a person or a form) |
| `policy.revoke` | none | `revoked` (version numbers; write, any caller) |
| `kb.policy` | `version` (default: in force, else newest) | `version` (0: none), `mode`, `approved` (the version in force here, or null), `digest`, `policy`, `versions`, `problems`, `note`. Read-only; the MCP resource `tct://kb/policy` serves it. See [Safety and policy](safety-policy.md#policy-mec-21) |
| `placement.suggest` | `selection` (`docs`, `path_prefix`), `taxonomy_version`, `calibrate` (all optional) | `job_id` (write, task-capable: a job of kind `placement`, resumable by running again). See [MCP surface](mcp-surface.md#placement-tools) |
| `placement.calibrate` | the same as `placement.suggest` | `job_id` (the same job with `calibrate` true; its result is `{taxonomy_version, calibration {thresholds, decisions, validated}}`). See [Safety and policy](safety-policy.md#policy-mec-21) |
| `placement.set` | `placements` (1 to 200), `source` (`model` default, or `human`), `run_id`, `model`, `via` | `written`, `unchanged`, `dropped` (write; `human` needs a person, a form or a view, or the user's word relayed in the chat by an `mcp:*` actor (producer `chat`, gate G4); `via` `elicitation` takes at most 20). See [MCP surface](mcp-surface.md#placement-tools) |
| `review.get` | `batch_id` (a run id), `offset`, `limit` (1 to 2,000, default 200) | `batch_id`, `kind` (`ventilation`), `total`, `rows` (each `{doc_id, path, title, proposal, alternatives, decided, sure, note}`, `sure` when the run filed it without the user, the undecided and least sure first, what the user already chose last), `options`. Read-only; the review view calls it |
| `review.decide` | `batch_id`, `decisions` (1 to 2,000 of `{doc_id, action, value}`; `action` `accept`, `change` or `skip`), `via` | the same as `placement.set` (write, a person or a form; records `validated` placements) |
| `placement.page` | `run_id` (default: the newest), `undecided_only`, `offset`, `limit` (1 to 5,000, default 100) | `run_id`, `taxonomy_version`, `counts`, `total`, `rows` (read-only) |
| `placement.plan` | `run_id` (default: the newest), `rationale` (1 to 500 characters) | the same as `plan.create`, `remaining` and `unsure` (write; a plan of the decided documents, at most 10,000 operations; `remaining` counts the documents left for the next plan, made after this one is applied; `unsure` counts the decided documents left out because they are below the policy threshold, in `policy` mode with a policy in force for the run's taxonomy version, Phase 37; with nothing sure, `invalid_argument` with `data.reason` `nothing_to_do` and `data.unsure`) |
| `bundle.candidates` | `selection` (`docs`, `path_prefix`; optional) | `job_id` (write, task-capable: a job of kind `bundle_candidates`, not resumable). See [MCP surface](mcp-surface.md#bundle-candidates-and-registers) |
| `bundle.page` | `run_id` (default: the newest), `offset`, `limit` (1 to 500, default 50) | `run_id`, `counts`, `warnings`, `total`, `groups` (read-only) |
| `kb.export` | `registers` (default: `decisions`, `glossary`, `actors`, `chronology`; also `index`, `manifest`), `folder`, `rationale` (at most 500 characters) | `files` (each `{name, path, outcome}`), `plan_id` (null unless a `folder` needed a plan) (write) |
| `capitalise.page` | `selection` (`docs`, `path_prefix`), `pending_only`, `offset`, `limit` (1 to 500, default 100) | `total`, `rows` (read-only). See [MCP surface](mcp-surface.md#capitalisation-tools) |
| `capitalise.set` | `items` (1 to 200 of `{doc, value, justification}`), `model` | `written`, `unchanged`, `guarded`, `dropped` (write; records `proposed` values, never over a user's choice on the same content) |
| `capitalise.review` | `offset`, `limit` (1 to 2,000, default 200) | the shape of `review.get`, with `batch_id` `current` and `kind` `capitalisation` (read-only; the view calls it) |
| `capitalise.decide` | `decisions` (1 to 2,000 of `{doc_id, action, value}`), `via` | the same as `capitalise.set` (write, a person or a form; a form takes at most 20). `value` is needed except to `skip`: for `accept`, the disposition seen (dropped as `changed` if the proposal differs now) |
| `capitalise.plan` | `rationale` (1 to 500 characters) | the same as `plan.create`, with `remaining` and `guarded` (write) |
| `bundle.upsert` | `bundle_id`, `subject`, `synthesis`, `members`, `relations`, `status` (`proposed` default, `validated`, `rejected`), `source`, `producer`, `confidence`, `reason`, `via` | `bundle_id`, `created`, `changed`, `status`, `relations` (write; anything the user's word is on needs a person or a form). See [MCP surface](mcp-surface.md#bundle-tools) |
| `bundle.get` | `bundle_id` | the bundle with `members` (and each one's `action`), `relations`, `contradictions` (only those that change which document to read), `others` (the number of the bundle's other contradictions), `text_withheld` (read-only; the MCP resource `tct://bundle/{id}` serves it) |
| `bundle.review` | `offset` (default 0); `limit` (1 to 2,000, default 200) | a `Review` of kind `bundles`: `batch_id` `current`, `total`, `rows` (one per bundle: `doc_id` the bundle id, `path` the canonical member's, `title`, `proposal` `{value: validated, confidence, stage}` with `stage` `sure` or null, `alternatives` the other members as `{value: role, label: path}`, `decided`), `options` `validated` and `rejected` (read-only). Proposed bundles first, the sure ones first; decided ones last. See [MCP surface](mcp-surface.md#bundle-tools) |
| `bundle.decide` | `decisions` (each `{doc_id: a bundle id, action: accept\|change\|skip, value}`); `via` | `written`, `unchanged`, `dropped` (each `{doc, reason}`: `unknown_value` or `changed`) (write; a person or a form or a view: the CLI, the app or the `bundles` view; no MCP tool). `accept` validates a bundle that is still proposed; `change` sets `validated` or `rejected`. Each one is a `bundle.upsert` by the user |
| `view.token` | `view` (`plan`, `policy`, `taxonomy`, `review`, `capitalisation` or `bundle`), `id`, `scope` (`link` or `bridge`) | `token`, `kb`, `lang` (read-only; no tool exposes it) |
| `view.load` | `view`, `id` | `view`, `id`, `kb`, `lang`, `data` (the result of the command of that view, see [MCP surface](mcp-surface.md#mcp-apps)). Not read-only: a preview stores the `confirm_token` |
| `view.act` | `view`, `id`, `action`, `args`, `token` | the same as `view.load`, after the act (write). `load` needs no token; each view has its own other actions; an `mcp:*` actor needs the bridge token to act. A *read* action (the subgraph view's `doc`, `text` and `concept`) gets no `via` and no view target, and its result is in `opened` with `data` empty (Phase 37) |
| `plan.undo` | `plan_id` (default: the last applied plan) | `plan_id`, `state`, `counts` (`reverted`, `kept`) (write, user-only) |
| `plan.migrate_quarantine` | none | the same as `plan.create` (write, user-only) |
| `trash.list` | `older_than_days` (optional) | `batches` (each `{batch, at, reason, plan_id, entries}`) (read-only) |
| `trash.restore` | `batch`; `path` (optional) | `batch`, `restored` (each `{original, to}`), `skipped` (write, user-only) |
| `trash.purge` | `batches` (1 to 1,000 names) | `purged`, `files` (write, user-only) |
| `kb.diff` | `since`: a date, a date-time with a time zone, a history event id or a scan id; `limit` (1 to 5000, default 200) | `since` (the point, as a UTC instant), `new`, `modified`, `moved` (each `{from, to}`), `missing`, `truncated` |
| `kb.stats` | `depth` (1 to 8, default 1) | `documents`, `by_state`, `duplicates`, `contents`, `size_bytes`, `formats`, `folders` (each `{path, documents}`), `years`, `coverage` |
| `kb.check` | `limit` (1 to 500, default 50) | `v` (1), `last_scan`, `findings` (read-only). See [Workflows](workflows.md#health-check-tct-check-prompt-check-phase-32-partial-phase-36-full) |
| `kb.status` | `path` (a base-relative folder), `state` (a list), `type`; all optional | `v` (1), `kb`, `filters`, `last_scan`, `jobs`, `documents`, `files`, `knowledge`, `reliability`, `suggestions`, `readme` (the state of the root README: `none`, `current`, `edited`, `no_markers`, `damaged`, `missing` or `unreadable`; Phase 34) (see [Document state](document-state.md#tct-status)) |
| `kb.migrate` | `path`; `dry_run` (default `false`); `profile` (a built-in id, default: the best fit) | `status` (`preview`, `migrated`, `resumed` or `nothing_to_do`), `kb_id`, `root`, `profile`, `counts` (`documents`, `quarantined`, `archived`, `entities`, `relations`, `events`, `archive_entries`, `skipped`), `problems`, `quarantine_plan` (`pending` or `none`), `quarantine_moves` (each `{source, to}`), `renamed_to` |
| `kb.list` | none | `bases`: the bases this machine has opened, newest first, each `{kb_id, root, name, last_open, exists, open}` (read-only, no base needed). It reads `kbs/<kb_id>/kb.json` of the local state (`roots[0]`, `last_open`) and the `name` of the base's `kb.toml`; `exists` is false when the folder no longer holds `.tct/kb.toml`; `open` is true when the engine has it open. A broken `kb.json` is still listed, with no name |
| `kb.forget` | `kb_id` | `kb_id`, `forgotten` (true). Takes a base off the list `kb.list` gives: it sets `forgotten` in `kbs/<kb_id>/kb.json` of the local state. Nothing is deleted (the folder, its `.tct` and the local state stay); opening the base again lists it again. Refused (`invalid_argument`) while the base is open; `kb_not_found` for an id the list does not hold (the app's "Remove from the list" button, for the bases whose folder is gone) |
| `plan.list` | `states` (a list of plan states, default all); `limit` (1 to 200, default 50) | `plans` (newest first, each `{plan_id, title, state, created_at, updated_at, ops, rejected}`), `skipped` (plan files that could not be read: damaged, or from a newer telcontar) (read-only) |
| `settings.get` | none | `language` (`null`: never chosen), `routing`, `egress`, `approval_mode` (shown, never changed from the app) (read-only, no base needed) |
| `settings.save` | `language` (`en`, `fr`, `de`; `null` clears it); `routing` (task name to `local` or `runtime`; an unknown task is `invalid_argument`); `egress` (`mode`, `local_runtimes`) | the `settings.get` result after the change (write, user only, no base needed). It writes `config.toml` with `update_user_config` and reloads the engine's config. It never changes the approval mode or the model providers (those are `runtime.*`) |
| `runtime.providers` | none | `providers` (each `{id, base_url, model, api, api_version, price_input_per_m, price_output_per_m, has_key, active}`; `has_key` is `null` when the OS keyring cannot tell), `active` (the `[runtime]` provider); never a key (read-only, user only, no base needed). See [App & runtime](app-runtime.md#embedded-runtime-adr-05-adr-15) |
| `runtime.provider_set` | `id` (lower-case letters, digits, `-`, `_`); `base_url` (https, or http to `localhost`, `127.0.0.1` or `::1`); `model`; `api` (`chat_completions` default, or `responses`); `api_version` (Azure OpenAI only); `price_input_per_m`, `price_output_per_m` (the user's own price, at least 0); `use` (default `false`: also set `[runtime] provider`) | the `runtime.providers` result after the change (write, user only, no base needed). It replaces the entry wholesale: a field left unset is removed from `config.toml`. It reloads the engine's config |
| `runtime.key_set` | `provider`; `key` (a secret, at least one character) | `provider`, `stored` (write, user only, no base needed). The key goes to the OS keyring and never comes back; `keyring_unavailable` when there is none |
| `runtime.check` | `provider` (default: the `[runtime]` provider) | `provider`, `model`, `reasoning_effort` (the effort the endpoint accepted, `null` when none is sent) (read-only, user only, no base needed). It sends one short request (16 tokens, 30 s). `model_unavailable` with `data.reason` `no_provider`, `unknown_provider`, `bad_base_url`, `bad_config`, `no_model`, `no_key`, `bad_key`, `unknown_model`, `unreachable` or `refused` |

| `runtime.serve` | `worklist_id`; `budget_tokens` (at least 1: the estimate the user agreed to); `run_id` (the placement run a `P` worklist fills) | `job_id` (write, task-capable, user only; a job of kind `runtime_serve`). Phase 37, AL3b. See [App & embedded runtime](app-runtime.md#headless-runs-al3b) |
| `runtime.chat` | `text` (1 to 20,000 characters); `chat_id` (go on with this chat; none starts a new one); `prompt` (`check`, `discover`, `ask`, `taxonomy`, `ventilate`, `bundles` or `capitalise`: start from that journey's prompt, the text being its extra instructions, or the question for `ask`) | `job_id`, `chat_id` (write, task-capable, user only; a job of kind `runtime_chat`, one turn at a time per base). Events `runtime.chat.text`, `.tool`, `.view` and `.ask`; the job's result is the `ChatReport`. Phase 37, AL3c. See [App & embedded runtime](app-runtime.md#dialogue-al3c) |
| `runtime.answer` | `request_id`; `action` (`accept`, `decline` or `cancel`); `content` (with `accept`: the form's fields) | `request_id`, `action` (write, user only, no base needed). Answers a form a chat turn asked (`runtime.chat.ask`); an unknown or already answered `request_id` is `invalid_argument`. Phase 37, AL3c |
| `runtime.chat_events` | `chat_id` (at most 100 characters); `since` (an integer, at least 0, default 0: the `next` of the last answer) | `events` (each `{type, seq, job_id, ...}`: `runtime.chat.text`, `.tool`, `.view` and `.ask`), `next` (read-only, user only, no base needed). For a page that polls while a turn runs; an unknown chat gives no events. Phase 37, AL12. See [App & embedded runtime](app-runtime.md#dialogue-al3c) |
| `setup.facts` | none | `language`, `runtimes` (each `{id, label, detected, connected}`), `provider`, `model_lines`, `fits`, `profiles`, `default_profile` (read-only, no base needed). What the app's setup wizard asks. Phase 37, AL5b. See [Integration & deployment](integration-deployment.md#setup-wizard-int-06-phase-37) |
| `setup.plan` | `answers` (the model of the `tct setup --answers` file); `key` (a secret, optional, never in `answers`) | `steps` (each `{name, changes, notes}`), `digest` (read-only, no base needed: nothing changes). The digest covers the step names and their changes, not the notes. Phase 37, AL5b |
| `setup.apply` | `answers`, `key?`, `digest` (from `setup.plan`) | `job_id` (write, task-capable, user only, no base needed; a job of kind `setup`, exclusive). It computes the plan again: a different digest is `invalid_argument` with `data.reason` `stale_digest`. The job's result is `{steps}`. The key goes to the job through the daemon's memory only. Phase 37, AL5b |
| `graph.subgraph` | `seed` (base64url JSON list of 1 to 50 node ids of at most 200 characters; at most 8 KB) | `seed`, `engine`, `seeds`, `nodes`, `relations`, `truncated` (read-only: the cited nodes and their direct neighbours, at most 200 rows; a runtime under local-only mode gets no free-text property). Phase 37, AL4. See [MCP surface](mcp-surface.md#graph-tools) |

The eight `runtime.*` commands (Phase 37, AL3a, `runtime.serve` in AL3b, `runtime.chat` and `runtime.answer` in AL3c, `runtime.chat_events` in AL12) call `require_user`: any `mcp:*` actor, the `daemon` and
the `system` actors get `approval_required`. No MCP tool exposes them, so a model never chooses where
its own calls go or with which key, nor starts a paid run. `runtime.serve` also fails with
`egress_blocked` (`data.reason` `local_only`) when the base or the user's config is local-only and the
embedded job client is not declared local, with `model_unavailable` when there is no provider or key
(checked before the job starts), with `kb_read_only` on a read-only base, and with `job_running`
while an `analyze`, `scan`, `plan_apply` or `runtime_serve` job runs (and `kb.analyze` and
`plan.apply` now refuse while a `runtime_serve` job runs). The job stops at
`min(2 × budget_tokens, cap_tokens)`, with no cap when `cap_tokens` is 0; its result is the
`ServeReport`: `worklist_id`, `batches`, `items`, `remaining`, `failed` (documents the model could
not finish, offered again by the next run), `requests`, `input_tokens`, `output_tokens`,
`total_tokens`, `limit_tokens`, `stopped` (`done`, `limit`, or `error` when the provider keeps
refusing) and `price_usd` (at the user's price for the provider, `null` when none is set). The language of a headless run is the
base's pin, else the user's, else `en` (put in the job's parameters when `runtime.serve` starts; since
AL6, before it the user's config only): it decides the instructions of telcontar's MCP server that
the runtime sends to the model. `runtime.chat` and `runtime.answer`
(AL3c) are user-only too, in `telcontar/core/commands/chat.py`: `runtime.chat` fails with
`egress_blocked` (`data.reason` `local_only`) as `runtime.serve` does, and with `model_unavailable`
when there is no provider or key (checked before the job starts). The turn runs as the actor
`mcp:tct-embedded-chat`, stops at 30 model requests or the base's `cap_tokens` (none when 0), and
its `ChatReport` is `chat_id`, `text`, `tools` (called, in order), `requests`, `input_tokens`,
`output_tokens`, `total_tokens`, `stopped` (`done` or `limit`) and `price_usd` (the user's price,
else `null`). The events are sent by `engine.notify` to the subscribers of `events.subscribe`, each
with `chat_id` and `job_id`: `runtime.chat.text` (`delta`), `runtime.chat.tool` (`tool`),
`runtime.chat.view` (`view`, `id`) and `runtime.chat.ask` (`request_id`, `message`, `schema`: a form
of the server, for the user); the end of a turn is the job's own state event with the report. Since
AL12 each event is also kept (with a `seq`) in a buffer that `runtime.chat_events` reads, because the
app has no event stream and polls. The
daemon sets `Engine.view_link` to its own `view_link`, so the embedded runtime's `view.link` call
gets a browser link. They import `telcontar.agent` inside each command, because
`runtime.py` is loaded at every engine start and the runtime packages are heavy.

`kb.init` is a write command that needs no open base. It raises `invalid_argument` for a `profile`
that is not a built-in id (the hint lists the ids); a local profile is chosen later, in
`.tct/kb.toml`. `kb.open`, `kb.close` and `kb.log` are
read-only commands: the engine does not refuse them on a read-only base. `kb.open` keeps the base
open in the engine, and returns the handle that is already open when the root is. `kb.close` refuses
with `job_running` while a job on the base is not final, then closes the base. `kb.log` needs a
base (the `kb` argument, or the single open base) and lists its history, newest first.
`kb.rebuild` is a write command that needs a base. It refuses a read-only base with `kb_read_only`
and a base with a job that is not final with `job_running`. It is synchronous, not a job; scope
`graph` or `all` rebuilds the knowledge graph (see
[Knowledge model](knowledge-model.md#graph-engine-and-access-layer-mec-08-adr-09)). `kb.scan` is a write command that needs a base and is task-capable: it returns
`{job_id}` at once, and the scan summary is the job's result (follow it with `job.status` or
`job_wait`). A scan that is already running raises `job_running` (`data.job_id`), a read-only base
raises `kb_read_only`, and an `interrupted` scan job of the base is resumed under the same id. It
works with the in-memory job store too, where jobs are not durable. `doc.list` is a read-only
command that needs a base and works on a read-only one; its `cursor` is the `doc_id` of the last
item of the previous page, and `next_cursor` is null on the last page. Its `level` (`L0` to `L4`,
also the value of the `level` filter; another value raises `invalid_argument`) starts at `L1` for a
document that the scan pre-qualified, else `L0`, and rises with the sources of the profile's
required fields (see [Document state](document-state.md#knowledge-axis)); `doc.get` gives its
`level` the same way. `doc.get`, `kb.diff` and `kb.stats` are
read-only commands that need a base. `doc.get` finds the document by id, else by path (a path that
several documents have goes to the one that is not missing); an unknown one raises
`invalid_argument`. Its `fields` map each field name to the value a reader sees (the strongest
source wins) with its provenance, an `owner` (`doc` or `content`), `stale` (the list of stale
reasons, empty when the value is current) and `reliability` (the source weight times the
confidence, 4 decimals); `markers` is
`{excluded, quarantined, failed}`; `same_content` lists the other live paths with the same bytes.
`kb.diff` reads only the projection. A document is `new` if it was first seen after the point,
`modified` or `moved` (a rename counts as moved) if its last change is after the point and it was
first seen before, and `missing` if it went missing after the point; so a document changed twice
shows only its last change. A date or a date-time includes the instant; an event or scan id
excludes it, and an id that is neither raises `invalid_argument`. Each list is sorted by path and
cut to `limit`, and `truncated` says so. `kb.stats` is deterministic (no timestamp, every list
sorted). Only live documents (neither missing nor ignored) count, except `by_state`, which counts
all; `folders` groups by the first `depth` path segments (`.` for the root); `years` comes from the
merged `date` field; `coverage` counts the live documents that have each field. `kb.status` is a
read-only command that needs a base, with no absolute path in its result; its model `KbStatus` is
the one schema of `tct status --json` and the future MCP `kb_status`. `kb.migrate` is a write
command that needs no open base (`needs_kb=False`); its steps are under
[Migration from 1.x](migration-1x.md#implementation-phase-30). `kb.open` and `kb.init` raise
`migration_required` (`data.path`) for a folder that holds `.organizer/` and no `.tct/` (`kb.open`
also from a sub-folder of it). What the commands do on disk
is in [Repository](repository.md#creating-and-opening-a-base); the history is under
[Journal](repository.md#journal), the index under [`state.db`](repository.md#statedb), and the scan
and `doc.list` under [Document state](document-state.md#file-axis).

`InProcessClient(home=None, config=None, *, engine=None)` runs the core inside the caller. It
builds an `Engine` (the command dispatcher: open-base table, job runner, event fan-out) from a
`TctHome` and a `UserConfig`; without a `home`, it resolves one from the environment once, at
construction (see [Local state](repository.md#local-state)).

`connect(*, user_home=None, in_process=False, client="cli")` (`telcontar.core.client`) is what a
facade starts from. By default it returns a `DaemonClient` for `TctHome.from_env()`; `client` names
the facade (`cli`, `mcp:<name>`, `app`) and becomes the actor in the history. With `in_process` it
returns an `InProcessClient` whose engine uses a `RoutingJobStore` (durable jobs per base). Both get
the given `user_home`, so that `kb.init` refuses to make a base of the user's home folder; the CLI
passes `telcontar.core.home.user_home()`, the one place that calls `Path.home()`. The module imports
neither `Engine` nor the state layer at module level (the MCP facade needs a fast start).

**JSON round-trip rule.** `InProcessClient.call` passes its parameters and its result through
JSON (`json.dumps` with `allow_nan=False`, then `json.loads`), so it behaves like the daemon
socket: a value that would not cross the socket fails in a test, not in Phase 31. Parameters that
are not JSON-serialisable raise `invalid_argument`; a result that is not raises `internal`. What
the caller receives is a fresh copy: tuples come back as lists and keys as strings.

## Daemon lifecycle

1. A client resolves the endpoint of its `TctHome` (`telcontar.daemon.endpoint.resolve`), so each
   home has its own daemon. On Windows it is the named pipe
   `\\.\pipe\telcontar-<sha(SID)[:16]>-<sha(home.lower())[:8]>`. Elsewhere it is the Unix socket
   `<home>/daemon/daemon.sock`; if that path is over 100 bytes, it is
   `/tmp/telcontar-<uid>/<sha256(home)[:16]>.sock`. It is never `$XDG_RUNTIME_DIR`, which not every
   session sets.
2. If nothing answers, the client takes the start lock (`<home>/daemon/start.lock`), starts
   `[python, -m, telcontar, daemon, --home, <root>, --user-home, <path>]` (a frozen build starts
   `[tct, daemon, ...]`) and waits up to 20 s for the handshake (`TCT_DAEMON_START_TIMEOUT` changes it; Gate G2 showed 5 s fails on a managed Windows PC, where Python starts in 5 to 6 s). The lock prevents two clients from
   starting two daemons. The daemon gets its folders as arguments, never from the environment,
   because a WMI launch inherits none. On Windows the launch order is: not in a Job Object, a plain
   detached process; in one, break away from it; if the job forbids that, WMI; if WMI fails, start
   inside the job (the jobs then resume at the next start, D-08). `daemon.status` reports
   `in_job_object`.
3. **Handshake**: the client sends `rpc.hello {protocol, version, client}`. `PROTOCOL` is 1. An
   older client is refused with `not_supported` (`data` holds `daemon_protocol` and
   `client_protocol`). A newer client makes the daemon drain: it refuses task-capable calls (such as
   `kb.scan`) with `not_supported`, then stops once no job runs, so that the client can start the
   matching version (upgrade path). A different package `version` with the same protocol is only
   logged. The reply lists `read_only_methods`, taken from the command registry, so that a client
   never imports the registry.
4. The daemon opens bases on demand and holds one **writer lock per base** (`state.db` exclusive
   lock + a lock file in the local folder). The lock lives in each user's local state, so it
   guarantees one writer only for the same user; a base shared by several users is outside the
   model (ADR-19: one user per base).
5. **Idle stop**: no connected client and no running job for `idle_timeout` (`config.toml`
   `[daemon] idle_timeout`, in seconds, default 900, a float is allowed; `tct daemon --idle-timeout`
   overrides it) → clean shutdown (checkpoint jobs, close bases). It never stops while a client is
   connected or a job runs. The app calls `settings.get` every minute while it is open, so an open
   app keeps the daemon running. `SIGTERM` and `daemon.stop` interrupt the running jobs: each is
   recorded as `interrupted` with its checkpoint and resumes when its base opens next
   (`daemon.stop` returns `{stopping, interrupted}`).
6. **Crash recovery**: the daemon runs its engine with `auto_resume`: when a base opens, its
   interrupted jobs of a kind in `commands.job.RESUMABLE` (`kb.scan` and `placement.suggest`
   register themselves) restart from their checkpoint (a `placement` job runs again from the start); the others are marked `failed` ("cannot resume"). A second `tct daemon` on
   the same home exits 0 at once (`daemon.lock`).
7. Files in `<home>/daemon/`: `daemon.lock` (one daemon per home), `start.lock`, `daemon.pid`
   (emptied, not deleted, when the daemon stops), `daemon.log` (rotated, 1 MB x 3: method,
   duration and error code only, never params or results, so no document content) and `daemon.err`.
   telcontar calls no deletion API (MEC-18): a stale socket is replaced by binding beside it and
   renaming over it, and a stopped daemon leaves its socket file (connecting to it is refused).

## IPC protocol

- JSON-RPC 2.0, newline-delimited (NDJSON), over the pipe/socket; a line is at most 16 MiB
  (`telcontar.daemon.protocol`). Methods mirror core commands (`kb.status`, `kb.scan`,
  `job.status`, …); the daemon answers six itself: `rpc.hello`, `daemon.status`, `daemon.stop`,
  `events.subscribe`, `view.link` and `app.link`. Every other method goes to `Engine.call`, with the client name
  of the hello as the actor (`cli`, `mcp:<name>`, `app`).
- Errors are `{"code": -32000, "message", "data": TctError.to_dict()}`. Events are notifications
  with `method: "event"`.
- Paths that cross IPC must be absolute, because the daemon does not share the client's working
  folder: the `path` of `kb.init`, `kb.open` and `kb.migrate`, and any `kb` reference that is not a
  base id; otherwise `invalid_argument`.
- Access control: the OS, with no network port. On Linux the socket has mode `0600` in a `0700`
  folder, and `SO_PEERCRED` is checked on both ends. On Windows the pipe has an owner-only DACL,
  `PIPE_REJECT_REMOTE_CLIENTS` and the first-instance flag, and the client checks that the server
  process runs as the same user (its process token, not the pipe owner, since an elevated daemon
  owns its pipe as Administrators); the check fails closed.
- `DaemonClient` connects lazily. A read-only method is resent once after a lost connection; a
  write raises `daemon_unavailable` ("may or may not have run"). `subscribe()` gives each iterator
  its own queue and yields `{"type": "daemon.reconnected", "kb": null}` first after a daemon
  restart. Facades never call `kb.close` (it would close the base for every client); `aclose()`
  only disconnects.
- The local HTTP server of the views is described below.

## Local view server

*Implemented in Phase 35 (AJ5; `telcontar/web/server.py`, `telcontar/web/pages.py`, DEP-02).*

`view.link {view, id, kb?}` (a daemon method, read-only) returns `{url}`,
`http://127.0.0.1:<port>/ui/<view>/<id>?t=<token>`, with a `link` token. The first call starts the
server, in a thread of the daemon, on `127.0.0.1` and a random port.

| Route | Purpose |
|---|---|
| `GET /ui/<view>/<id>?t=<token>` | the built page; a token that is wrong or too old gives a small HTML page in the browser's language, with status 403 |
| `GET /api/<view>/<id>` | `view.load` |
| `POST /api/<view>/<id>/<action>` | `view.act`, body `{"args": {…}}`, `application/json`, at most 1 MiB |

- **Checks.** Every request needs the server's own `Host` (against DNS rebinding), no `Origin` or
  its own, and a `link` token of that view and object (`?t=` for the page, the `X-Tct-Token` header
  for `/api/`). A `POST` also needs its own `Origin`.
- **Token.** Valid 12 hours, not single-use, no cookie; a daemon restart voids it. The page removes
  it from the address bar, so a reload needs the link again.
- **Actor.** The calls run as `app`, a person: an approval or any other act from a page needs
  nothing else.
- **Headers.** A CSP that runs only the page's own inline scripts (by SHA-256 hash, no `eval`) and
  connects only to itself; `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  `Cache-Control: no-store`. Requests are not logged (the URL holds the token).
- **Errors** are `TctError` JSON: 400 `invalid_argument`, 404 `*_not_found`, 409 others, 500
  `internal`. Refusals of the server itself are `{code, message}` (403, 404, 413, 415).
- An open page reloads its data every 30 s, which keeps the daemon from stopping when idle. The
  server stops with the daemon.

### The app (Phase 37, AL1)

*Implemented in Phase 37 (AL1; `telcontar/web/server.py`, `telcontar/core/views.py`,
`telcontar/daemon/server.py`, `telcontar/cli/commands/app.py`). Design:
[App & embedded runtime](app-runtime.md#the-app-shell-al1).* The same server also serves the app.

`app.link {}` (a daemon method, read-only, listed in `DAEMON_READ_ONLY`, so it is resent after a lost
connection) starts the server if needed and returns `{url}`, `http://127.0.0.1:<port>/app?t=<boot
code>`. Any `mcp:*` client gets `approval_required`: the app is for the user's own programs, never an
AI client.

| Route | Purpose |
|---|---|
| `GET /app` | the app page (`views/app`, built into `telcontar/web/views/app.html`), with the same CSP as the views; it holds no secret |
| `POST /api/session` | body `{"code": <boot code>}`; answers `{"token": <app token>}`; a code that is used, expired or invalid is `403 bad_token` ("This link is used or too old: run `tct app` again.") |
| `POST /api/call/<method>` | body `{"params": {…}}`, header `X-Tct-Token` (an `app` token); runs `<method>` as the actor `app` and answers its result |

- **Tokens.** Scopes are now `link`, `bridge`, `boot` and `app`. A `boot` token lives 60 s
  (`BOOT_TTL_SECONDS`) and is spent once: the server keeps a locked set of used codes, so a URL seen
  later (history, a screen share) opens nothing. An `app` token lives 12 hours, is bound to no base,
  and survives only until a daemon restart.
- **Allow-list.** `/api/call` accepts only `APP_METHODS`: `kb.list`, `kb.forget`, `kb.open`, `kb.init`,
  `kb.scan`, `kb.status`, `kb.policy`, `kb.taxonomy`, `kb.log`, `kb.set_lang`, `plan.list`,
  `plan.undo`, `trash.list`, `trash.restore`, `job.status`, `view.load`, `view.act`, `settings.get`,
  `settings.save`, `profile.get`, `profile.save`, `runtime.providers`, `runtime.provider_set`,
  `runtime.key_set`, `runtime.check`, `runtime.chat`, `runtime.answer`, `runtime.chat_events`,
  `setup.facts`, `setup.plan` and `setup.apply` (31 methods; `kb.forget` came with the Gate G5 first run; AL12 added the three dialogue commands;
  AL5b added the three `setup.*`; AL2a added `kb.init`, `kb.scan`, `plan.undo`, `trash.list`
  and `trash.restore` for the bases and journal screens; AL2b added `kb.set_lang`, `profile.*` and
  the four provider commands for the settings screen; `runtime.serve` is not in it). Another method is `404 not_found`; a `link` or `bridge` token
  is `403 bad_token`. Never `trash.purge` (the one deletion stays in the terminal), nor
  `plan.approve` or `policy.approve` directly: an approval goes through `view.act`, from the view
  that showed what is approved.
- **Checks.** Every request needs the server's own `Host`. A write (`POST`) needs the page's own
  `Origin`; a read (`GET /app`) takes no `Origin` or its own. The body is JSON only (415 otherwise),
  at most 1 MiB (413), and an object (400). The daemon's absolute-path guard also applies to calls
  from the page: a relative `path` or `kb` is `invalid_argument`; a base id is accepted.

## `tct mcp`

A stdio MCP server (SDK v2) that runs inside the runtime's process tree, connects to the daemon
with `DaemonClient`, and maps MCP tools/resources/prompts to daemon methods. It holds no state of
its own; if the daemon restarts, it reconnects transparently on the next call. Startup budget:
under 1.5 s to first `initialize` response (it must not import heavy modules).

Implemented in Phase 31 (AF3): `tct mcp [--lang en|fr|de] [--kb PATH]` (since Phase 32 `--lang` has
no default: `telcontar.mcp.run.resolve_language` picks `--lang`, else `lang` in the base's
`.tct/kb.toml`, else `language` in the user's `config.toml`, else `en`). `cli.main.main()` takes an
argparse fast path for `mcp` (`telcontar.mcp.run`), and the module-level `app` is built lazily by
`__getattr__`, so the Typer app and the command modules are not loaded; the Typer `mcp` command
only keeps `tct --help` honest. Nothing but the protocol goes to stdout. The daemon is contacted at
the first tool call, not at `initialize`. The default-base rule, the actor name and the startup
measure are in [MCP surface](mcp-surface.md#rules-for-every-tool). The startup budget is a median under
2 s and a worst run under 3 s (amended at gate G2, 2026-12-08, from 1.5 s: 1.4 to 1.6 s on the dev host,
0.95 s of it the SDK import).

## File watching (MEC-17, part)

*Implemented in Phase 31 (`telcontar.daemon.watcher`).* The daemon watches open bases with
`watchfiles` (chosen over `watchdog` on 2026-12-06: it ships win_arm64 wheels and raises no
read-event noise). One `watchfiles.awatch` task runs per open base. The daemon's 0.2 s tick calls
`Watchers.sync`, so a base opened later gets its watcher at the next tick. Two `[daemon]` keys of
`config.toml` control it: `watch` (default `true`) switches it off, and `watch_debounce` (seconds of
quiet that close a batch, default 2.0).

- `.tct/` is filtered out: a scan writes there, and watching it would be a feedback loop.
- A batch adds the base to a dirty set (reported as `dirty_kbs` by `daemon.status`) and emits the
  event `kb.dirty {kb, at, changes, reason}`. `reason` is null, or `watcher_failed: <ExceptionName>`.
  The MCP facade turns `kb.dirty` into an update of `tct://kb/status`.
- It then starts `kb.scan` with the actor `daemon`, unless the base's `kb.toml` has a top-level
  `auto_scan = false` (a missing key means true). With `auto_scan = false` the base stays dirty and
  no scan starts.
- A batch that arrives while a scan runs sets a follow-up flag, and one more scan starts when the
  running one ends. The dirty mark is cleared when a scan that started after the last batch
  succeeds.
- Any watcher failure (inotify out of watches, a Windows buffer overflow, a missing folder) is
  logged, marks the base dirty and starts a scan, and the watcher is started again after 60 s.

Two points differ from the first design: `auto_scan` lives in each base's `kb.toml`, not in a
user-level setting, and there is no base-level debounce setting (the debounce is the daemon's).
The real Windows behaviour is exercised only by `ci-windows.yml`; the overflow path is tested with
an injected failure. The drop-box ("à classer" folder ventilated automatically) is after 2.0.

## CLI (`tct`)

Typer + Rich; every command has `--json`; exit codes: 0 ok, 1 error, 2 usage, 3 approval needed,
4 budget exceeded.

Implemented so far (Phases 30–32): `init`, `scan`, `log`, `show`, `diff`, `rebuild`, `stats`,
`version` (`tct --version` too), `status`, `duplicates`, `migrate`, `profile convert`, `daemon`, `mcp`,
`undo`, `restore`, `purge`, `plan` (`preview`, `approve`, `apply`, `quarantine-1x`), `install`,
`uninstall`, (Phase 35) `taxonomy` (`show`, `validate`), `policy` (`show`, `approve`,
`revoke`) and `ventilate`, and (Phase 36) `export` and `check`. Each
command is a module in `telcontar/cli/commands/`, imported automatically: adding a
command means adding a file. All of them share `telcontar/cli/app.py`, the one Typer `app`.

- **`--json`** prints the exact core result on stdout (UTF-8, indented by 2; the one exception is
  `tct version --json`, which prints compact `{"name", "version"}` and calls no core command). An
  error is then
  `{"error": {"code", "message", "hint", "data"?}}` on stdout, with the exit code set. Without
  `--json`, the result is rendered with Rich and an error goes to stderr as `error <code>: <message>`
  and a `hint:` line.
- **Exit codes.** 2: `invalid_argument` (and Click usage errors). 3: `approval_required`,
  `plan_not_approved`, `migration_required` and `policy_locked`. 4: `budget_exceeded`. 1: any other error.
- **`--kb <folder|id>`** is on every command except `init` and `migrate` (they take a folder as an
  argument): a base folder or a base id. By default it is the base that holds the current folder.
- **Documents.** `tct show <doc>` takes a document id or a path; a path (relative to the current
  folder) becomes a base-relative POSIX path before `doc.get`. A path outside the base is passed on
  and the core rejects it.

| Command | Purpose | Phase |
|---|---|---|
| `tct init [dir] [--name --profile]` | create a base (`kb.init`); `--profile` defaults to `generic` and must be a built-in id (`invalid_argument` otherwise); there is no `--portable` option while portable bases are refused | 30 |
| `tct scan` | refresh inventory (`kb.scan`), wait for the job, print its summary; a scan interrupted by a crash is resumed; a scan that already runs is joined (via `start_scan`) instead of failing with `job_running` (the MCP `kb_scan` keeps returning `job_running`) | 30, 31 |
| `tct status [--path P] [--state S]... [--type T]` | git-like state (`kb.status`); `--state` repeats and matches any; `--path` is a cwd-relative or absolute path that the CLI makes base-relative. Human output: a `Base` line, then one-row Rich tables `Files`, `Knowledge` and `Reliability`, then `Job` and `Suggestion` lines. Details: [Document state](document-state.md#tct-status) | 30 |
| `tct duplicates` | identical files grouped by content, from the latest scan (`kb.duplicates` since Phase 32; before, built from `doc.list` pages); `--json` prints the core result `{groups: [{content_id, canonical, copies, paths}], files, extra}`; the human output prints "(keep)" after the canonical path of each group; the `kb.status` duplicates suggestion names it | 30, 32 |
| `tct log [--since --until --kind --limit --cursor --oldest-first]` | base history (`kb.log`); `--kind` repeats; newest first by default | 30 |
| `tct show <doc>` | record with provenance (`doc.get`) | 30 |
| `tct diff <since> [--limit]` | changes since a date, a date-time with a time zone, a history event id or a scan id (`kb.diff`) | 30 |
| `tct rebuild --index\|--graph\|--all` | rebuild the local index (`--index`), the knowledge graph (`--graph`) or both (`--all`, also what `--index --graph` means) from `.tct/` (`kb.rebuild`); fails with a usage error (exit 2) with none of them, because a rebuild costs time; the human output prints `index rebuilt: N documents, M contents (K record files read)` and/or `graph rebuilt: N nodes, M relations` (plus the number of records skipped, if any) | 30 (index), 34 (graph) |
| `tct migrate [dir] [--dry-run] [--profile ID] [--yes/-y]` | migrate a 1.x `.organizer/` (`kb.migrate`), scan right after (`scan` in the result holds the scan counts), then offer the one-time copy of the 1.x model settings and key. A folder with `.organizer/` and no `.tct/` makes `kb.open` and `kb.init` fail with `migration_required` (exit 3); the CLI prints that error and does not prompt yet. Its scan joins a scan that already runs, like `tct scan` | 30, 31 |
| `tct stats [--depth]`, `tct sample` | deterministic helpers for skills (`stats` is `kb.stats`; `sample` has its own row below) | 30, 34 |
| `tct version` | print the version (same as `tct --version`) | 30 |
| `tct profile convert <toml> [-o PATH]` | convert a 1.x TOML profile to the Markdown format: stdout by default; `--output` refuses an existing file (`path_exists`) and writes atomically; `--json` prints `{id, version, markdown}`. Reads one file, so it does not go through a `KbClient`: no base, no daemon | 30 |
| `tct daemon [--status] [--stop] [--detach] [--idle-timeout S]` | without an option, run the daemon in the foreground; `--detach` starts it in the background; `--status` and `--stop` call `daemon.status` and `daemon.stop`, and with `--json` print `{"running": false}` and exit 0 when no daemon runs. Hidden `--home` and `--user-home` carry the folders of a launch | 31 |
| `tct mcp [--lang en\|fr\|de] [--kb PATH]` | stdio MCP server (launched by runtimes); `--lang` is optional and has no default: the language is `--lang`, else the base's `kb.toml lang`, else the user's `config.toml language`, else `en` (see [MCP surface](mcp-surface.md#prompts)) | 31, 32 |
| `tct plan preview\|approve\|apply <plan_id>`, `tct plan quarantine-1x` | the plan commands. `preview` prints the changes, the checks, and whether approval is required (`plan.preview`). `approve` needs a person at a terminal (stdin and stderr are TTYs): it prints the preview on stderr, asks "Approve this plan?" (default no) and calls `plan.approve`; there is no `--yes` or `--force`, and without a terminal it fails with `approval_required` (exit 3); declining fails with `plan_not_approved`. `apply` previews, applies an approved plan (`plan.apply`) and waits for the job; exit 3 when the plan is not approved. `quarantine-1x` drafts the plan that moves the 1.x `_quarantine/` files into the trash (`plan.migrate_quarantine`, user-only; see [Migration from 1.x](migration-1x.md#implementation-phase-30)). Details: [Safety and policy](safety-policy.md#approval) | 32 |
| `tct undo [plan_id]` | take back the last applied plan, or the one named (`plan.undo`; the default is the last plan with a `plan.applied` event); files go back, nothing is deleted; prints `plan <id> undone: N reverted, M left as they are`. Details: [Safety and policy](safety-policy.md#plan-lifecycle). User-only | 32 |
| `tct restore [batch] [--path P] [--list]` | put the files of a trash batch back (`trash.restore`; a taken name gets a suffix); `--list` lists the batches (`trash.list`); with neither a batch nor `--list` it is a usage error (exit 2). User-only | 32 |
| `tct purge [batches...] [--older-than-days N] [--list] [--yes]` | delete trash batches for good (`trash.purge`), the only deletion in the product; names batches, or takes those older than N days; `--list` lists only; asks for confirmation unless `--yes`; usage error (exit 2) with no batch, no `--older-than-days` and no `--list`. User-only | 32 |
| `tct sample [--session ID] [--json]` | show the next discovery round (`discovery.sample`), opening a session if none is open: `Session <id>, round N: M documents of P`, one line per pick (`path [reason: detail]`), the zones read, the zones not read yet, and the stop state (`covered`, `stable`, `agreed`, then `done` or `keep going`). It is a write command: a round is recorded, and an unsaved round is shown again | 34 |
| `tct contradictions [--all]`, `tct contradictions resolve <id> (--winner KU \| --keep-both) [--justification TEXT]` | list the open contradictions between knowledge units (`--all`: the resolved ones too; `contradiction.list`; it lists every open one, and marks those that change which document to read with "(changes which document to read)", Phase 37), or resolve one (`contradiction.resolve`). `resolve` needs a person at a terminal: without one it fails with `approval_required` (exit 3, reason `person_needed`); it asks "Why" when `--justification` is absent, then asks to confirm (default no), and has no `--yes`; declining fails with `approval_required` (reason `declined`). Exactly one of `--winner` and `--keep-both` (a usage error otherwise). User-only | 34 |
| `tct taxonomy show [--version N]`, `tct taxonomy validate` | `show` prints the categories with the documents placed and in place, the totals and the unreadable files (`kb.taxonomy`; default: the latest version); with no taxonomy it prints the templates of the profile. `validate` needs a person at a terminal: it prints the latest version on stderr, then the consent sentence ("Validating also puts its policy in force: sure filings then run without asking you (the default policy sends nothing to the trash; `tct undo` puts a change back).", Phase 37), asks "Validate this taxonomy?" (default no) and calls `taxonomy.save` with `status` `validated` and the `updated_at` it showed (a taxonomy written meanwhile is refused), then prints `taxonomy vN is validated`, ending with `; policy vM in force` when the validation put a policy in force (`taxonomy.save` result `policy`); there is no `--yes`; without a terminal, or on a no, it fails with `approval_required` (exit 3); with no taxonomy it fails with `invalid_argument` (exit 2) | 35 |
| `tct policy show [--version N]`, `tct policy approve [--version N]`, `tct policy revoke` | `show` prints the mode and the policy in force, else the newest (`kb.policy`). `approve` needs a person at a terminal: it prints the newest proposal (or `--version`) on stderr, asks "Approve this policy?" (default no) and calls `policy.approve`; there is no `--yes`; without a terminal, or on a no, `approval_required` (exit 3); with no proposal, `invalid_argument` (exit 2). `revoke` needs no terminal. `tct plan preview` also prints the policy counts and the operations to check by hand | 35 |
| `tct install <runtime>... [--dry-run] [--json]`, `tct install --list [--json]`, `tct uninstall <runtime>... [--json]`, `tct uninstall --all [--keep-data\|--remove-data] [--json]` | connect telcontar to `claude-code`, `claude-desktop`, `opencode`, `vscode`, `hermes` or `vibe`, or take it back; `--list` prints, for each runtime, whether it is `found` and whether it is `installed`. `tct uninstall setup` (Phase 37) takes back what `tct setup` recorded (see [Integration & deployment](integration-deployment.md#setup-wizard-int-06-phase-37)). `tct install explorer` and `tct uninstall explorer` (Phase 38) add and remove the Windows right-click menu (HKCU, no admin; `not_supported` off Windows; a `Telcontar` key that the install manifest does not record is left alone; an edited key is not removed). `tct uninstall --all` (Phase 38) stops the daemon, then takes back each installed runtime, the setup record, the Explorer menu and the keyring entries of telcontar's providers, removes the fallback socket, and prints a hint for each base's `.tct` folder; it never touches HKLM, the machine policy, the 1.x `~/.telcontar` folder, documents, `.tct` folders or the trash. The data folder goes only with `--remove-data`; `--keep-data` keeps it without asking; with neither, at a terminal (and without `--json`) it asks, default no. `--all` takes no runtime name, and `--keep-data` and `--remove-data` need `--all` and exclude each other (usage error, exit 2). A target that fails is reported and keeps the data folder. User scope only. They do not call the daemon (no `KbClient`): they read and write the runtime's files and `TCT_HOME/install/`. A runtime name that is unknown, or none without `--list`, is a usage error (exit 2). Details: [Runtime integration](integration-deployment.md#tct-install-runtime-int-01-int-04) | 32, 38 |
| `tct explorer <open\|discover\|ventilate\|agent> <folder>` | hidden: the command line that each right-click verb runs (`"<tct>" explorer <action> "%V"`); users do not type it. No action calls a model. `open` opens the app on the dashboard of the base that holds the folder (else on the list of bases); `discover` makes the folder a base when none holds it, scans, and opens the dialogue screen on the discovery journey; `ventilate` scans and runs `tct ventilate` with the local stages only (it needs an existing base: `kb_not_found` otherwise, with a hint to use "Discover this folder" first); `agent` starts, in the folder, the first connected agent found on `PATH` (`claude-code`, `opencode`, `vscode`, `hermes`, `vibe`), else `not_supported`. Explorer opens a console: after a `discover` or `ventilate` result, and after any error, it waits for Enter so the user can read it | 38 |
| `tct analyze [--kb] [--depth L2\|L3] [--reproduce-by PRODUCER] [--model ID] [--run] [--yes] [--json]` | prepares an analysis (`telcontar.cli.commands.analyze`; local actor `cli`): calls `kb.analyze`, waits for the job and prints the worklist id, the number of documents and batches, the estimate (tokens, price if known, local CPU minutes), what was left out (`current`, `blocked`, `skipped`, `failed`) and the warnings. It never calls `worklist.next`: a runtime serves the worklist with the skill `tct-analyse-document`. A `budget_exceeded` failure exits 4; `job_running` is reported, not joined. `--new` and `--stale` are not there yet. With `--run` (Phase 37, AL3b) the embedded runtime does the model pass: after the preparation it prints on stderr "the model will read N documents: about X tokens with its instructions (Y of document text), about Z USD at your price (or: no price set); it stops at twice that, or at the cap of the base" and asks "Run the model now?" (default no). Without a terminal and without `--yes` it fails with `approval_required` (exit 3, `data.reason` `confirmation_needed`); declining also exits 3 (`declined`, nothing sent, the worklist stays ready). It then calls `runtime.serve`, waits for the job and prints "the model read N documents in B batches: … tokens in, … out[, about P USD at your price]" and, when the limit stopped it, "stopped at L tokens; R documents left: run the command again to go on". `--json` gains a `served` object (the `ServeReport`). `--yes` is for scheduled tasks and right-click actions | 33 (preparation), 37 (model pass) |
| `tct ventilate [--path PREFIX] [--calibrate] [--llm] [--yes] [--kb] [--json]` | ventilation inside the approved policy, with the local stages only (`telcontar.cli.commands.ventilate`): runs `placement.suggest` and waits, drafts `placement.plan`, previews it, and applies it only when the preview needs no approval. It never approves: otherwise it fails with `approval_required` (exit 3, reason `person_needed`, `data.plan_id`) and the plan waits. It prints the counts, the operations to check by hand and the `tct undo` hint; with nothing to move it succeeds. When the plan could not take every document, it prints how many are left: run it again after this plan. `--path` is a base-relative prefix. `--calibrate` only measures the stage thresholds (`placement.calibrate`). With `--llm` (Phase 37, AL3b), when documents stay undecided after the local stages, it prepares a placement worklist (selection `placement_run` = the run id) and serves it with the embedded runtime exactly as `tct analyze --run` does (estimate, question or `--yes`, `runtime.serve`, `served` in `--json`); the counts (`undecided`, `llm`, `decided`) are then updated before the plan is made | 35 (CLI), 37 (with embedded runtime) |
| `tct export [decisions\|glossary\|actors\|chronology\|index\|manifest]... [--to FOLDER] [--kb] [--json]` | write the derived registers (`kb.export`; the default is the first four) into `.tct/notes/registers/` and print one `outcome path` line each; a file edited by hand is reported `edited` and left as it is. `--to` drafts a plan that writes them into a folder of the base, where they are scanned like any document; approve and apply it with `tct plan`. See [Repository](repository.md#derived-registers-tctnotesregisters) | 36 |
| `tct check [--limit 1..500] [--kb] [--json]` | health check (`kb.check`; `--limit` items per finding, default 10): prints each finding with its count or why it was not checked, the listed items, and the command that deals with it; changes nothing. See [Workflows](workflows.md#health-check-tct-check-prompt-check-phase-32-partial-phase-36-full) | 36 |
| `tct models list\|pull\|verify [KEY...]` | the tier-0 models (`telcontar.cli.commands.models`; no base, no daemon, like `tct profile`): `list` shows each model's tasks, licence, publisher, base model, size and whether it is installed (and the missing packages of the `local` extra); `pull` downloads the missing files, checks each against its pinned SHA-256, and prints licence, origin and download size per model plus a warning when RAM is under twice the largest model's `ram_mb`; `pull --dry-run` shows the plan and downloads nothing; `verify` re-hashes the installed files and exits 1 on a problem. All three take `--json`; an unknown key is `invalid_argument`. Details: [Local inference](local-inference.md#implementation-phase-33-ah4) | 33 |
| `tct setup [--answers FILE.toml] [--dry-run] [--command PROG] [--json]` | the setup wizard (`telcontar.cli.commands.setup`; no daemon call except for the base step): language, AI runtimes (`tct install`, deny rules printed, never written), model access (provider and key), optional tier-0 models, a first base with a discovery estimate, a final check. It lists every change first and, at a terminal, asks "Make these changes?" (default no; declining exits 3, `approval_required`, reason `declined`); with `--answers` the file is the agreement; without a terminal and without `--answers` it exits 2. `--dry-run` only lists. `--json` prints `{plan, done}` (the steps with their `changes` and `notes`; only `{plan}` with `--dry-run`). The answer file never holds a key (`key_env` names its variable). See [Integration & deployment](integration-deployment.md#setup-wizard-int-06-phase-37) | 37 (AL5a) |
| `tct app [--kb] [--browser] [--json]` | open the local web app (`telcontar.cli.commands.app`). It needs the daemon: with `--in-process` it fails with `not_supported`. It calls `app.link`; with a base (the current folder, or `--kb`) the URL gets `#/<kb_id>/dashboard`, and outside a base the app starts on its list of bases. It opens a pywebview window only on Windows where `webview` is importable and `--browser` is absent (any failure falls back to the browser), else the browser (skipped on Linux with no `DISPLAY` or `WAYLAND_DISPLAY`). The URL holds a boot code (it works once, for one minute), so it is printed on stderr only when stdin and stderr are terminals; `--json` prints `{"opened": bool, "how": "window"\|"browser"\|null}` and never the URL; when nothing could be opened and there is no terminal it exits 1 | 37 (AL1) |

`telcontar` stays installed as an alias of `tct` for one major version, printing a one-line notice on stderr (`telcontar.cli.main:legacy_main`; the alias goes away in 3.0).

## Acceptance criteria

1. Two CLI processes and one `tct mcp` on the same base at once: all succeed; writes are
   serialised; no lock error reaches the user.
2. Killing the client of a running scan does not stop the scan; `tct status` shows its progress.
3. Killing the daemon during a resumable scan job and restarting it resumes the job (checkpoint
   kept). In Phase 31 the resumable job is the scan; the same check on an `analyze` job is made
   again in Phase 33. The `analyze` job (AH5) is resumable at a document boundary: its checkpoint
   holds the selected document ids and the next position, and a kill gives the same job id.
4. Idle stop happens after the timeout with no client; never while a job runs.
5. Windows named pipe and Linux socket refuse a connection from another OS user (manual check on
   Windows at gate G2).

*Checked in Phase 31 (AF7)* by `tests/daemon/test_acceptance.py`, the POC-6 scenarios as contracts:
criterion 1 is S5 (two real `tct scan` processes and one MCP `kb_scan` on one base: no lock error;
`job_running` is the stable answer for the second scan); criterion 2 is S6 (a client killed in the
middle of a scan: the job continues); criterion 3 is S10 (the daemon `SIGKILL`ed mid-scan: the new
daemon resumes it, and the history holds one scan). The same file holds S2 (five clients that start
at once get one daemon) and S9 (the daemon outlives the process that started it; the Windows
kill-on-close Job Object variant is in `tests/daemon/test_windows.py`). Criterion 4 (S7, idle stop)
is in `test_lifecycle.py`. For criterion 5 (S8), the access checks are in `test_endpoint.py` and
`test_windows.py`; the other-user part stays a manual check at Gate G2. S1, S3 and S4 stay
measurements, not contracts.
