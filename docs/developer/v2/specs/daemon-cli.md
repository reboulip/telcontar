# Spec — Daemon, IPC and CLI

One local daemon per user owns the open bases. The `tct` command line, the MCP server and the app are
its clients. This page specifies the interface they share (`KbClient`), the core commands, the daemon,
its protocol, its web server, and the command line.

*References: ARCH-01, ARCH-05, Q-06, MEC-17 (file watching), DEP-02, ADR-06, ADR-27, and
[POC-6](../poc/daemon-ipc.md).*

## `KbClient` interface

Every facade calls the core through one interface, `telcontar.core.client.KbClient`, a
`typing.Protocol`. A facade never knows which implementation runs:

| Implementation | Used by |
|---|---|
| `DaemonClient` (`telcontar.daemon.client`) | the CLI by default, `tct mcp`, the app |
| `InProcessClient` | the tests, and `tct --in-process` |

`connect(*, user_home=None, in_process=False, client="cli")` gives a facade its client.

- By default it returns a `DaemonClient` for `TctHome.from_env()`. With `in_process`, it returns an
  `InProcessClient` with durable jobs (`RoutingJobStore`).
- `client` names the facade (`cli`, `mcp:<name>`, `app`) and becomes the actor in the history.
- `user_home` lets `kb.init` refuse to make a base of the user's home folder.
- The CLI calls it through `telcontar.cli.app.make_client()`, which tests replace. The hidden option
  `--in-process`, or `TCT_IN_PROCESS=1`, keeps the core in the CLI process.
- The module imports neither `Engine` nor the state layer at start, because `tct mcp` must start fast.

**Results are plain JSON.** `InProcessClient` passes parameters and results through JSON, so a value
that would not cross the socket fails in a test. A parameter that is not JSON raises
`invalid_argument`; a result that is not raises `internal`. Tuples come back as lists. A failure
raises a `TctError` (see [Error codes](mcp-surface.md#error-codes)). A write that the system refuses in
an open base (its rights, a read-only folder, Windows Controlled folder access) is `write_refused`,
from every command and job, with `data {path, can_allow}`.

| Member | Purpose |
|---|---|
| `call(method, params=None)` | Run one core command, named `<object>.<verb>`; return its result dict. |
| `open_kb(path)`, `close_kb(kb)` | Shorthands for `kb.open` and `kb.close`. |
| `job_status(job_id)`, `job_cancel(job_id)` | The job record; ask the job to stop at its next safe point. |
| `job_wait(job_id, timeout=None)` | Poll until the state is final (`succeeded`, `failed`, `cancelled` or `interrupted`). `TimeoutError` after `timeout` seconds. |
| `subscribe()` | Async iterator of change events: dicts with `type`, `kb` and `at`. The job runner emits `job.state` and `job.progress`, both with the job `kind`. |
| `aclose()` | Release the client. `InProcessClient` cancels running jobs, stops the workers and closes every open base (the engine's `aclose(interrupt=True)` interrupts them instead, so they resume; the daemon uses it). `DaemonClient` only disconnects. |
| `async with` | `__aenter__` returns the client; `__aexit__` calls `aclose()`. |

Every core command is in the table below. The daemon also answers
`rpc.hello`, `daemon.status`, `daemon.stop`, `view.link` and (Phase 37) `app.link` itself. The commands are modules of
`telcontar/core/commands/`: `kb.init`, `kb.open`, `kb.close`, `kb.list` and `kb.forget` are in `kb.py`, `plan.list` in `plan_list.py`, `settings.get` and `settings.save` in `settings.py`, `kb.log` in `history.py`, `kb.rebuild` in
`rebuild.py`, `kb.scan` in `scan.py`, `kb.analyze` and `worklist.next` in `analyze.py`, `kb.diff` in `diff.py`, `kb.search` in `search.py`, `kb.profile` in `profile.py`, `kb.stats` in `stats.py`, `kb.status` in
`status.py`, `kb.migrate` in `migrate.py`, `kb.duplicates` in `duplicates.py`, `kb.memory` and
`note.save` in `notes.py`, `doc.list` and `doc.get` in `doc.py`, `doc.text` in `doc_text.py`,
`doc.set_metadata` and `doc.set_state` in `doc_write.py`, `doc.by_hand` and `doc.open` in `by_hand.py`, `job.status` and `job.cancel` in `job.py`,
`plan.create`, `plan.add_ops` and `plan.preview` in `plan.py`, `plan.apply`, `plan.undo` and
`plan.approve` in `plan_apply.py`, `plan.amend` and `plan.reject` in `plan_amend.py`, `plan.migrate_quarantine` in `migrate_plan.py`, `taxonomy.save` and `kb.taxonomy` in `taxonomy.py`, `view.token`, `view.load` and `view.act` in `view.py`, `placement.suggest`, `placement.page`, `placement.plan`, `placement.calibrate` and `placement.set` in `placement.py`, `review.get` and `review.decide` in `review.py`, `policy.propose`, `policy.approve`, `policy.revoke` and `kb.policy` in `policy.py`, `bundle.candidates` and `bundle.page` in `bundle_candidates.py`, `kb.export` in `export.py`, the five `capitalise.*` commands in `capitalise.py`, `bundle.upsert`, `bundle.get`, `bundle.review` and `bundle.decide` in `bundles.py`, `kb.check` and `kb.check_new` in `check.py`, the `runtime.*` commands in `runtime.py`, `graph.subgraph` and `graph.names` in `subgraph.py`, and `trash.list`,
`sheet.review` and `sheet.decide` in `sheet.py`, `trash.restore`, `trash.purge`, `trash.old`, `trash.empty_old` and `trash.remind` in `trash.py`, `logs.report` in `logs.py`. `open_kb` and `close_kb` wrap `kb.open` and
`kb.close`:

"Write" means that the engine refuses the command on a base opened read-only (`kb_read_only`). "User
only" means that every `mcp:*` actor gets `approval_required`, as do the `daemon` and `system` actors.
A **job** command returns `{job_id}` at once; the results below are then those of the job.

### Bases and history

Modules: `kb.py`, `history.py`, `rebuild.py`, `scan.py`, `diff.py`, `stats.py`, `check.py`,
`duplicates.py`.

| Command | Params | Result |
|---|---|---|
| `kb.init` | `path`, `name` (default: the folder name), `profile` (default `generic`), `portable` | `kb_id`, `root`, `name`, `profile`, `schema_version`, `created` |
| `kb.open` | `path`: a folder inside a base, or a base id | the same, with `read_only`, `read_only_reason`, `lang`, `trash_days` |
| `kb.close` | none | `kb_id`, `closed` |
| `kb.set_lang` | `lang` (`en`, `fr`, `de`; `null` removes the pin) | `kb_id`, `lang` (write, user only) |
| `kb.log` | `since`, `until`, `kinds`, `limit` (1 to 500, default 50), `cursor`, `order` (`desc` default, or `asc`) | `events` (each `{v, id, at, by, actor, kind, data, summary}`), `next_cursor` |
| `kb.scan` | none | job; its result is the scan summary |
| `kb.rebuild` | `scope`: `index` (default), `graph` or `all` | `scope`, `shards_replayed`, `documents`, `contents`, `nodes`, `relations`, `skipped`; a field is null when its scope was not rebuilt (write) |
| `kb.diff` | `since`; `limit` (1 to 5,000, default 200) | `since` (a UTC instant), `new`, `modified`, `moved` (each `{from, to}`), `missing`, `truncated` |
| `kb.stats` | `depth` (1 to 8, default 1) | `documents`, `by_state`, `duplicates`, `contents`, `size_bytes`, `formats`, `folders`, `years`, `coverage` |
| `kb.check` | `limit` (1 to 500, default 50) | `v` (1), `last_scan`, `findings`. See [Workflows](workflows.md#health-check-tct-check-prompt-check) |
| `kb.check_new` | none | `new`: the count, by kind, of the findings the last call did not have; `{}` before a scan (user only). Writes `check.json` in the base's local state |
| `kb.duplicates` | none | `groups`, `files`, `extra`. See [MCP surface](mcp-surface.md#documents-and-duplicates) |
| `kb.pick_folder` | none (no base needed) | job `pick_folder`; its result is `{path}`, `null` when the user cancels. Opens the Windows folder dialog; `not_supported` off Windows or when it cannot show (user only) |

- **`kb.init`** refuses a profile that is not built in (`invalid_argument`). A local profile is chosen
  later, in `.tct/kb.toml`.
- **`kb.init` and `kb.open`** raise `migration_required` (`data.path`) for a folder that holds
  `.organizer/` and no `.tct/`.
- **`kb.close` and `kb.rebuild`** refuse with `job_running` while a job of the base is not final.
  `kb.rebuild` is synchronous, not a job.
- **`kb.scan`** raises `job_running` (`data.job_id`) when a scan runs. It resumes an `interrupted` scan
  under the same id.
- **`kb.diff`** takes a date, a date-time with a time zone, a history event id or a scan id. It reads
  the index only, so a document changed twice shows its last change. A date includes the instant; an id
  excludes it. A rename counts as moved. The lists are sorted by path and cut to `limit`.
- **`kb.stats`** is deterministic. It counts live documents only, except `by_state`. `folders` groups by
  the first `depth` path segments (`.` for the root). `years` comes from the `date` field.

What these commands do on disk is in [Repository](repository.md#creating-and-opening-a-base).

### Documents, profile and notes

Modules: `doc.py`, `doc_text.py`, `doc_write.py`, `notes.py`, `profile.py`.

| Command | Params | Result |
|---|---|---|
| `doc.list` | `state` (a list), `level` (`L0` to `L4`), `path_prefix`, `cursor`, `limit` (1 to 500, default 50) | `items` (each `{doc_id, path, state, duplicate, content_id, from, level}`), `next_cursor` |
| `doc.get` | `doc`: an id or a base-relative path | the record: `doc_id`, `path`, `state`, `duplicate`, `content_id`, `from`, `level`, `size`, `first_seen`, `last_change`, `missing`, `versions`, `locations`, `fields`, `proposals`, `markers`, `embedded`, `same_content` |
| `doc.text` | `doc`, `fragments`, `cursor`, `max_chars` | see [MCP surface](mcp-surface.md#documents-and-duplicates) |
| `doc.set_metadata` | `doc`; `fields`: name to `{value, source, confidence?, evidence, producer?}`; `reason`; `via` | `doc_id`, `fields` (each `{field, changed}`) (write). See [Document state](document-state.md#provenance-per-field-mec-04) |
| `doc.set_state` | `doc`; `state` (`exclude`, `quarantine`, `include`, `release`, `validate`); `reason`; `via` | `doc_id`, `state`, `changed` (write). See [trust rule](safety-policy.md#trust-rule) |
| `doc.by_hand` | `lang` (`en`, `fr`, `de`) | `total`, `unread`, `items` (at most 500, each `{doc_id, path, level, reason}`), `fields` (each `{id, label, required}`), `types` (each `{id, label}`) (user only). See [Reviews](app-runtime.md#the-app-shell) |
| `doc.open` | `doc`: an id or a base-relative path | `path`. Opens the file with the system's application; a program or a script is refused (user only) |
| `note.save` | `kind` (`note` or `memory`), `text`, `name` (a note only) | `kind`, `path`, `chars` (write). See [Repository](repository.md#notes-and-memory-tctnotes-tctmemorymd) |
| `kb.memory` | none | `text`, `chars` of `.tct/memory.md` |
| `kb.profile` | none | the merged profile: see [Resources](mcp-surface.md#resources-tct) |
| `profile.get` | none | `profile` (the `kb.toml` value), `header` and `body` (of `.tct/profile.md` as written, or a new child of the built-in profile), `digest`, `builtins`, `json_schema` |
| `profile.save` | `header`, `body` (at most 500,000 characters), `digest` (from `profile.get`) | the `profile.get` result (write, user only) |
| `profile.check` | `header`, `body` (at most 500,000 characters) | `valid`, `errors` (each `{pointer, message}`, and `line`, `column` when known), `document_types`. Writes nothing: see [Profiles](profiles.md#checking-a-draft) |

- **`doc.get`** finds a document by id, else by path; a path that several documents had goes to the one
  that is not missing. `fields` gives the value a reader sees, with its provenance, its `owner` (`doc` or
  `content`), its `stale` reasons and its `reliability` (source weight × confidence). `markers` is
  `{excluded, quarantined, failed}`. `same_content` lists the other live paths with the same bytes.
- **`doc.set_metadata`** refuses the whole call when a field is outside the profile, or a `type` is not a
  document type of the profile, from any source (`data.errors`).
- **`profile.save`** checks as loading does. A refusal (`profile_validation`, or `invalid_argument` with
  `stale_digest` when the file changed) writes nothing. It sets `profile = "local"` in `kb.toml` and
  records `profile.saved`. See [Profiles](profiles.md#rules).

### Analysis, search and knowledge

Modules: `analyze.py`, `search.py`, `discovery.py`, `concepts.py`, `ku.py`, `graph.py`, `subgraph.py`.
The rules of each command are in [MCP surface](mcp-surface.md).

| Command | Params | Result |
|---|---|---|
| `kb.analyze` | `depth`, `selection`, `batch_tokens`, `model`, `embedded` (the embedded runtime will serve it: the egress policy decides for that runtime, so what it may not read counts as `blocked`, and the result's `estimate` adds `runtime_tokens` and `runtime_price_usd`, `null` without a price) | job (write). See [Analysis contract](mcp-surface.md#analysis-contract) |
| `worklist.next` | `worklist_id` | the next batch (it marks the items, so it writes) |
| `kb.search` | `query`, `mode`, `limit` | `query`, `hits`. See [Dialogue tools](mcp-surface.md#dialogue-tools) |
| `discovery.sample` | `session_id` | the next round (write). See [Discovery tools](mcp-surface.md#discovery-tools) |
| `discovery.save` | `session_id`, `read`, `skipped`, `hypotheses`, `sections`, `close`, `reason` | the outcome (write) |
| `kb.readme` | none | the identity sheet, with the user's pending edits; each section can carry the user's `comment` |
| `sheet.review` | none | `kind` `sheet`, `rows` (the sections with text: `name`, `text`, `decided` `confirmed`, `commented` or null, `comment`) (read-only) |
| `sheet.decide` | `decisions` (1 to 12 of `{name, text, comment}`), `via` | `saved`, `dropped` (names whose words changed since), `readme` (write; a person or a view). No comment: the section is confirmed as written. A comment (at most 2,000 characters) is kept and makes it a hypothesis again ([ADR-48](../decisions.md#adr-48-the-identity-sheet-is-for-its-readers)) |
| `kb.glossary` | none | `concepts` (each `{id, pref_label, alt_labels, definition, concept_type}`, at most 500), `count`, `truncated` |
| `concept.get` | `concept` | `id` (the root), `requested`, `pref_label`, `alt_labels`, `definition`, `concept_type`, `status`, `merged`, `source`, `confidence` |
| `ku.upsert` | `units` (at most 50), `contradictions` (at most 20), `reason` | see [Graph tools](mcp-surface.md#ku_upsert) (write) |
| `contradiction.list` | `status` (`open` default, `resolved`, `all`), `limit` (1 to 200, default 50), `id` | `items` (each `{id, status, why, kus, proposed, resolution, matters}`), `count`, `truncated` |
| `contradiction.resolve` | `id`, `outcome` (`winner` or `both_valid`), `winner`, `justification` (1 to 2,000 characters), `bundle_id`, `via` | `id`, `outcome`, `winner`, `changed` (write, a person or a form) |
| `graph.query` | `cypher`, `params`, `limit`, `view` | see [Graph tools](mcp-surface.md#graph_query) |
| `graph.upsert` | `nodes`, `relations`, `reason`, `via` | see [Graph tools](mcp-surface.md#graph_upsert) (write) |
| `graph.subgraph` | `seed` | `seed`, `engine`, `seeds`, `nodes`, `relations`, `truncated` |
| `graph.names` | none | `names` (each `{seed, label, name, aliases}`: the concepts, people and organisations, proposed ones too, not merged or rejected ones, in the order of names, at most 5,000), `truncated`. For the app's [explore screen](app-runtime.md#browsing-the-graph-bl56-a-trial); not an MCP tool |

- **`kb.search`** ranks by BM25 (a lower `score` is better) over live documents and notes. A `content` or
  `note` hit has a snippet of at most 200 characters, a `fragment` hit a passage of at most 400. A query with no word character is
  `invalid_argument`.
- **`contradiction.list`**: `matters` is true when the contradiction changes which document to read.
  With `bundle_id`, `contradiction.resolve` takes only a contradiction of that bundle. The losing unit
  becomes `replaced`. See [Knowledge model](knowledge-model.md#contradictions-q-29).

### Jobs, plans and trash

Modules: `job.py`, `plan.py`, `plan_apply.py`, `plan_amend.py`, `plan_list.py`, `migrate_plan.py`,
`trash.py`. The rules are in [Safety and policy](safety-policy.md#plan-lifecycle).

| Command | Params | Result |
|---|---|---|
| `job.status`, `job.cancel` | `job_id` (no base needed) | the job record: state, progress, `waiting` (seconds the work waits for a provider that limits its rate, 0 when it goes on), result, error |
| `plan.create` | `title` (1 to 200 characters), `rationale` (at most 500), `taxonomy_version` | `plan_id`, `title`, `state`, `revision`, `op_count` (write) |
| `plan.add_ops` | `plan_id`, `ops` (1 to 1,000) | the same (write; one bad op rejects the whole call) |
| `plan.preview` | `plan_id`, `limit` (1 to 5,000, default 200) | below (write: it stores the state and the token) |
| `plan.state` | `plan_id` | `plan_id`, `revision`, `state`, `rejection`, `approved_via`, `job_id` |
| `plan.approve` | `plan_id`, `confirm_token`, `via` | `plan_id`, `state`, `approved_by`, `via` (write; a person, a form or a view) |
| `plan.amend` | `plan_id`, `revision`, `remove` (operation numbers), `retarget` (`{seq, dest_dir}`, moves only), `via` | `plan_id`, `revision`, `state` (write; a person or a view). In a placement plan, removing a document's move also drops its rename |
| `plan.reject` | `plan_id`, `revision`, `note` (at most 500 characters), `via` | the same (write; a person or a view) |
| `plan.apply` | `plan_id`, `confirm_token` | job `plan_apply`: `plan_id`, `job_id`, `state` (write) |
| `plan.undo` | `plan_id` (default: the last applied plan) | `plan_id`, `state`, `counts` (`reverted`, `kept`) (write, user only) |
| `plan.migrate_quarantine` | none | the same as `plan.create` (write, user only) |
| `trash.list` | `older_than_days` | `batches` (each `{batch, at, reason, plan_id, entries}`) |
| `trash.restore` | `batch`, `path` | `batch`, `restored` (each `{original, to}`), `skipped` (write, user only) |
| `trash.purge` | `batches` (1 to 1,000 names) | `purged`, `files` (write, user only) |
| `trash.old` | none | `days` (the base's `[trash] remind_days`; 0: off), `batches` (those older), `files` (read-only) |
| `trash.empty_old` | `batches` (1 to 10,000 names, from `trash.old`) | `purged`, `files`; only the named batches that are still older are deleted (write, user only, [ADR-47](../decisions.md#adr-47-the-app-may-empty-old-trash)) |
| `trash.remind` | `days` (0 to 36,500; 0: never) | `days`; writes `[trash] remind_days` in `kb.toml` (write, user only). From 1 to 29 counts as 30, in the answer too |

**`plan.preview`** returns `plan_id`, `revision`, `state`, `confirm_token`, `ok`, `counts` (with
`by_code`, the number of checks per code), `changes`, `checks`, `truncated`, `title`, `rationale`,
`rejected`, `folders`, `approval` and `intents`.

- `approval` is `{mode, required, decided}`. `decided` is true when every operation carries out a
  decision the user took (see [Decided plans](safety-policy.md#decided-plans)).
- `intents` describes a plan under a taxonomy: per category `{category, name, folder, definition, why,
  unless, documents}`, the largest first.

### Taxonomy and policy

Modules: `taxonomy.py`, `policy.py`.

| Command | Params | Result |
|---|---|---|
| `taxonomy.save` | `version`, `updated_at`, `taxonomy`, `template`, `status`, `reason`, `via` | see [Taxonomy tools](mcp-surface.md#taxonomy_save) (write; validating needs a person or a form) |
| `kb.taxonomy` | `version` (default: the latest), `limit` (1 to 5,000, default 200) | see [Taxonomy tools](mcp-surface.md#kbtaxonomy) |
| `policy.propose` | `policy`, `rationale` (1 to 500 characters) | `version`, `digest`, `status`, `created` (write, any caller). `policy.structure` is optional; the server sets `policy.naming.lang`. With a naming, also `examples` (at most 3 `{path, name, confidence}`; `name` empty when the text is withheld from the caller), `to_rename` and `left_aside` (counts of `missing_field`, `not_sure`, `invalid_name`) |
| `policy.approve` | `version` (default: the newest proposal), `digest`, `via` | `version`, `digest`, `status` (write, a person or a form) |
| `policy.revoke` | none | `revoked`, the version numbers (write, any caller) |
| `naming.apply` | `limit` (0 to 50, default 10: the least sure names listed) | `pattern`, `version`, `renames`, `left_aside`, `remaining`, `least_sure`, `plan_id`, `approval_required`, `state`, `job_id` (write, any caller). Makes a plan of renames for the documents whose name does not follow the convention in force and whose fields are sure enough, archive folders left out; it applies the plan when the approval mode allows, else the plan waits. `invalid_argument` (`no_naming_convention`) with none in force |
| `kb.policy` | `version` (default: in force, else newest), `effect` (default false) | `version` (0: none), `mode`, `approved` (the version in force here, or null), `digest`, `policy`, `versions`, `problems`, `note`. With `effect`, for a proposed policy with a naming, also `examples`, `to_rename` and `left_aside`, as in `policy.propose` |

See [Safety and policy](safety-policy.md#policy-mec-21).

### Placement and review

Modules: `placement.py`, `review.py`.

| Command | Params | Result |
|---|---|---|
| `placement.suggest` | `selection` (`docs`, `path_prefix`), `taxonomy_version`, `calibrate` (all optional) | `job_id` (write, task-capable: a job of kind `placement`, resumable by running again). See [MCP surface](mcp-surface.md#placement-tools) |
| `placement.calibrate` | the same as `placement.suggest` | `job_id` (the same job with `calibrate` true; its result is `{taxonomy_version, calibration {thresholds, decisions, validated}}`). See [Safety and policy](safety-policy.md#policy-mec-21) |
| `placement.set` | `placements` (1 to 200), `source` (`model` default, or `human`), `run_id`, `model`, `via` | `written`, `unchanged`, `dropped` (write; `human` needs a person, a form or a view, or the user's word relayed in the chat by an `mcp:*` actor (producer `chat`, gate G4); `via` `elicitation` takes at most 20). See [MCP surface](mcp-surface.md#placement-tools) |
| `review.get` | `batch_id` (a run id), `offset`, `limit` (1 to 2,000, default 200) | `batch_id`, `kind` (`ventilation`), `total`, `rows` (each `{doc_id, path, title, proposal, alternatives, decided, sure, note}`, `sure` by the same rule as `placement.plan` (under the filing rules in force, a filing that does not conform is not sure; without them, the stage of the run decides), the rows that are not sure and the least sure first, what the user already chose last), `options`. Read-only; the review view calls it |
| `review.decide` | `batch_id`, `decisions` (1 to 2,000 of `{doc_id, action, value}`; `action` `accept`, `change` or `skip`), `via` | the same as `placement.set` (write, a person or a form; records `validated` placements) |
| `placement.page` | `run_id` (default: the newest), `undecided_only`, `offset`, `limit` (1 to 5,000, default 100) | `run_id`, `taxonomy_version`, `counts`, `total`, `rows` (read-only) |
| `placement.plan` | `run_id` (default: the newest), `rationale` (1 to 500 characters) | the same as `plan.create`, `remaining` and `unsure` (write; a plan of the decided documents, at most 10,000 operations, with a `rename` for each filed document when the approved policy has a naming and its fields are sure enough; `remaining` counts the documents left for the next plan, made after this one is applied; `unsure` counts the decided documents left out because they are below the policy threshold, in `policy` mode with a policy in force for the run's taxonomy version, Phase 37; with nothing sure, `invalid_argument` with `data.reason` `nothing_to_do` and `data.unsure`) |

### Bundles, capitalisation and registers

Modules: `bundle_candidates.py`, `bundles.py`, `capitalise.py`, `export.py`. The rules are in
[Bundle tools](mcp-surface.md#bundle-tools) and [Capitalisation tools](mcp-surface.md#capitalisation-tools).

| Command | Params | Result |
|---|---|---|
| `bundle.candidates` | `selection` | job, not resumable (write) |
| `bundle.page` | `run_id` (default: the newest), `offset`, `limit` (1 to 500, default 50) | `run_id`, `counts`, `warnings`, `total`, `groups` |
| `bundle.upsert` | `bundle_id`, `subject`, `synthesis`, `members`, `relations`, `status`, `source`, `producer`, `confidence`, `reason`, `via` | `bundle_id`, `created`, `changed`, `status`, `relations` (write) |
| `bundle.get` | `bundle_id` | the bundle, with the `action` of each member (`gone`: the file left its place) |
| `bundle.review` | `offset`, `limit` (1 to 2,000, default 200) | the shape of `review.get`, `kind` `bundles` |
| `bundle.decide` | `decisions` (each `{doc_id: a bundle id, action, value}`), `via` | `written`, `unchanged`, `dropped` (write; a person, a form or a view) |
| `bundle.apply` | `bundle_id` or `decisions` (what `bundle.upsert` or `bundle.decide` got), `via` | `trashed`, `archived`, `kept_elsewhere` (another bundle keeps the file), `lead_gone` (the document to read is not on the disk, so its copies stay), `plan_id` (null: nothing to move), `approval_required`, `state`, `job_id` (write; a person, a form or a view). It moves the files of the named bundles that a person validated, by a plan of at most 10,000 operations that runs when the approval mode allows it ([ADR-46](../decisions.md#adr-46-a-reviewed-bundle-acts-at-once)). The bundle views call it; it has no MCP tool |
| `capitalise.page` | `selection`, `pending_only`, `offset`, `limit` (1 to 500, default 100) | `total`, `rows` |
| `capitalise.set` | `items` (1 to 200 of `{doc, value, justification}`), `model` | `written`, `unchanged`, `guarded`, `dropped` (write) |
| `capitalise.review` | `offset`, `limit` (1 to 2,000, default 200) | the shape of `review.get`, `kind` `capitalisation` |
| `capitalise.decide` | `decisions` (1 to 2,000 of `{doc_id, action, value}`), `via` | the same as `capitalise.set` (write; a person, a form or a view; a form takes at most 20) |
| `capitalise.plan` | `rationale` (1 to 500 characters) | the same as `plan.create`, with `remaining` and `guarded` (write) |
| `kb.export` | `registers`, `folder`, `refresh`, `rationale` (at most 500 characters) | `files` (each `{name, path, outcome, added}`), `plan_id` (write) |

### Views

Module: `view.py`. No tool exposes `view.token`. See [MCP Apps](mcp-surface.md#mcp-apps).

| Command | Params | Result |
|---|---|---|
| `view.token` | `view`, `id`, `scope` (`link` or `bridge`) | `token`, `kb`, `lang` |
| `view.load` | `view`, `id` | `view`, `id`, `kb`, `lang`, `data` (not read-only: a preview stores the `confirm_token`) |
| `view.act` | `view`, `id`, `action`, `args`, `token` | the same, after the act (write), plus `then`: what the second command of an action answered (the policy view's `rename`; `bundle.apply` in the bundle views), else null. An `mcp:*` actor needs the bridge token to act |

### Status, app, settings and providers

Modules: `status.py`, `migrate.py`, `kb.py`, `plan_list.py`, `settings.py`, `runtime.py`, `logs.py`.

| Command | Params | Result |
|---|---|---|
| `kb.status` | `path` (a base-relative folder), `state` (a list), `type`; all optional | `v` (1), `kb`, `filters`, `last_scan`, `jobs`, `documents`, `files`, `knowledge`, `reliability`, `suggestions`, `readme` (the state of the root README: `none`, `current`, `edited`, `no_markers`, `damaged`, `missing` or `unreadable`; Phase 34) (see [Document state](document-state.md#tct-status)) |
| `kb.migrate` | `path`; `dry_run` (default `false`); `profile` (a built-in id, default: the best fit) | `status` (`preview`, `migrated`, `resumed` or `nothing_to_do`), `kb_id`, `root`, `profile`, `counts` (`documents`, `quarantined`, `archived`, `entities`, `relations`, `events`, `archive_entries`, `skipped`), `problems`, `quarantine_plan` (`pending` or `none`), `quarantine_moves` (each `{source, to}`), `renamed_to` |
| `kb.list` | none | `bases`: the bases this machine has opened, newest first, each `{kb_id, root, name, last_open, exists, open}` (read-only, no base needed). It reads `kbs/<kb_id>/kb.json` of the local state (`roots[0]`, `last_open`) and the `name` of the base's `kb.toml`; `exists` is false when the folder no longer holds `.tct/kb.toml`; `open` is true when the engine has it open. A broken `kb.json` is still listed, with no name |
| `kb.forget` | `kb_id` | `kb_id`, `forgotten` (true). Takes a base off the list `kb.list` gives: it sets `forgotten` in `kbs/<kb_id>/kb.json` of the local state. Nothing is deleted (the folder, its `.tct` and the local state stay); opening the base again lists it again. Refused (`invalid_argument`) while the base is open; `kb_not_found` for an id the list does not hold (the app's "Remove from the list" button, for the bases whose folder is gone) |
| `plan.list` | `states` (a list of plan states, default all); `limit` (1 to 200, default 50) | `plans` (newest first, each `{plan_id, title, state, created_at, updated_at, ops, rejected}`), `skipped` (plan files that could not be read: damaged, or from a newer telcontar) (read-only) |
| `settings.get` | none | `language` (`null`: never chosen), `routing`, `egress`, `approval_mode` (read-only, no base needed) |
| `settings.save` | `language` (`en`, `fr`, `de`; `null` clears it); `routing` (task name to `local` or `runtime`; an unknown task is `invalid_argument`); `egress` (`mode`, `local_runtimes`); `approval_mode` | the `settings.get` result after the change (write, user only, no base needed). It writes `config.toml` with `update_user_config` and reloads the engine's config. A mode below the floor of the machine policy is `policy_locked`. It never changes the model providers (those are `runtime.*`) |
| `runtime.providers` | none | `providers` (each `{id, base_url, model, api, api_version, price_input_per_m, price_output_per_m, has_key, active}`; `has_key` is `null` when the OS keyring cannot tell), `active` (the `[runtime]` provider); never a key (read-only, user only, no base needed). See [App & runtime](app-runtime.md#embedded-runtime-adr-05-adr-15) |
| `runtime.provider_set` | `id` (lower-case letters, digits, `-`, `_`), `base_url`, `model`, `api` (`chat_completions` default, or `responses`), `api_version` (Azure OpenAI only), `price_input_per_m`, `price_output_per_m`, `use` (also make it the active one) | the `runtime.providers` result (write, user only) |
| `runtime.provider_remove` | `id` | the `runtime.providers` result (write, user only, no base needed). Removes the key, then the `[providers.<id>]` entry |
| `runtime.key_set` | `provider`, `key` | `provider`, `stored` (write, user only). The key goes to the OS keyring and never comes back |
| `runtime.check` | `provider` (default: the active one) | `provider`, `model`, `reasoning_effort` (the effort the endpoint accepted) (user only) |
| `logs.report` | none | `text`, `problems` (different errors in `text`), `log_file`, `url` (the public report form; the text is never in it) (read-only, user only, no base needed). See [the log](#daemon-lifecycle) |

- **`kb.status`** is the one schema of `tct status --json` and of the MCP tool `kb_status`. It holds no
  absolute path.
- **`runtime.provider_set`** replaces the whole entry: a field left unset leaves `config.toml`.
  `base_url` must be https, or http to `localhost`, `127.0.0.1` or `::1`.
- **`runtime.provider_remove`** removes the key from the keyring first. With no reachable keyring it fails
  with `keyring_unavailable` and removes nothing, so no key stays behind unseen. When the provider was in
  use, none is afterwards: another one would send the documents to an endpoint the user did not choose.
- **`runtime.check`** sends one short request (16 tokens, 30 s). `model_unavailable` gives a
  `data.reason`: `no_provider`, `unknown_provider`, `bad_base_url`, `bad_config`, `no_model`, `no_key`,
  `bad_key`, `unknown_model`, `unreachable`, `rate_limited` (it does not wait) or `refused`.

### The embedded runtime

Modules: `runtime.py`, `chat.py`. All these commands are user only, and no MCP tool exposes them: a
model never chooses where its own calls go or with which key, and never starts a paid run. They import
`telcontar.agent` inside each command, because the runtime packages are heavy. See
[App & embedded runtime](app-runtime.md#embedded-runtime-adr-05-adr-15).

| Command | Params | Result |
|---|---|---|
| `runtime.serve` | `worklist_id`, `budget_tokens` (the estimate the user agreed to), `run_id` (the placement run that a placement worklist fills) | job `runtime_serve`; its result is the `ServeReport` (write) |
| `runtime.chat` | `text` (at most 20,000 characters; may be empty with a `prompt` other than `ask`, else `invalid_argument`), `chat_id` (go on with this chat), `prompt` (start from a journey) | `job_id`, `chat_id`, `said` (what the conversation shows as the user's words: the text, or the title of the journey in the base's language; a chat started with no text is named after it); job `runtime_chat`, one turn at a time per base; its result is the `ChatReport` (write) |
| `runtime.answer` | `request_id`, `action` (`accept`, `decline`, `cancel`), `content` | `request_id`, `action` (write). An unknown or answered request is `invalid_argument` |
| `runtime.chat_events` | `chat_id`, `since` (the `next` of the last answer, default 0) | `events` (each `{type, seq, job_id, …}`), `next`. A question already answered is left out |
| `runtime.chats` | — | `chats`: `chat_id`, `title` (the user's first line), `updated_at`, `running`; the last 30, newest first, preceded by the conversations with a turn running (`running` true), a new one whose first turn still runs included |
| `runtime.chat_get` | `chat_id` | `turns` (`user`, `text`, `tools`, `views`, `stopped`, `total_tokens`), `running` (`job_id`, `text`) or null |

**Refusals before a start.** `egress_blocked` (`data.reason` `local_only`) when the base or the user is
local-only and the embedded client is not declared local. `model_unavailable` with no provider or key.
For `runtime.serve` also `kb_read_only`, and `job_running` while an `analyze`, `scan`, `plan_apply` or
`runtime_serve` job runs; `kb.analyze` and `plan.apply` also wait for a `runtime_serve` job.

**`runtime.serve`** stops at `min(2 × budget_tokens, cap_tokens)`; a `cap_tokens` of 0 is no cap. The
`ServeReport` is `worklist_id`, `batches`, `items` (documents the model is done with, the failed ones
included; one that a stop cut is not), `remaining`, `failed` (distinct documents the model could not
finish), `requests`, `input_tokens`, `output_tokens`, `total_tokens`,
`limit_tokens`, `stopped` (`done`, `limit`, `error` when the provider keeps refusing, `rate_limit` when
its rate limit outlasts the [waits](app-runtime.md#embedded-runtime-adr-05-adr-15), or `cancelled`)
and `price_usd` (at the user's price, else null). The language of a run is the base's pin, else the
user's, else `en`. The job reports its progress (`done`, `total`: documents, each counted once). After
`job.cancel` the run stops, the documents in flight included, and the job ends `succeeded` with the
report, so the tokens spent are known. When a run stops early, `remaining` counts the documents not done.
`tct analyze --run` prints a line for a cancelled run.

**`runtime.chat`** runs as `mcp:tct-embedded-chat` and stops at 30 model requests, or at `cap_tokens`.
The `ChatReport` is `chat_id`, `text`, `tools`, `requests`, `input_tokens`, `output_tokens`,
`total_tokens`, `stopped` (`done` or `limit`) and `price_usd`. When a rate limit outlasts the waits, the
job fails with `model_unavailable` (`data.reason` `rate_limited`) and the kept turn has `stopped`
`failed`.

**Chat events** go to the subscribers of `events.subscribe`, and to a buffer that `runtime.chat_events`
reads, because the app polls:

| Event | Holds |
|---|---|
| `runtime.chat.text` | `delta` |
| `runtime.chat.tool` | `tool` |
| `runtime.chat.view` | `view`, `id` |
| `runtime.chat.ask` | `request_id`, `message`, `schema`: a form of the server, for the user |

The end of a turn is the job's own state event.

### Setup

Module: `setup.py`. No base is needed. See
[Integration & deployment](integration-deployment.md#setup-wizard-int-06).

| Command | Params | Result |
|---|---|---|
| `setup.facts` | none | `language`, `runtimes` (each `{id, label, detected, connected}`), `explorer` (is the right-click menu installed; `null` off Windows), `provider`, `model_lines`, `fits`, `profiles`, `default_profile` |
| `setup.plan` | `answers` (the model of the `tct setup --answers` file), `key` (never in `answers`) | `steps` (each `{name, changes, notes}`), `digest`. Nothing changes. The digest covers the changes, not the notes |
| `setup.apply` | `answers`, `key`, `digest` | exclusive job `setup`; its result is `{steps, kb_id}`, `kb_id` being the base of the answers that the job opened, else null (write, user only) |

`setup.apply` computes the plan again: a different digest is `invalid_argument` with `stale_digest`. The
key reaches the job through the daemon's memory only.

## Daemon lifecycle

1. **Endpoint.** Each `TctHome` has its own daemon (`telcontar.daemon.endpoint.resolve`).

    | OS | Endpoint |
    |---|---|
    | Windows | the pipe `\\.\pipe\telcontar-<sha(SID)[:16]>-<sha(home.lower())[:8]>` |
    | others | the socket `<home>/daemon/daemon.sock`; when that path is over 100 bytes, `/tmp/telcontar-<uid>/<sha256(home)[:16]>.sock` |

    It is never `$XDG_RUNTIME_DIR`, which not every session sets.

2. **Start.** If nothing answers, the client takes `start.lock`, so that two clients never start two
   daemons, and runs `telcontar daemon --home <root> --user-home <path>`. The folders are arguments
   because a WMI launch inherits no environment. The client waits up to 20 s
   (`TCT_DAEMON_START_TIMEOUT`): on a managed Windows PC, Python alone needs 5 to 6 s.
3. **Leaving the parent (Windows).** An AI runtime can start its children in a Job Object that kills
   them when it closes. So the launch tries, in order: a detached process when there is no job; a break
   away from the job; WMI; a start inside the job (D-08). In the last case, the interrupted jobs resume at the next start.
   `daemon.status` reports `in_job_object`.
4. **Handshake.** The client sends `rpc.hello {protocol, version, client}`; `PROTOCOL` is 1.
    - An older client is refused with `not_supported` (`daemon_protocol`, `client_protocol`).
    - A newer client makes the daemon drain: it refuses new jobs, then stops once none runs, so that the
      client can start the matching version.
    - Another package version with the same protocol is only logged.
    - The reply lists `read_only_methods`, so that a client never imports the command registry.
5. **Bases.** The daemon opens bases on demand and holds one **writer lock per base**. The lock is in
   the user's local state, so a base shared by several users is outside the model (ADR-19).
6. **Idle stop.** With no client and no running job for `[daemon] idle_timeout` seconds (default 900;
   `--idle-timeout` overrides it), the daemon saves its jobs, closes the bases and stops. An open app
   renews its session every minute, which keeps the daemon running. A gap of more than 10 s between two
   idle checks means that the computer slept: it is not idle time (BL57).
7. **Interrupted jobs.** `SIGTERM` and `daemon.stop` record each running job as `interrupted` with its
   checkpoint. When its base opens next, a job of a resumable kind restarts from there; a `placement`
   job runs again from the start. The others are marked `failed` ("cannot resume").

**Files in `<home>/daemon/`:** `daemon.lock` (one daemon per home: a second one waits up to 15 s for it, for
the one before may still be stopping, then exits 0),
`start.lock`, `daemon.pid`, `daemon.log` (1 MB, with 3 older parts) and `daemon.err`. telcontar deletes
none of them (MEC-18): the pid file is emptied, and a stale socket is replaced by a rename.

**The log** (BL50, `core/logs.py`; UTF-8). Each record carries the version (`v2.4.0`). A request gives its
method, duration and error code, never params or results. Every `internal` error of a command or a job
leaves its traceback, also one raised on purpose (an index failure). The user can pass the log on, so
telcontar's records hold no document name, folder or content:

- a traceback keeps the lines of code and the type of each exception. Its words stay only when they cannot
  come from a document: for `OSError`, `strerror`, `errno` and `winerror`, not the path; for SQLite and
  `internal` errors, the message with its quoted parts as `'...'`; for another `TctError`, its code; for
  import, attribute, type and name errors, the message; for the others, nothing;
- a warning names a base by its id, never its folder.

`logs.report` gives the user what to read and copy: the warnings and errors of the `telcontar` loggers, from
`daemon.log.3` to `daemon.log`, each different one once at its last time, the newest 50,000 characters, the
home folder as `~`, under one header line (version, kind of install, system, Python). Records without a
version (2.3.1 and older) are never given. It sends nothing.

## IPC protocol

- **Format:** JSON-RPC 2.0, one message per line, at most 16 MiB (`telcontar.daemon.protocol`). Methods
  have the names of the core commands. The daemon answers six itself: `rpc.hello`, `daemon.status`,
  `daemon.stop`, `events.subscribe`, `view.link` and `app.link`.
- **Errors:** `{"code": -32000, "message", "data": TctError.to_dict()}`. Events are notifications with
  `method: "event"`.
- **Paths** must be absolute, because the daemon does not share the client's folder: the `path` of
  `kb.init`, `kb.open` and `kb.migrate`, and any `kb` that is not a base id. Otherwise
  `invalid_argument`.
- **Lost connection.** `DaemonClient` sends a read again once. A write raises `daemon_unavailable`: it
  may or may not have run. After a restart, `subscribe()` first yields `daemon.reconnected`.
- **Facades never call `kb.close`:** it would close the base for every client.

**Access control** is the operating system's; there is no network port.

- Linux: the socket has the mode `0600` in a `0700` folder, and both ends check `SO_PEERCRED`.
- Windows: the pipe has an owner-only DACL, `PIPE_REJECT_REMOTE_CLIENTS` and the first-instance flag.
  The client checks that the server process runs as the same user. It reads the process token, not the
  pipe owner, because an elevated daemon owns its pipe as Administrators. The check fails closed.

## Local view server

*Code: `telcontar/web/server.py`, `telcontar/web/pages.py`. Reference: DEP-02.*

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
- **Token.** It lives 12 hours, can be used again, and needs no cookie. The
  page removes it from the address bar, so a reload needs the link again.
- **Links across restarts.** The daemon keeps the port of the server and the key of the `link` tokens in
  `daemon/links.json` (readable by the user only). At its next start it takes both back and starts the server
  at once, so a link in a conversation opens again, within its 12 hours and while a daemon runs. If the port is
  taken, both change and the older links are void. `boot`, `app` and `bridge` tokens stay bound to one process.
- **Actor.** The calls run as `app`, a person: an approval from a page needs nothing else.
- **Headers.** A CSP that runs only the page's own inline scripts (by SHA-256 hash, no `eval`) and
  connects only to itself; `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  `Cache-Control: no-store`. Requests are not logged, because the URL holds the token.
- **Errors** are `TctError` JSON: 400 `invalid_argument`, 404 `*_not_found`, 409 others, 500
  `internal`. Refusals of the server itself are `{code, message}` (403, 404, 413, 415).
- An open page reads its data again every 30 s, which keeps the daemon running.

### The app (Phase 37, AL1)

The same server serves the app of `tct app`. Its design is in
[App & embedded runtime](app-runtime.md#the-app-shell).

`app.link {}` (a daemon method) starts the server if needed and returns `{url}`,
`http://127.0.0.1:<port>/app?t=<boot code>`. Any `mcp:*` client gets `approval_required`: the app is for
the user's own programs, never an AI client.

| Route | Purpose |
|---|---|
| `GET /app` | the app page, with the same CSP as the views; it holds no secret |
| `POST /api/session` | body `{"code": <boot code>}`, or `{}` with the window token in `X-Tct-Token` to renew; answers `{"token": <app token>, "window": <window token>}`; a used, expired or invalid code or window token is `403 bad_token` |
| `POST /api/prove` | body `{"payload": <first part of the window token>, "nonce"}`, no token; answers `{"proof"}`, the hexadecimal HMAC-SHA256 of the nonce keyed by the signature of that payload (`400 bad_request` on another body) |
| `POST /api/call/<method>` | body `{"params": {…}}`, header `X-Tct-Token` (an `app` token); runs `<method>` as the actor `app` |
| `POST /api/window` | header `X-Tct-Token` (the window token); waits up to 20 s and answers `{"url": <next address or null>}` |

- **The window.** `tct app` adds `w=1` to the address of its own window, and that page waits at
  `/api/window` with its window token. `app.show {url}` (a daemon method, never for `mcp:*`) gives an address of
  `app.link` to every page that waits and returns `{shown}`. The page changes its screen only, and keeps what
  is typed; it loads the new address only if it cannot renew its session.
- **Renewal (BL57).** Every app page keeps the window token (a `link` token of view `window`, valid after a
  daemon restart) and renews with it every minute, and once when a call answers `bad_token`, then sends that
  call again. So a page goes on after a restart of the daemon on the same port. The page also holds a Web Lock
  (`tct.app.open`), so that the browser does not freeze it in the background (not proven on Windows).
- **Proof first.** Before it sends the window token (renewal or `/api/window`), the page asks `/api/prove`
  with a new nonce and checks the answer against the signature it holds. So a program that took the port of a
  stopped daemon does not get the token.

- **Tokens.** Scopes are now `link`, `bridge`, `boot` and `app`. A `boot` token lives 60 s
  (`BOOT_TTL_SECONDS`) and is spent once: the server keeps a locked set of used codes, so a URL seen
  later (history, a screen share) opens nothing. An `app` token is bound to no base and survives only
  until a daemon restart. It and the window token live 30 days from the last renewal
  (`SESSION_TTL_SECONDS`): that is how long the computer may sleep.
- **Allow-list.** `/api/call` accepts only `APP_METHODS`: `kb.list`, `kb.forget`, `kb.open`, `kb.init`,
  `kb.migrate`, `kb.scan`, `kb.status`, `kb.policy`, `kb.taxonomy`, `kb.log`, `kb.set_lang`, `plan.list`,
  `plan.undo`, `trash.list`, `trash.restore`, `trash.old`, `trash.empty_old`, `trash.remind`, `job.status`, `view.load`, `view.act`, `settings.get`,
  `settings.save`, `profile.get`, `profile.save`, `runtime.providers`, `runtime.provider_set`,
  `runtime.provider_remove`, `runtime.key_set`, `runtime.check`, `runtime.chat`, `runtime.answer`, `runtime.chat_events`,
  `runtime.chats`, `runtime.chat_get`, `setup.facts`, `setup.check`, `setup.plan`, `setup.apply`, `update.check`, `update.apply`, `kb.allow_folders`, `kb.analyze`, `runtime.serve`, `job.cancel`, `kb.pick_folder`, `naming.survey`, `naming.apply`, `doc.by_hand`, `doc.open`, `doc.get`, `doc.set_metadata`, `kb.check_new`, `logs.report` and `graph.names` (55 methods; `graph.names` is for the explore screen (BL56); `trash.old`, `trash.empty_old` and `trash.remind` are for the old trash row of the dashboard and its setting; `naming.survey` and `naming.apply` are for the naming row of the dashboard, the four `doc.*` for the documents to read by hand, `kb.check_new` for the health line of the dashboard; Phase 39 added `kb.analyze`, `runtime.serve` and `job.cancel` for the analysis on the dashboard, and `kb.pick_folder` for the folder button; the Gate G5 second run added `runtime.chats`, `runtime.chat_get` and `setup.check`; `kb.forget` came with the Gate G5 first run; AL12 added the three dialogue commands;
  AL5b added the three `setup.*`; AL2a added `kb.init`, `kb.scan`, `plan.undo`, `trash.list`
  and `trash.restore` for the bases and journal screens; AL2b added `kb.set_lang`, `profile.*` and
  the four provider commands for the settings screen). Another method is `404 not_found`; a `link` or `bridge` token
  is `403 bad_token`. Never `trash.purge` (it takes any batch; `trash.empty_old` takes old ones only), nor
  `plan.approve` or `policy.approve` directly: an approval goes through `view.act`, from the view
  that showed what is approved.
- **Checks.** Every request needs the server's own `Host`. A write (`POST`) needs the page's own
  `Origin`; a read (`GET /app`) takes no `Origin` or its own. The body is JSON only (415 otherwise),
  at most 1 MiB (413), and an object (400). A relative `path` or `kb` is `invalid_argument`.

## `tct mcp`

`tct mcp [--lang en|fr|de] [--kb PATH]` is a stdio MCP server that runs inside the runtime's process
tree and relays to the daemon. It holds no state: if the daemon restarts, it reconnects at the next
call. Nothing but the protocol goes to stdout. The default base, the actor and the language are in
[MCP surface](mcp-surface.md#the-facade-tct-mcp).

**Startup budget:** a median under 2 s and a worst run under 3 s to the `initialize` answer (raised from
1.5 s at gate G2: the SDK import alone takes 0.95 s). To hold it, `cli.main.main()` takes an argparse
fast path for `mcp` (`telcontar.mcp.run`) and does not load the Typer app. The Typer `mcp` command is
there only for `tct --help`.

## File watching (MEC-17)

The daemon watches each open base with `watchfiles` (`telcontar.daemon.watcher`; chosen over `watchdog`
because it has win_arm64 wheels and raises no noise on reads). A base opened later gets its watcher at
the next 0.2 s tick.

- `.tct/` is filtered out: a scan writes there, and watching it would be a loop.
- A batch of changes closes after half a second of quiet, or about `[daemon] watch_debounce` seconds (default 2.0) after its first
  change. It marks the
  base dirty (`dirty_kbs` in `daemon.status`) and emits `kb.dirty {kb, at, changes, reason}`. The MCP
  facade turns it into an update of `tct://kb/status`.
- It then starts `kb.scan` with the actor `daemon`, unless the base's `kb.toml` says
  `auto_scan = false`. The base then stays dirty.
- A batch that arrives during a scan starts one more scan after it. The dirty mark goes when a scan that
  started after the last batch succeeds.
- A watcher failure (inotify out of watches, a Windows buffer overflow, a missing folder) is logged,
  marks the base dirty with the reason `watcher_failed: <ExceptionName>`, and starts a scan. The watcher
  starts again after 60 s.

`[daemon] watch = false` turns watching off. Only `ci-windows.yml` exercises the real Windows
behaviour; the overflow is tested with an injected failure. A drop-box folder that is filed
automatically comes after 2.0.

## CLI (`tct`)

Typer and Rich. Each command is a module of `telcontar/cli/commands/`, imported automatically: adding a
command means adding a file. All share the Typer `app` of `telcontar/cli/app.py`. `telcontar` stays an
alias of `tct` until 3.0 and prints a notice on stderr.

To start fast, `tct` imports only the module of the command in its first argument (the module has the
command's name, with `_` for `-`; `uninstall` is in `install`). With no argument, an option first or an
unknown name, it imports them all, so `tct --help` stays complete.

- **`--json`** prints the exact core result on stdout (UTF-8, indented by 2). An error is `{"error":
  {"code", "message", "hint", "data"?}}` on stdout. Without `--json`, the result is rendered with Rich,
  and an error goes to stderr as `error <code>: <message>` with a `hint:` line. `tct version --json` is
  the one exception: a compact `{"name", "version"}`.
- **`--kb <folder|id>`** is on every command that works on a base, except `init` and `migrate`. The
  default is the base that holds the current folder.
- **A document** is an id or a path relative to the current folder.

| Exit code | When |
|---|---|
| 0 | ok |
| 1 | any other error |
| 2 | `invalid_argument`, usage errors |
| 3 | `approval_required`, `plan_not_approved`, `migration_required`, `policy_locked` |
| 4 | `budget_exceeded` |

**Commands that need a person** (`plan approve`, `policy approve`, `taxonomy validate`, `contradictions
resolve`) work only at a terminal (stdin and stderr are TTYs). They show what is approved on stderr, ask
with "no" as the default, and have no `--yes`. Without a terminal, or on a no, they exit 3.

### Read a base

| Command | Purpose |
|---|---|
| `tct status [--path P] [--state S]... [--type T]` | the state of the base (`kb.status`). See [Document state](document-state.md#tct-status) |
| `tct check [--limit 1..500]` | the health check (`kb.check`, default 10 items per finding). It changes nothing |
| `tct duplicates` | identical files, with "(keep)" after the copy to keep (`kb.duplicates`) |
| `tct log [--since --until --kind --limit --cursor --oldest-first]` | the history (`kb.log`); `--kind` repeats |
| `tct show <doc>` | a record with its provenance (`doc.get`) |
| `tct diff <since> [--limit]` | what changed since a date, an event or a scan (`kb.diff`) |
| `tct stats [--depth]` | deterministic counts, for skills (`kb.stats`) |
| `tct contradictions [--all]` | the open contradictions; those that change which document to read are marked |
| `tct taxonomy show [--version N]` | the categories with their documents; with no taxonomy, the templates of the profile |
| `tct policy show [--version N]` | the mode, and the policy in force, else the newest |

### Build and maintain a base

| Command | Purpose |
|---|---|
| `tct init [dir] [--name --profile]` | create a base (`kb.init`) |
| `tct scan` | scan, wait, print the summary. It joins a scan that already runs and resumes an interrupted one |
| `tct sample [--session ID]` | show the next discovery round and the stop state (`discovery.sample`, which records the round) |
| `tct analyze` | prepare an analysis, and run it with `--run` (below) |
| `tct ventilate` | file documents with the local stages (below) |
| `tct rename [--pattern P]` | rename the documents by the naming convention of the base (below) |
| `tct export [register]... [--to FOLDER]` | write the registers (`kb.export`); `--to` drafts a plan. See [Repository](repository.md#derived-registers-tctnotesregisters) |
| `tct rebuild --index\|--graph\|--all` | rebuild the local index, the graph or both from `.tct/`. With no option it exits 2, because a rebuild takes time |
| `tct migrate [dir] [--dry-run] [--profile ID] [--yes]` | migrate a 1.x `.organizer/`, scan, then offer to copy the 1.x model settings and key once. See [Migration](migration-1x.md) |
| `tct profile convert <toml> [-o PATH]` | convert a 1.x profile, to stdout or to a new file. No base, no daemon |

### Decide and undo

| Command | Purpose |
|---|---|
| `tct plan preview <id>` | the changes, the checks, whether approval is needed, and the operations to check by hand under a policy |
| `tct plan approve <id>` | approve, after the preview (a person) |
| `tct plan apply <id>` | apply an approved plan and wait |
| `tct plan quarantine-1x` | draft the plan that moves the 1.x `_quarantine/` files to the trash |
| `tct undo [plan_id]` | take back a plan, by default the last applied one |
| `tct restore [batch] [--path P] [--list]` | put a trash batch back; a taken name gets a suffix |
| `tct purge [batches...] [--older-than-days N] [--list] [--yes]` | delete trash batches for good, after asking. With the app's button for old batches, it is the only deletion of documents in the product |
| `tct contradictions resolve <id> (--winner KU \| --keep-both) [--justification TEXT]` | settle a contradiction (a person) |
| `tct taxonomy validate` | validate the latest version (a person). It says first that this also puts a policy in force. A taxonomy written meanwhile is refused |
| `tct policy approve [--version N]`, `tct policy revoke` | approve the newest proposal (a person); end the policy in force (no terminal needed) |

### Install and run

| Command | Purpose |
|---|---|
| `tct setup [--answers FILE.toml] [--dry-run] [--command PROG]` | the [setup wizard](integration-deployment.md#setup-wizard-int-06) |
| `tct install <runtime>... [--dry-run]`, `--list` | connect telcontar to a runtime; `tct install explorer` adds the right-click menu |
| `tct uninstall <runtime>...`, `--all [--keep-data\|--remove-data]` | take it back. See [Integration & deployment](integration-deployment.md#tct-install-runtime-int-01-int-04) |
| `tct allow-folders` | lets the packaged `tct.exe` write in the folders that Defender's controlled folder access protects, after a Windows administrator prompt, and stops the daemon (Defender reads the permission when a program starts). The app's button (`kb.allow_folders`) also makes the base, scans it and opens the app again |
| `tct update [--check] [--yes]` | a newer release: see [Updates](integration-deployment.md#updates) |
| `tct models list\|pull\|verify [KEY...]` | the local models. See [Local inference](local-inference.md#models-and-downloads) |
| `tct app [--browser]` | open the local app (below) |
| `tct daemon [--status] [--stop] [--detach] [--idle-timeout S]` | run the daemon in the foreground, or control it. `--status --json` prints `{"running": false}` and exits 0 when none runs. Without `--json`, a running daemon's status ends with the path of the log |
| `tct mcp` | the MCP server, started by the runtimes |
| `tct explorer <action> <folder>` | hidden: what the right-click verbs run. See [Right-click menu](integration-deployment.md#right-click-menu) |

### `tct analyze`

`tct analyze [--depth L2|L3] [--reproduce-by PRODUCER] [--model ID] [--run] [--yes]` starts `kb.analyze`,
waits, and prints the worklist id, the documents and batches, the estimate (tokens, price when known,
local CPU minutes), what was left out and the warnings. A runtime then serves the worklist with the
skill `tct-analyse-document`.

With **`--run`** the embedded runtime does the model pass: `kb.analyze` gets `embedded`, so the estimate and
the `blocked` count are those of that runtime (`tct ventilate --llm` does the same). The command prints on stderr how many
documents the model will read, the tokens, the price, and where it stops (twice that, or the cap of the
base), then asks "Run the model now?" (default no). It calls `runtime.serve`, waits and prints what the
model read (`items` less `failed`), then how many documents could not be finished. When the limit
stopped it, run the command again to go on. `--json` gains `served`, the
`ServeReport`.

- `--yes` answers the question, for scheduled tasks. Without a terminal and without `--yes`, it exits 3
  (`confirmation_needed`). On a no, nothing is sent and the worklist stays ready.
- `job_running` is reported, not joined.

### `tct ventilate`

`tct ventilate [--path PREFIX] [--calibrate] [--llm] [--yes]` runs `placement.suggest`, drafts
`placement.plan`, previews it, and applies it **only when the preview needs no approval**. It never
approves: otherwise it exits 3 (`person_needed`, `data.plan_id`) and the plan waits. It prints the
moves and renames of the plan, the
counts, the operations to check by hand and the `tct undo` hint. When the plan could not take every
document, it says how many are left.

Once the plan is applied, or waits, it calls `kb.export` with `refresh` and prints each register that got lines
or lacks some, then the number of new documents not analysed (`kb.status`, state `new`, level `L0` or `L1`).
In `--json`: `registers` and `not_analysed`, under `error.data` when the plan waits.

- `--calibrate` only measures the thresholds of the stages (`placement.calibrate`).
- `--llm` also serves the undecided documents with the embedded runtime, as `tct analyze --run` does.

### `tct rename`

`tct rename [--pattern PATTERN]` calls `naming.apply`, waits, and prints the documents renamed, those left as
they are and why, the least sure names and the `tct undo <plan_id>` hint. When the plan waits, it exits 3
(`person_needed`, `data.plan_id`). With `--pattern`, unless that pattern is already in force, it first
proposes the convention, shows examples and counts, asks "Approve this naming convention?" (default no) and
approves it. That needs a terminal (else exit 3, `person_needed`); there is no `--yes`.

### `tct app`

It calls `app.link`, so it needs the daemon (`not_supported` with `--in-process`). With a base (the
current folder or `--kb`), the app opens on its dashboard; else on the list of bases.

On Windows with Microsoft Edge, and without `--browser`, it opens a window of its own (`msedge --app`,
`telcontar/web/window.py`); else the browser, also when the window cannot open. There is one window: the next
launch or right-click sends it the new address through [`app.show`](#the-app-phase-37-al1) and brings it to the
front. When no page takes the address, a new window opens. A launch while the first window still loads opens a
second one (a marked shortcut). pywebview is not used
([ADR-15](../decisions.md#adr-15-local-web-app-plus-a-minimal-embedded-runtime-q-15-q-16)).
On Linux with no display it opens nothing. The URL holds a code that works once, for one minute:
it is printed on stderr only at a terminal, and never in `--json` (`{"opened": bool, "how": "window",
"browser" or null}`). When nothing opened and there is no terminal, it exits 1.

## Acceptance criteria

1. Two CLI processes and one `tct mcp` on the same base at once: all succeed; writes are
   serialised; no lock error reaches the user.
2. Killing the client of a running scan does not stop the scan; `tct status` shows its progress.
3. Killing the daemon during a resumable job and restarting it resumes the job from its checkpoint. This
   holds for a scan and for an `analyze` job.
4. Idle stop happens after the timeout with no client; never while a job runs.
5. Windows named pipe and Linux socket refuse a connection from another OS user (manual check on
   Windows).

| Criterion | POC-6 scenario | Test |
|---|---|---|
| 1 | S5 (`job_running` is the answer for the second scan) | `tests/daemon/test_acceptance.py` |
| 2 | S6 | `tests/daemon/test_acceptance.py` |
| 3 | S10 (`SIGKILL` in the middle of a scan) | `tests/daemon/test_acceptance.py` |
| 4 | S7 | `tests/daemon/test_lifecycle.py` |
| 5 | S8 | `test_endpoint.py`, `test_windows.py`; another user: by hand |

The same file holds S2 (five clients at once get one daemon) and S9 (the daemon outlives the process that
started it; the Windows variant is in `tests/daemon/test_windows.py`). S1, S3 and S4 are measurements, not
contracts.
