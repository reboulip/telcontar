# MCP Tools Reference

This page lists what the MCP server of telcontar (`tct mcp`) exposes: tools, resources, prompts and
skills. Each tool call goes to one core command, through the local daemon; the server keeps no
state. The design and the full rules are in the
[MCP surface spec](../developer/v2/specs/mcp-surface.md).

## Rules for every tool

- **Base.** Most tools take an optional `kb`: a base id or an **absolute** root path. Without it,
  the server uses the `--kb` option of `tct mcp`, else the base that holds the current folder, else
  the only open base. `kb_init`, `job_status` and `job_cancel` take no `kb`.
- **Result.** Each tool declares an output schema and returns structured content. The text part
  holds a short summary line, then the same result as JSON.
- **Annotations.** Below, "read-only" means `readOnlyHint` true, "write" means false, and
  "idempotent" means `idempotentHint` true. Only `plan_apply` and `naming_apply` have
  `destructiveHint` true. `openWorldHint` is always false.
- **Lists** are paginated: pass `next_cursor` (or `offset`) back to get the next page.
- **Jobs.** A long operation returns a `job_id` at once. Follow it with `job_status`.
- **Errors** are an `isError` result with structured content `{code, message, hint, data?}`. The
  stable codes are in the spec's [Error codes](../developer/v2/specs/mcp-surface.md#error-codes)
  table.
- **No delete.** No tool deletes, purges or undoes. A file change goes through a plan that the user
  approves; a removed file goes to the trash.

## What only the user decides

The model proposes; the user decides. Some acts have **no model tool**. A person does them in a
terminal (`tct`), in the app (`tct app`), or in a view:

- approve, amend or reject a plan (the form of `plan_apply`, the plan view, the app,
  `tct plan approve`);
- undo a plan, restore from the trash, purge the trash (`tct undo`, `tct restore`, `tct purge`);
- approve a stored policy outside the form of `policy_propose` (`tct policy approve`), or revoke a
  policy (`tct policy revoke`);
- edit the base's profile, the settings and the model providers (the app).

The core refuses these commands to an MCP actor with `approval_required`, except the policy
revocation. The server can still relay the user's own answer to a form or a view: it approves,
amends or rejects a plan, or approves a policy.

Other writes raise trust. The server then asks the user in a **form** (MCP elicitation), or takes
the user's own words relayed from the chat. Each tool below says which. A client without form support
gets `approval_required` for a write that needs a form. A declined or cancelled form changes
nothing. Details: [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation) and the
[trust rule](../developer/v2/specs/safety-policy.md#trust-rule).

---

## Base

### `kb_init`

Create a knowledge base (`.tct/`) in an existing folder, or report the base already there. The new
base is open at once.

- **Inputs:** `path` (absolute), `name?`, `profile?` (a built-in profile id; default `generic`).
- **Annotations:** write, idempotent. No `kb`.
- **Result:** `{kb_id, root, name, profile, schema_version, created}`.

### `kb_scan`

Refresh the inventory: new, modified, moved and missing files. A scan that already runs answers
`job_running` with its `job_id`.

- **Inputs:** `kb?`.
- **Annotations:** write, idempotent. A job.
- **Result:** `{job_id}`.

### `kb_status`

Git-like state of the base: counts, last scan, running jobs, reliability and next steps. Call it
first.

- **Inputs:** `kb?`, `path?` (a folder), `state?` (a list), `type?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{v, kb, filters, last_scan, jobs, documents, files, knowledge, reliability,
  suggestions, readme, readme_hint}`.

### `kb_dashboard`

Show the base's dashboard to the user, as a page (view `ui://tct/dashboard`). Only when the user asks
to see the base; for the model's own answers, `kb_status` is the tool.

- **Inputs:** `kb?`.
- **Annotations:** read-only, idempotent. Opens a view.
- **Result:** the same as `kb_status`.
- **Spec:** [MCP Apps](../developer/v2/specs/mcp-surface.md#mcp-apps).

### `kb_read`

Read one view of the base. This is the first way to read it, because most clients show no resource
to the model; the resource `tct://kb/<view>` is the other one. The status and the history have their own tools, `kb_status` and `kb_log`.

- **Inputs:** `view` (`profile`, `taxonomy`, `readme`, `glossary`, `memory`, `check` or `policy`),
  `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{view, content}`; `content` is the JSON of the [resource](#resources).

### `profile_draft`

Prepare the base's profile without writing it. Without `header`, it gives the base's own profile file
(or a new header that extends the built-in profile) and the schema of a header. With `header`, it runs
the checks of a save. Only the user saves a profile, in the app: Settings, "Edit the profile of this
base". `kb_read` with the view `profile` gives the merged profile instead, the inherited parts
included.

- **Inputs:** `header?` (the YAML header, as an object), `body?` (Markdown guidance), `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{file}` (`profile`, `header`, `body`, `digest`, `builtins`, `json_schema`) or
  `{check: {valid, errors, document_types}}`. Each error has a `pointer` (the place in the header)
  and a `message`. A profile the machine policy forbids is the error `policy_locked`.
- **Spec:** [Profiles](../developer/v2/specs/profiles.md).

### `kb_log`

The base history, newest first, paginated.

- **Inputs:** `kb?`, `since?`, `until?`, `kinds?`, `limit?`, `cursor?`, `order?` (`asc` or
  `desc`).
- **Annotations:** read-only, idempotent.
- **Result:** `{events, next_cursor}`.

### `kb_duplicates`

Groups of identical files (same bytes) from the latest scan. Each group names the copy to keep
(`canonical`) and the other copies, which a cleanup plan can send to the trash.

- **Inputs:** `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{groups, files, extra}`; `extra` counts the copies beyond the canonical ones.

## Documents

### `doc_list`

Documents with their state and knowledge level, filtered and paginated.

- **Inputs:** `kb?`, `state?` (a list), `level?`, `path_prefix?`, `limit?`, `cursor?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{items, next_cursor}`.

### `doc_get`

One document by id or base-relative path: state, history, versions, and fields with their
provenance.

- **Inputs:** `doc`, `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** the document record (`doc_id`, `path`, `state`, `content_id`, `level`, `fields`, …).

### `doc_text`

The text of one document as whole fragments, a page at a time. Read until `next_cursor` is null.
For an MCP client, each call runs the egress and sensitivity checks and is written to the egress
log; a refusal is `egress_blocked`.

- **Inputs:** `doc`, `kb?`, `fragments?` (fragment ids or locators), `cursor?`, `max_chars?`
  (1,000 to 200,000; default 40,000).
- **Annotations:** read-only, idempotent.
- **Result:** `{doc_id, uri, content_id, chars, fragment_count, fragments, next_cursor, scanned_pages}`. `uri`
  is the `file://` address of the file, to link to it from an answer. `scanned_pages`: pages read from an
  image, where a word may be wrong. A long scan answers `job_running` while pages are left: ask again.
- **Spec:** [Rules for every tool](../developer/v2/specs/mcp-surface.md#rules-for-every-tool).

### `doc_image`

One page of a PDF, or of a PNG, JPEG or TIFF file, as a JPEG image, for a model that sees: a drawing, a
chart, a table, or a scan whose text is doubtful. The pictures inside Office files are not given.

- **Inputs:** `doc`, `page?` (from 1; default 1), `kb?`.
- **Annotations:** read-only, idempotent.
- **Checks:** those of `doc_text`, and each call is written to the egress log. An image cannot be masked:
  when a sensitivity rule masks or blocks personal data, the text recognition of this machine reads the
  image first. The image is refused (`egress_blocked`) when it shows such data (`pii:<class>`) or when it
  cannot be checked (`pii_unchecked`: a model is not installed). A face, a signature or handwriting is
  not seen by this check.
- **Result:** the image, and `{doc_id, uri, content_id, page, pages, mime, width, height}`.
- **Spec:** [Rules for every tool](../developer/v2/specs/mcp-surface.md#rules-for-every-tool).

### `doc_set_metadata`

Write profile fields of a document. Each value carries a source, a confidence from 0 to 1, a
producer, and evidence (a fragment and a quote) where the profile asks for it. A field outside the
profile is refused, and so is a `type` that is not one of its document types, whatever the source
(the error lists the valid ids). A value a model read never overwrites one the user wrote.

- **Inputs:** `doc`, `fields` (a map of field name to value), `reason?`, `kb?`.
- **Annotations:** write, idempotent.
- **User:** send `source: human` only for a value the user just gave in this conversation, in their
  words. It is stored as their word (producer `chat`).
- **Result:** `{doc_id, fields}`.
- **Spec:** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

### `doc_set_state`

Set a document state. `exclude` and `quarantine` lower trust: a model may send them. `include`,
`release` and `validate` raise trust.

- **Inputs:** `doc`, `state` (`exclude`, `quarantine`, `include`, `release` or `validate`),
  `reason?`, `kb?`.
- **Annotations:** write, idempotent.
- **User:** `include`, `release` and `validate` ask the user in a form; without form support they
  are refused (`approval_required`).
- **Result:** `{doc_id, state, changed}`.
- **Spec:** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

### `note_save`

Save a note (a new file in `.tct/notes/`, never overwritten), or add a durable instruction to the
base memory (`.tct/memory.md`, readable at `tct://kb/memory`).

- **Inputs:** `kind` (`note` or `memory`), `text`, `name?`, `kb?`.
- **Annotations:** write.
- **Result:** `{kind, path, chars}`.

## Jobs

### `job_status`

State, progress and result of a job. It waits up to 10 seconds for the job to end: call it again
while the state is `queued` or `running`.

- **Inputs:** `job_id`.
- **Annotations:** read-only, idempotent. No `kb`.
- **Result:** `{job_id, kind, kb, state, progress, result, error, created_at, started_at,
  ended_at}`.
- **Spec:** [Jobs and tasks](../developer/v2/specs/mcp-surface.md#jobs-and-tasks).

### `job_cancel`

Cancel a running job. A job that already ended is left as it is.

- **Inputs:** `job_id`.
- **Annotations:** write, idempotent. No `kb`.
- **Result:** the same as `job_status`.
- **Spec:** [Jobs and tasks](../developer/v2/specs/mcp-surface.md#jobs-and-tasks).

## Plans

Every file change goes through a plan: `plan_create`, `plan_add_ops`, `plan_preview`, then the user
approves and `plan_apply` runs it. The operations and the plan states are in
[Safety and policy](../developer/v2/specs/safety-policy.md#operations).

### `plan_create`

Start an empty plan. Nothing changes yet. The user reads the title and the rationale.

- **Inputs:** `title`, `rationale` (at most 500 characters), `taxonomy_version?`, `kb?`.
- **Annotations:** write.
- **Result:** `{plan_id, title, state, revision, op_count}`.

### `plan_add_ops`

Add typed operations to a plan: `move`, `rename`, `mkdir`, `trash`, `quarantine`, `archive`,
`write_file`, `set_category`. A document is named by its id. The plan goes back to draft.

- **Inputs:** `plan_id`, `ops`, `kb?`.
- **Annotations:** write.
- **Result:** `{plan_id, title, state, revision, op_count}`.
- **Spec:** [Safety and policy, Operations](../developer/v2/specs/safety-policy.md#operations).

### `plan_preview`

Show what a plan would do and what to check (collisions, long paths, bad names). Returns the
`confirm_token` of this revision. When `approval.required` is false, the model calls `plan_apply`
at once. Otherwise the plan view opens (`ui://tct/plan`), or the result carries a `view_link` for a
client without views, and the model calls `plan_wait`.

- **Inputs:** `plan_id`, `limit?`, `kb?`.
- **Annotations:** write, idempotent (it stores the preview and the token). Opens a view.
- **Result:** `{plan_id, revision, state, confirm_token, ok, counts, changes, checks, truncated,
  approval, …}`.

### `plan_wait`

Right after `plan_preview`, wait until the user approves or rejects the plan in the view or at the
link. One call lasts 50 s for a client with views, 5 minutes otherwise. `answered` false: call again.
An approval in the view also starts the apply (`job_id`).

- **Inputs:** `plan_id`, `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{plan_id, revision, state, rejection, approved_via, job_id, answered}`.

### `plan_apply`

Apply a plan the user approved. Files are moved, never erased, and every operation is journaled.
Calling it again on an applied plan changes nothing.

- **Inputs:** `plan_id`, `confirm_token?` (from the last preview), `kb?`.
- **Annotations:** **destructive**, idempotent. A job.
- **User:** when the plan needs approval, the server asks the user in a form. Without a form it
  answers `approval_required`; a declined form answers `plan_not_approved`. The `confirm_token`
  alone never approves a plan.
- **Result:** `{plan_id, job_id, state}`.
- **Spec:** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

## Analysis and search

### `analyze`

Prepare an analysis; no model is called here. Without `worklist_id`, it starts a job whose result
holds the cost estimate and the `worklist_id`. With `worklist_id`, it returns the next batch of
fragments to read (`doc_text`) and fields to write (`doc_set_metadata`). Skill:
`tct-analyse-document`.

- **Inputs:** `depth?` (`L2` or `L3`; default `L2`), `selection?`, `worklist_id?`,
  `batch_tokens?` (default 30,000), `model?`, `kb?`.
- **Annotations:** write (it updates the worklist). A job without `worklist_id`. An offer of a
  text counts when `doc_text` reads it, not when the batch is served.
- **Result:** `{job_id}` or `{batch}`.
- **Spec:** [Analysis contract](../developer/v2/specs/mcp-surface.md#analysis-contract).

### `search`

Full-text search, best first: field values, fragments, notes, concepts, entities and knowledge units.
Word endings do not matter ("contract" finds "contracts"). A hit shows the passage around the words,
unless the egress policy keeps it back: read more with `doc_text`. A hit with
`superseded_by` set, or a unit not `in_force`, is history.

- **Inputs:** `query` (1 to 500 characters), `limit?` (default 20), `mode?` (`all` or `any`),
  `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{query, hits}`.
- **Spec:** [Dialogue tools](../developer/v2/specs/mcp-surface.md#dialogue-tools).

## Knowledge graph

### `graph_query`

Read the knowledge graph with one read-only Cypher statement (`MATCH`, `OPTIONAL MATCH`, `WITH`,
`UNWIND`, `RETURN`; at most 4 hops, at most 200 rows). Returns the rows, the traversed subgraph and
the paths.

- **Inputs:** `cypher`, `params?`, `limit?` (default 200), `view?` (`paths` or `mermaid`), `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{engine, columns, rows, truncated, subgraph, paths, view_text}`.
- **Spec:** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `graph_show`

Once per answer from the graph: show the user the nodes the answer cited and their neighbours (view
`ui://tct/subgraph`).

- **Inputs:** `ids` (node ids), `kb?`.
- **Annotations:** read-only, idempotent. Opens a view.
- **Result:** `{seed, engine, seeds, nodes, relations, truncated}`.
- **Spec:** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `graph_upsert`

Add or update concepts, people, organisations, events and relations, each with source, confidence,
producer and evidence. A node with the same label is updated, not duplicated. Nothing is erased: a
relation ends with `valid_to`.

- **Inputs:** `nodes?`, `relations?`, `reason?`, `kb?`.
- **Annotations:** write, idempotent.
- **User:** send `validated`, `rejected`, `source: human` or a merge only for what the user just
  said in this conversation. It is stored as their word.
- **Result:** `{nodes, relations}`.
- **Spec:** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `ku_upsert`

Record knowledge units: atomic statements (a decision, a definition, a requirement, …) with the
fragment, a quote, source, producer and confidence. `replaces` marks an older unit as replaced. Two
units that clash are declared in `contradictions`.

- **Inputs:** `units?`, `contradictions?`, `reason?`, `kb?`.
- **Annotations:** write, idempotent.
- **User:** a model never validates a unit. Only the user resolves a contradiction
  (`contradiction_resolve` or `tct contradictions resolve`).
- **Result:** `{units, contradictions}`.
- **Spec:** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

## Discovery

### `discovery_sample`

Open or resume the discovery session and get the next round of documents to read: a small, varied
sample with the reason for each pick. A round not saved is given again. Skill: `tct-discover`.

- **Inputs:** `session_id?`, `kb?`.
- **Annotations:** write, idempotent.
- **Result:** `{session_id, round, resumed, picks, population, zones, hypotheses, stop,
  sheet_version, comments}`; `comments` is what the user asked to write again in the sheet.
- **Spec:** [Discovery tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

### `discovery_save`

Save a discovery round: the documents read or skipped, the hypotheses and the sheet sections. The
sheet shows in the base's `README.md`, between the tct markers. It tells a person or an agent how to
use the base, in the sections `purpose`, `where_to_find`, `reference_documents`, `naming`, `careful`,
`key_concepts` and `main_actors`; a section with no text is left out. `close` ends the session and
confirms nothing.

- **Inputs:** `session_id`, `read?`, `skipped?`, `hypotheses?`, `sections?`, `close?`, `reason?`,
  `kb?`.
- **Annotations:** write, idempotent.
- **User:** send `confirmed` only for an item the user just confirmed in this conversation. A
  confirmed section is never overwritten by a hypothesis.
- **Result:** `{session_id, round, read, skipped, hypotheses, sections, dropped, replaced_comments, readme,
  readme_hint, sheet_version, stop}`.
- **Spec:** [Discovery tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

### `sheet_review`

Once the sheet is written: open the identity sheet (`ui://tct/review`), where the user accepts each
section or says what to write again.

- **Inputs:** `kb?`.
- **Annotations:** read-only, idempotent. Opens a view.
- **Result:** `{text, version, sections, readme, pending_edits}`; a section can carry a `comment`.
- **Spec:** [Discovery tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

## Taxonomy, placement and policy

### `taxonomy_save`

Write the whole taxonomy (categories, rules, naming), or start a draft from a `template` of the
profile. A validated version is never rewritten: a change makes the next draft. Opens the taxonomy
view (`ui://tct/taxonomy`).

- **Inputs:** `version?` (read it from `tct://kb/taxonomy`), `taxonomy?`, `template?`, `status?`
  (`draft` or `validated`), `reason?`, `kb?`.
- **Annotations:** write, idempotent. Opens a view.
- **User:** validating asks the user in a form. A validation also puts a policy in force for that
  version (`policy` in the result).
- **Result:** `{version, status, created, changed, file, summary, warnings, policy}`.
- **Spec:** [Taxonomy tools](../developer/v2/specs/mcp-surface.md#taxonomy-tools).

### `placement_suggest`

Propose a category of the taxonomy for each document; nothing moves. Without `run_id`, it starts a
job whose result has the `run_id`. With `run_id`, it returns a page of the proposals.

- **Inputs:** `run_id?`, `selection?`, `taxonomy_version?`, `undecided_only?`, `offset?`, `limit?`
  (default 100), `kb?`.
- **Annotations:** write, idempotent. A job without `run_id`.
- **Result:** `{job_id}` or `{page}`.
- **Spec:** [Placement tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_set`

Record the category of documents (categories of `tct://kb/taxonomy`), with an honest confidence. A
confirmed placement is never replaced.

- **Inputs:** `placements`, `source?` (`model` or `human`), `run_id?`, `model?`, `kb?`.
- **Annotations:** write, idempotent.
- **User:** send `source: human` only for a choice the user just made in this conversation. It is
  stored as their word.
- **Result:** `{written, unchanged, dropped}`.
- **Spec:** [Placement tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_review`

Once the last batch of a run is recorded: open the review (`ui://tct/review`), where the user
confirms the proposals or changes them. Call it once per run, then `placement_plan`.

- **Inputs:** `run_id`, `offset?`, `limit?` (1 to 200; default 50), `kb?`.
- **Annotations:** read-only, idempotent. Opens a view.
- **Result:** `{batch_id, kind, total, rows, options}`, the least sure first.
- **Spec:** [Placement tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_plan`

Draft the plan of a placement run (the newest by default): folders, moves and categories for the
decided documents, and their new names when an approved naming convention is in force and the fields of
the name are sure. Nothing changes: show it with `plan_preview`. `remaining` above 0: call again
after this plan is applied.

- **Inputs:** `rationale`, `run_id?`, `kb?`.
- **Annotations:** write.
- **Result:** `{plan_id, title, state, revision, op_count, remaining, unsure}`.
- **Spec:** [Placement tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `policy_propose`

Propose which operations may run without asking the user (approval mode `policy`). A taxonomy that
the policy names must be validated. A declined proposal is kept and changes nothing.

- **Inputs:** `policy`, `rationale` (1 to 500 characters), `kb?`. `policy` has a `structure`, a
  `naming`, or both. With no `structure`, only the naming changes: any other rule sent is left out,
  and the rules in force stay.
- **Annotations:** write, idempotent. Opens the policy view (`ui://tct/plan`).
- **User:** the server asks the user in a form. Without a form, `approval` is `not_asked`; the user
  can run `tct policy approve`. With `naming` and no `structure`, the form shows how many documents are
  renamed, up to three names before and after, and how many keep their name; once the user approves,
  the renames start at once.
- **Result:** `{version, digest, status, created, approval, examples, to_rename, left_aside, renamed}`.
  With a `naming`: some documents and the name each would get, how many would be renamed, and how many
  keep another name, by reason. `renamed`, after such an approval in the form: `renames`, `left_aside`,
  `least_sure`, `plan_id`, `approval_required` and `job_id`. With `approval_required`, the plan waits.
- **Spec:** [Policy tool](../developer/v2/specs/mcp-surface.md#policy-tool).

### `naming_apply`

Rename every document of the base that does not follow the naming convention the user approved. The
documents whose fields are missing or not sure enough keep their name.

- **Inputs:** `kb?`.
- **Annotations:** write, destructive, idempotent.
- **User:** no question: the approval of the convention is the decision. When the approval mode of the
  user or of the base asks for each plan, `approval_required` is true and the plan waits: `plan_preview`,
  then `plan_apply`. With no approved convention, the tool refuses (`no_naming_convention`).
- **Result:** `{pattern, version, renames, left_aside, remaining, least_sure, plan_id, approval_required,
  state, job_id}`. Follow `job_id` with `job_status`. The user can undo the renames.
- **Spec:** [Policy tool](../developer/v2/specs/mcp-surface.md#policy-tool).

## Bundles and registers

### `bundle_candidates`

Group the documents that may be copies or versions of one another, or speak of one subject. Nothing
is recorded as a fact. Without `run_id`, it starts a job; with `run_id`, it returns a page of groups,
the surest first.

- **Inputs:** `run_id?`, `selection?`, `offset?`, `limit?` (default 50), `kb?`.
- **Annotations:** write, idempotent. A job without `run_id`.
- **Result:** `{job_id}` or `{page}`.
- **Spec:** [Bundle candidates and registers](../developer/v2/specs/mcp-surface.md#bundle-candidates-and-registers).

### `bundle_upsert`

Record the documents about one subject: each member's role (`canonical`, `complementary`,
`superseded`, `duplicate`) and the relations between them, with quotes as evidence. Opens the bundle
view (`ui://tct/bundle`).

- **Inputs:** `bundle_id?`, `subject?`, `synthesis?`, `members?`, `relations?`, `status?`
  (`proposed`, `validated` or `rejected`), `source?`, `producer?`, `confidence?`, `reason?`, `kb?`.
- **Annotations:** write, idempotent. Opens a view.
- **User:** `validated`, `rejected` or `source: human` ask the user in a form.
- **Result:** `{bundle_id, created, changed, status, relations}`.
- **Spec:** [Bundle tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `bundle_review`

Once the bundles are proposed: open the batch review (`ui://tct/review`), where the user validates
them in one gesture. The list comes surest first.

- **Inputs:** `offset?`, `limit?` (1 to 200; default 50), `kb?`.
- **Annotations:** read-only, idempotent. Opens a view.
- **Result:** `{batch_id, kind, total, rows, options}`.
- **Spec:** [Bundle tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `contradiction_resolve`

Record the user's decision on a contradiction: which unit stays (`winner`) or that both do. Call it
only after the user decided.

- **Inputs:** `id`, `outcome` (`winner` or `both_valid`), `justification`, `winner?`, `kb?`.
- **Annotations:** write, idempotent.
- **User:** always asks the user in a form.
- **Result:** `{id, outcome, winner, changed}`.
- **Spec:** [Bundle tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `kb_export`

Write registers built from the records: decisions log, glossary, actors directory, chronology (the
default), index or manifest. They go to `.tct/notes/registers/`; a file edited by hand is left as it
is. With `folder`, the result is a plan the user must approve. With `refresh`, only the registers written
before are completed: `added` counts the lines each one lacked; an `edited` one, or an `outdated` one in a
folder of the base, is left to the user.

- **Inputs:** `registers?`, `folder?`, `refresh?`, `rationale?`, `kb?`.
- **Annotations:** write, idempotent.
- **Result:** `{files, plan_id}`.
- **Spec:** [Bundle candidates and registers](../developer/v2/specs/mcp-surface.md#bundle-candidates-and-registers).

## Capitalisation

### `capitalise_list`

The documents to value, with what the records say of each: durable knowledge units, decisions in
force, copies, successor, and what the model already proposed.

- **Inputs:** `selection?`, `pending_only?`, `offset?`, `limit?` (default 100), `kb?`.
- **Annotations:** read-only, idempotent.
- **Result:** `{total, rows}`.
- **Spec:** [Capitalisation tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_set`

State what each document is still worth (0 to 1) and one sentence why. The server derives the
disposition: `reference`, `useful`, `contextual` or `no_value`. A document that holds a decision in
force never becomes `no_value`. Nothing moves.

The model asks in this order and stops at the first yes: will it be opened again, or does it prove a
commitment or a decision (keep, about 0.9 or 0.6)? Is its phase over, its result recorded elsewhere,
with details found nowhere else (archive, about 0.35)? Does it hold nothing of its own (trash, about
0.05)?

- **Inputs:** `items`, `model?`, `kb?`.
- **Annotations:** write, idempotent.
- **User:** the user decides in the view that `capitalise_review` opens.
- **Result:** `{written, unchanged, guarded, dropped}`.
- **Spec:** [Capitalisation tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_review`

Once the last batch is recorded: open the review (`ui://tct/review`), where the user decides what
each document is worth. Call it once, then `capitalise_plan`.

- **Inputs:** `offset?`, `limit?` (1 to 200; default 50), `kb?`.
- **Annotations:** read-only, idempotent. Opens a view.
- **Result:** `{batch_id, kind, total, rows, options}`.
- **Spec:** [Capitalisation tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_plan`

Draft the plan of the choices the user validated: archive what is only context, trash what has no
value. Nothing changes: show it with `plan_preview`.

- **Inputs:** `rationale`, `kb?`.
- **Annotations:** write.
- **Result:** `{plan_id, title, state, revision, op_count, remaining, guarded}`.
- **Spec:** [Capitalisation tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

---

## App-only tools (`view_*`)

`view_plan`, `view_taxonomy`, `view_review`, `view_bundle`, `view_subgraph` and `view_dashboard`
serve the MCP App views, not the model. Each takes `(view, id, action?, args?, token?, kb?)` and goes
to the core command `view.act`. Their `visibility` is `["app"]`, and the server leaves them out of
`tools/list` for a client without MCP Apps support. `action` `load` (the default) returns the view's
data and needs no token. Every other action needs the view's bridge token. See
[MCP Apps](../developer/v2/specs/mcp-surface.md#mcp-apps).

## Resources

All resources return JSON for the default base. A client that cannot read them calls `kb_read` (or
`kb_status`, `kb_log`, `doc_get`, `doc_text` and `job_status`). `{doc}` is a document id or a base-relative path.

| URI | Content |
|---|---|
| `tct://kb/status` | Base status, the same as `kb_status`. Subscribable: notified when a job ends or the watcher sees a disk change. |
| `tct://kb/log` | Recent history. |
| `tct://kb/memory` | The base memory (`.tct/memory.md`): `{text, chars}`. |
| `tct://kb/profile` | The profile view: document types, fields to produce, concept types, roles, knowledge unit types, guidance text. |
| `tct://kb/glossary` | Validated concepts and their aliases. |
| `tct://kb/readme` | The identity sheet of the base. |
| `tct://kb/taxonomy` | The latest taxonomy version, with document counts and gaps with the disk. |
| `tct://kb/policy` | The approval mode, the policy in force (else the newest) and the versions. |
| `tct://kb/check` | The health check: one finding per kind. |
| `tct://doc/{doc}` | A document record, the same as `doc_get`. |
| `tct://doc/{doc}/text` | The extracted text, the same as `doc_text` (policy-checked). |
| `tct://concept/{concept}` | A concept; a merged concept answers with the concept it was merged into. |
| `tct://bundle/{bundle_id}` | A bundle. |
| `tct://job/{job_id}` | A job, the same as `job_status`. |
| `ui://tct/plan`, `ui://tct/taxonomy`, `ui://tct/review`, `ui://tct/bundle`, `ui://tct/subgraph`, `ui://tct/dashboard` | The MCP App views. |

Details: [Resources](../developer/v2/specs/mcp-surface.md#resources-tct).

## Prompts

Prompt ids are English and the same in every language. Title, description and text come in English,
French and German. The language is chosen when the server starts: `tct mcp --lang`, else `lang` in
the base's `.tct/kb.toml`, else `language` in the user config, else English. Every prompt takes an
optional `instructions` argument.

| Id | Title (en / fr / de) | Skill |
|---|---|---|
| `discover` | Discover the knowledge base / Découvrir la base / Wissensbasis erkunden | `tct-discover` |
| `ask` | Ask the knowledge base / Interroger la base / Wissensbasis befragen | `tct-dialogue` |
| `taxonomy` | Build a classification plan / Construire un plan de classement / Ablageplan erstellen | `tct-taxonomy` |
| `ventilate` | File new documents / Ventiler les nouveaux fichiers / Neue Dateien einordnen | `tct-ventilate` |
| `bundles` | Group related documents / Constituer des bundles / Dokumente bündeln | `tct-bundles` |
| `capitalise` | Capitalise knowledge / Capitaliser / Wissen sichern | `tct-capitalise` |
| `check` | Health check / Bilan de santé / Gesundheitscheck | `tct-check` |
| `profile` | Prepare a profile / Préparer un profil / Ein Profil vorbereiten | `tct-profile` |

`ask` also takes `question`. Details: [Prompts](../developer/v2/specs/mcp-surface.md#prompts).

## Skills

The skills ship in the package (`telcontar/plugin/skills/`, Agent Skills format). `tct install`
copies them to the runtimes that have a skills folder. A test checks that each skill names only tools
that exist.

| Skill | Journey |
|---|---|
| `tct-analyse-document` | Analyse documents: the fields of the profile, at depth `L2` or `L3`. |
| `tct-discover` | Discover what a base is about from a small sample; write its identity sheet. |
| `tct-dialogue` | Answer a question from the graph and the passages, with sources. |
| `tct-taxonomy` | Build the taxonomy with the user, then propose where each document goes. |
| `tct-ventilate` | File documents into the taxonomy. |
| `tct-bundles` | Gather the documents about one subject; surface versions, copies and contradictions. |
| `tct-capitalise` | Say what each document is still worth, keep its knowledge, set the rest aside. |
| `tct-check` | Health check: duplicates, old versions, contradictions, filing, names. |
| `tct-profile` | Prepare a profile that fits the base; the user saves it in the app. |
| `tct-help` | Say where an action is, in the app or in a terminal. |
