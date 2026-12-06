# Spec — MCP surface

Covers ARCH-02, ARCH-03, ARCH-04, ARCH-06, ARCH-07, INT-05, specification sections 4.2–4.4,
ADR-02–05, ADR-28, ADR-29. Implemented in Phases 31–32, extended by each journey phase.

## Rules for every tool

- Technical and atomic. One verb, one object.
- Declares an **output schema** and returns structured content plus a short text summary.
- Carries **annotations**: `readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint=false`.
- Returns **identifiers and resource links** (`tct://…`), never large blobs inline when a resource
  exists. Lists are paginated (`cursor`, `limit`, default 50, max 500).
- Takes **explicit state ids** (`kb`, `plan_id`, `job_id`, `session_id`): no hidden session state.
- Errors are structured (`code`, `message`, `hint`, optional `data`) with stable codes, listed in
  [Error codes](#error-codes).
- Never deletes; there is no delete, purge or undo tool.

Every tool takes `kb` (base id or root path; optional when the client has a single open base).

## Tool catalogue (target)

| Tool | Role | Annotations | Job | Phase |
|---|---|---|---|---|
| `kb_init` | Create `.tct/`, choose profile | write | — | 31 |
| `kb_scan` | Refresh inventory: new, modified, moved, missing | write, idempotent | yes | 31 |
| `kb_status` | Git-like state, filters by folder / state | read-only | — | 31 |
| `kb_log` | Base history, paginated | read-only | — | 31 |
| `doc_list` | Filtered list: state, level, type, folder, period | read-only | — | 31 |
| `doc_get` | Document record with per-field provenance | read-only | — | 31 |
| `doc_text` | Extracted text by fragment or range; applies egress + sensitivity policy | read-only | — | 31 (whole text), 33 (fragments) |
| `doc_set_metadata` | Write profile-validated fields with source, confidence, evidence | write, idempotent | — | 32 |
| `doc_set_state` | Validate, exclude, mark stale, quarantine marker | write | — | 32 |
| `note_save` | Save a note, synthesis or durable instruction (`.tct/notes/`, `memory.md`) | write | — | 32 |
| `plan_create` | Open an operation plan | write | — | 32 |
| `plan_add_ops` | Add typed ops (see [Safety & policy](safety-policy.md#operations)) | write | — | 32 |
| `plan_preview` | Before/after diff and checks | read-only | — | 32 |
| `plan_apply` | Execute after approval; journal | **destructive** | yes | 32 |
| `job_status`, `job_cancel` | Track long work while the Tasks extension is missing | read-only / write | — | 31 |
| `analyze` | Run local stages on a batch at a depth; return the worklist | write | yes | 33 |
| `search` | Full-text over records, KUs, fragment text (FTS5, BM25) | read-only | — | 33 |
| `graph_query` | Bounded read-only Cypher; returns rows + traversed subgraph | read-only | — | 34 |
| `graph_upsert` | Entities, concepts, events, relations with provenance | write, idempotent | — | 34 |
| `ku_upsert` | Sourced knowledge units | write, idempotent | — | 34 |
| `taxonomy_save` | Save a taxonomy version | write | — | 35 |
| `placement_suggest` | Place documents in the taxonomy: rules, neighbours, classifier | read-only | yes | 35 |
| `policy_propose` | Store a policy proposal for user approval (approval itself is user-only) | write | — | 35 |
| `bundle_candidates` | Candidate groups: duplicates, versions, neighbours | read-only | yes | 36 |
| `bundle_upsert` | Create/update a bundle, member roles, relations | write, idempotent | — | 36 |

26 tools at 2.0 (the specification's "about 25"). `policy_propose` is an addition to the specification's catalogue: the agent may
propose a policy, but approving one is a user action (app, CLI, or an elicitation answered by the
user).

## Resources (`tct://`)

| URI | Content | Phase |
|---|---|---|
| `tct://kb/readme` | identity sheet (Markdown) | 34 |
| `tct://kb/status` | status JSON (same schema as `kb_status`); **subscribable** — notified when the watcher sees disk changes or a job ends | 31 |
| `tct://kb/taxonomy` | current taxonomy (YAML) | 35 |
| `tct://kb/glossary` | validated concepts and aliases | 34 |
| `tct://kb/memory` | working memory (`memory.md`) | 32 |
| `tct://kb/log` | recent history | 31 |
| `tct://kb/policy` | approved policy (YAML) | 35 |
| `tct://doc/{doc_id}` | document record | 31 |
| `tct://doc/{doc_id}/text` | extracted text (policy-checked) | 31 |
| `tct://bundle/{id}`, `tct://concept/{id}`, `tct://plan/{id}`, `tct://job/{id}` | object views | 32–36 |
| `ui://tct/…` | MCP App views (see below) | 35+ |

## Prompts

*Identifiers in English — ADR-29 (accepted 2026-11-28).*

| Id | Title (en / fr / de) | Skill | Phase |
|---|---|---|---|
| `discover` | Discover the knowledge base / Découvrir la base / Wissensbasis erkunden | `tct-discover` | 34 |
| `ask` | Ask the knowledge base / Interroger la base / Wissensbasis befragen | `tct-dialogue` | 34 |
| `taxonomy` | Build a classification plan / Construire un plan de classement / Ablageplan erstellen | `tct-taxonomy` | 35 |
| `ventilate` | File new documents / Ventiler les nouveaux fichiers / Neue Dateien einordnen | `tct-ventilate` | 35 |
| `bundles` | Group related documents / Constituer des bundles / Dokumente bündeln | `tct-bundles` | 36 |
| `capitalise` | Capitalise knowledge / Capitaliser / Wissen sichern | `tct-capitalise` | 36 |
| `check` | Health check / Bilan de santé / Gesundheitscheck | `tct-check` | 32 (duplicates only), 36 (full) |

- The id is stable and unique in every language; title, description and prompt text are
  translated. The language is chosen when the server starts: `kb.toml lang`, else user config,
  else English. The protocol does not negotiate language.
- Each prompt embeds the base sheet and status, then points to its skill. Optional argument:
  free-text instructions.

## Server instructions (INT-05)

Short, always sent, translated. Content: call order (`kb_status` first; scan before analysis;
`plan_preview` before `plan_apply`), invariants (never delete; every file change goes through a
plan; undo is the user's), id usage (pass `plan_id` / `job_id` / `session_id` back), how to read
resources when the client lacks resource support (`doc_get`, `kb_status`), and pointers to skills.
Budget: under 400 tokens.

## Elicitation

Used for: plan approval when no policy covers it, hypothesis confirmation (discovery),
contradiction arbitration, policy approval. Form schemas are flat (the common subset clients
render). URL-mode elicitation points to the local app view for rich reviews. A declined or
cancelled elicitation leaves the plan pending; it never approves.

## Jobs and tasks

- Every long operation runs as a daemon job with a durable `job_id`, progress, cancel, result.
- Each such tool is flagged `task_capable=True` in the core registry. While the SDK lacks the Tasks
  extension, the tool returns `job_id` immediately and the client polls `job_status`; when the SDK
  supports Tasks, the flag switches those tools to native tasks without changing journeys.
- Jobs survive the client (they live in the daemon) and resume after a daemon restart from their
  last checkpoint when the job type declares it resumable (scan, analyze). `kb.rebuild` is a
  synchronous command, not a job.

## Analysis contract

*Accepted — ADR-28 (implemented in Phase 33).*

`analyze(kb, selection, depth)` never calls an LLM. It:

1. runs the local stages configured for the task types involved (tier 0 when installed):
   pre-qualification, classification, entity and PII detection;
2. computes the cost estimate (budget ledger) and refuses above the cap;
3. returns a **worklist**: batches of `{doc_id, fragment_ids, fields_wanted, schema_ref}` sized to
   fit the runtime's context (default 30 k tokens per batch), plus the profile schema as a
   resource link.

The runtime (existing or embedded) reads fragments with `doc_text`, reasons, and writes with
`doc_set_metadata`, `graph_upsert`, `ku_upsert`. The core tracks a worklist's progress, so a
journey resumes where it stopped and the read-once rule holds: an unchanged fragment is never
offered twice for the same `basis`.

## MCP Apps

| View | URI | Phase |
|---|---|---|
| Plan review | `ui://tct/plan` | 35 |
| Taxonomy tree editor | `ui://tct/taxonomy` | 35 |
| Batch review (ventilation, capitalisation) | `ui://tct/review` | 35–36 |
| Bundle comparison | `ui://tct/bundle` | 36 |
| Dashboard / base map | `ui://tct/dashboard` | 37 |
| Subgraph used by an answer | `ui://tct/subgraph` | 37 |

One view code base, two adapters: inside an MCP Apps host it talks through the host bridge
(`@modelcontextprotocol/ext-apps`); in the local app it calls the daemon's HTTP API. A tool that
would show an app also returns a local link (`http://127.0.0.1:<port>/ui/<view>/<id>?t=<token>`).

## Skills

- Agent Skills format (`SKILL.md` + scripts + references), one folder per journey under
  `skills/` in the repository, written once.
- Served through the Skills extension when the SDK and client support it; exported by
  `tct install <runtime>` as files (Claude plugin, opencode skills folder, Hermes, Vibe).
- Scripts call `tct … --json`; they never import telcontar internals.
- Translated: one `SKILL.md` per language is not required; the skill reads the base language and
  answers in it. Prompt texts are the translated surface.

## Fallbacks

| Primitive | When the client lacks it |
|---|---|
| Resources | read tools (`kb_status`, `doc_get`, `doc_text`) return the same data; resource links in results |
| Prompts | the same guidance is in server instructions and skills |
| Elicitation | two-step: `plan_preview`, then `plan_apply` — annotated destructive, so the host asks for confirmation |
| MCP Apps | Markdown rendering in the tool result, plus the local app link |
| Tasks | `job_status` / `job_cancel` polling |
| Skills over MCP | skills installed as files by `tct install` |

## Error codes

*Implemented in Phase 29 (`telcontar.core.errors`).*

Every failure that crosses a facade boundary is a `TctError`. Its wire shape is
`{code, message, hint, data?}`: `hint` says what to do next (it may be empty), and `data` is
present only when the error carries JSON details. `ErrorCode` holds the stable codes:

| Code | Meaning |
|---|---|
| `kb_not_found` | No open base matches the `kb` argument, or none was named and zero or several are open. Also `kb.open`: no base at or above the path, or no known base with that id. |
| `path_outside_base` | Path confinement refuses a path. `data` is `{path, reason}`, see below. |
| `profile_validation` | A value does not satisfy the active profile, or a profile file is invalid or missing (an unknown id, no `.tct/profile.md` for `local`). For a profile file, `data` is `{profile, errors}` and each error is `{pointer, message}`: an RFC 6901 pointer into the header, plus `line` and `column` for a YAML syntax error (at most 50 errors). |
| `plan_not_approved` | A plan was applied before it was approved. |
| `approval_required` | The action needs an approval the caller cannot give. |
| `budget_exceeded` | A model-cost budget would be exceeded. |
| `egress_blocked` | The egress policy refuses to send the content. |
| `job_running` | An exclusive job of that kind already runs on the base (`kb.scan` while a scan runs); `data.job_id` names it. Also `kb.close` and `kb.rebuild` while a job on the base is not final (same `data.job_id`), and a busy `state.db`: another process is using the base's index (no `data`). |
| `not_supported` | Unknown method or job kind, or a capability the runtime lacks. Also `kb.open` on a `state.db` of a newer schema or in a Python whose SQLite has no FTS5, `kb.init` with `portable`, and `kb.rebuild` with scope `graph`. |
| `plan_not_found` | No plan has that id. |
| `job_not_found` | No job has that id. Also a job of a base that is closed or open read-only here, when this process did not start it: the engine's job store reaches only the writable bases that are open. |
| `plan_already_applied` | The plan was applied already. |
| `migration_required` | The directory has `.organizer/` and no `.tct/` (see [Migration from 1.x](migration-1x.md)). Raised by `kb.open` (also from a sub-folder of that directory) and `kb.init`; `data.path` is the 1.x folder and the hint names `tct migrate`. |
| `invalid_argument` | An argument does not validate. For command params, `data.errors` lists `{path, message}` entries. |
| `internal` | An unexpected failure. The message names the exception type; the traceback goes to the log. Also a `state.db` failure that is not a busy file, and a result that does not match its schema. |
| `kb_exists` | A base already exists where one was to be created. Nothing raises it today: `kb.init` is idempotent and reports the existing base (`created: false`). |
| `kb_invalid` | A base file is not valid: `.tct/kb.toml` is not valid TOML, or its `id` is not a ULID, its `schema` not a positive integer, or `name` or `created` not a string. Also a base id that is not a ULID when the local state folder is named, a stored `doc` or `content` record that does not fit its schema (`data` is `{kind, id, errors}`), and a scan that cannot read `.tctignore`. |
| `kb_read_only` | A write was refused because the base is open read-only. Raised by the engine for a command that is not read-only, and by the record store and the history for any write. |
| `path_exists` | A destination is taken (it exists, or a sibling collides with its name), or no free numbered name is left. Nothing is overwritten; `data.path` is the destination. |
| `config_invalid` | `config.toml` is not valid TOML or fails validation. |
| `keyring_unavailable` | The OS credential store cannot be used to read or store a secret. There is no plaintext fallback: the call fails closed. |

- Codes are additive: a code is never renamed or removed. A code can be defined before the
  feature that raises it exists.
- A client that receives a code it does not know keeps it as a plain string
  (`TctError.from_dict`); a wire error with no code becomes `internal`.
- `path_outside_base` carries `data.reason`: `outside` (an absolute path outside the base),
  `dotdot` (a `..` segment), `symlink_escape` (a link or junction leads outside the base),
  `reserved` (a `.tct` component) or `invalid` (an empty path, a NUL character, the base root
  itself, or a Windows-only syntax trap). See
  [Safety & policy](safety-policy.md#ported-primitives-telcontarcoresafety).
- `invalid_argument` is the core's own validation of command params. The MCP SDK's own
  argument-validation errors carry no code (see the G0 amendments).

## Acceptance criteria

1. A contract suite (SDK v2 client, plus an SDK 1.x client for backward compatibility) checks every
   tool's annotations, output schema validity, pagination and error codes.
2. The full duplicate-cleanup journey (Phase 32) passes three ways: elicitation accepted,
   elicitation declined (plan stays pending), no elicitation (two-step).
3. No tool name or description contains "delete", "purge" or "undo" as an action.
4. Server instructions stay under 400 tokens in all three languages.

## G0 amendments (2026-12-05)

- Error codes: add `plan_not_found`, `job_not_found` and `plan_already_applied`, or map them to
  listed codes. Argument validation errors carry no code (POC-2).
- Approval without the form: the acceptance case "no elicitation (two-step)" above becomes "no
  elicitation: the plan stays pending until approved in `tct` or the local app". The model-visible
  `confirm_token` never applies a plan (D-03, ADR-30).
- MCP Apps: Claude Desktop declares `io.modelcontextprotocol/ui` but no elicitation. Protect
  app-only tools with a per-view decision token and the `visibility` hint, not only with the
  client's declared capabilities (D-06).
- Skills are files: the prompt and the server instructions name them, and `tct install` or the
  setup wizard installs them. Claude Code answers "Unknown skill" when the file is missing; the
  model then follows the server instructions.
