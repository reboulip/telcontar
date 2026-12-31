# Spec — Repository (`.tct/`) and local state

Where telcontar keeps what it knows about a base: the `.tct/` folder that travels with the documents, and the
local state that each machine can rebuild.

*References: MEC-01, MEC-02, MEC-06, MEC-13, MEC-15, MEC-18, MEC-20, Q-02, Q-03, Q-04, Q-12, Q-21, ADR-07, ADR-08,
ADR-19, ADR-24 to ADR-26. Code: `telcontar.core.repository`, `telcontar.core.state`.*

## Principles

- The folder stays the reference for the documents. telcontar keeps their memory beside them, as `.git/` does for
  code. Explorer, Office and SharePoint keep working.
- What is **expensive or decided** (analysis results, human validations, taxonomies, policies, journals) is **text
  that travels with the folder**.
- What is **recomputable** (indexes, graph, caches) is **local**, and can be rebuilt.
- The core never writes into a user document. Metadata lives in `.tct/`.

## Layout

```text
<directory>/
├── README.md              base identity sheet, generated then editable (Q-12)
├── .tctignore             exclusions, gitignore syntax (MEC-13)
├── _archive/              documents set aside by capitalisation, under their original folders
└── .tct/                  shared with the directory
    ├── kb.toml            identity, profile, settings of the base
    ├── memory.md          durable instructions and decisions (MEC-15)
    ├── profile.md         optional per-base profile override (see Profiles spec)
    ├── policy/            approval policies, versioned (MEC-21)
    │   └── policy-v<N>.yaml
    ├── taxonomy/          classification plans, versioned (YAML)
    │   └── taxonomy-v<N>.yaml
    ├── records/           records and knowledge units (JSONL shards)
    ├── notes/             notes and syntheses from dialogue (Q-21), Markdown
    │   └── registers/     exported registers, index and manifest (tct export)
    ├── plans/             one plan per file: <plan_id>.json (see Safety spec)
    ├── journal/           base history and undo journal (JSONL)
    ├── bin/               trash: <batch-id>/<original relative path> (MEC-18)
    └── local/             only in portable mode; never shared
```

`.tct/` and the trash are always excluded from scans and indexes, whatever `.tctignore` says.

## `kb.toml` (schema v1)

```toml
schema = 1
id = "01JD…"                 # ULID of the base, set by kb_init, never changes
name = "Projet SIRH"         # display name; defaults to the directory name
created = "2026-12-01T10:00:00Z"
profile = "is_it_project"    # built-in profile id, or "local" for .tct/profile.md
lang = "fr"                  # optional; pins the language for this base (Q-25)
portable = false             # ADR-08; refused on synced/network paths

[budget]                     # MEC-12
cap_tokens = 0               # 0 = no cap
warn_ratio = 0.8

[tct]
created_by = "2.0.0"         # telcontar version that created the base
```

- **Checks.** `id` is a valid ULID, `schema` a positive integer, `name` and `created` strings. A file that fails one
  of these checks, or is not valid TOML, raises `kb_invalid`. The other keys have defaults: `profile` `generic`,
  `portable` `false`, `cap_tokens` 0, `warn_ratio` 0.8.
- **A newer `schema`** is not an error: the base opens read-only and says why.
- **Rewrites** keep comments, key order and unknown keys. `kb.set_lang` writes or removes `lang`; `profile.save` sets
  `profile = "local"`.

Optional keys that the user may add:

| Key | Values | Effect |
|---|---|---|
| `approval_mode` | an approval mode | stricter plan approval for this base, never looser; an unknown value counts as `always`. See [Safety and policy](safety-policy.md#approval) |
| `auto_scan` | `false` | no automatic scan when files change. See [Daemon & CLI](daemon-cli.md#file-watching-mec-17) |
| `[egress] mode` | `local_only` | stricter than the user's setting, never looser. See [Safety and policy](safety-policy.md#egress-dep-03) |
| `[egress] allowlist_dirs` | base-relative folders with `/` | only these folders may be served to a runtime; empty means no restriction |
| `[discovery] sample_ratio` | 0.01 to 1 (default 0.10) | the share of the documents in one discovery round |
| `[discovery] sample_cap` | 1 to 200 (default 30) | the most documents in one round |
| `[trash] remind_days` | days (default 60; 0: never; a smaller number than 30 counts as 30) | the app offers to delete files that have been in the trash for longer. `trash.remind` writes it. See [Safety and policy](safety-policy.md#undo-and-trash) |

A value of another type is ignored.

## `.tctignore`

- Gitignore syntax, with git's own rules (`pathspec`, `GitIgnoreSpec`). The file is `<root>/.tctignore`, UTF-8. A
  missing file means no pattern, and `kb.init` does not create one. On Windows the case is ignored.
- As in git, a file below an ignored folder is ignored, whatever a later pattern says.

Some paths are excluded before any pattern runs, so a line such as `!.tct/` cannot bring them back:

- any component named `.tct`, whatever its case: the repository, the trash and nested bases;
- the root `.tctignore` itself;
- telcontar's data folder, when it sits inside the base;
- the 1.x state: `.organizer`, or a name that starts with `.organizer.migrated-`
  ([Migration](migration-1x.md));
- the root `README.md`, when it holds a line that starts with `<!-- tct:begin`: it is then the
  [identity sheet](#base-identity-sheet-readmemd), not a document. A README without that marker, a symlink or an
  unreadable file is an ordinary document.

## Identifiers

| Id | Form | Meaning |
|---|---|---|
| `kb_id` | ULID | One base. It names the local state folder. |
| `content_id` | `sha256:<hex>` | The bytes of a file. Analysis, fragments and extracted metadata attach to it, so a moved file keeps its analysis. |
| `doc_id` | ULID | The lineage of one document, across moves and edits. An edit keeps the `doc_id` and records the old `content_id` as a previous version. |
| `fragment_id` | `<content_id>#<locator>` | A part of one content (`#slide=12`, `#page=3`, `#section=2.1`). The locators are in [Knowledge model](knowledge-model.md#fragments-mec-19-q-30). |
| `ku_id`, `concept_id`, `bundle_id`, `event_id`, `plan_id`, `job_id`, `session_id` | ULID | Other objects. |

- **No identifier holds a file path** (ADR-19), which keeps the door open for sources that are not files. A record
  stores the location apart: a path relative to the base root, with POSIX separators.
- A ULID is 26 upper-case Crockford base32 characters. `telcontar.core.ids.new_ulid()` is the one source. The ids of
  one process are strictly increasing. Only the upper-case form is valid; `normalize_ulid` corrects typed input.
- A `content_id` has 64 lower-case hex digits.
- Duplicates are several `doc_id`s that share one `content_id`, and so one analysis.
- **At a rescan:** same path, size and mtime means unchanged, without hashing. Otherwise the file is hashed. The same
  hash at a new path, with the old path gone, is a move. A new hash at the same path is a modification.

## Record files

```text
.tct/records/
├── docs/<xx>.jsonl          document records
├── contents/<xx>.jsonl      content records (metadata fields with provenance)
├── fragments/<xx>.jsonl     fragment records
├── ku/<xx>.jsonl            knowledge units
├── graph/concepts.jsonl     concepts (SKOS)
├── graph/entities.jsonl     persons, organisations
├── graph/relations.jsonl    typed relations with properties
├── graph/events.jsonl       events that the documents tell
├── graph/contradictions.jsonl  contradictions between two knowledge units
├── bundles.jsonl            bundles and member roles
├── sheet.jsonl              versions of the base identity sheet, and the README pointer
├── discovery.jsonl          discovery sessions (rounds, hypotheses)
├── placements.jsonl         document → category, with confidence
├── capitalisation.jsonl     what each document is still worth, and the user's choice
└── embeddings/              optional, closed Parquet files only (ADR-08)
```

`<xx>` is the first two hex digits of `sha256(shard_key)`, so 256 files at most. The key is the record id; a fragment
follows its content id. A few hundred files of medium size suit sync clients, antivirus and NTFS better than thousands
of tiny ones, or one huge one.

**Line format:** one JSON object per line, UTF-8, `\n`:

```json
{"v": 1, "op": "upsert", "kind": "content", "id": "sha256:…", "at": "2026-12-01T10:00:00.000Z",
 "by": "tct/2.0.0", "data": { … full current state of the object … }}
```

- The keys are written in this order, compact. The id is in the envelope only, not in `data`.
- `op` is `upsert` or `tombstone` (a logical removal, without `data`). No record operation deletes a file.
- **The last write wins** per `(kind, id)`, in file order. An `upsert` equal to the current state writes nothing, so a
  rescan of an unchanged base appends no line.
- **Timestamps** are UTC, ISO 8601, in milliseconds, with `Z` (`telcontar.core.clock`). The parser also takes seconds
  and offsets, and refuses a timestamp without a time zone.

**Writes and repairs**

- **Append.** One `write()` for a batch of complete lines, then a flush. `sync()` fsyncs at each checkpoint of a job
  and at the end.
- **Compaction** rewrites a file with one line per id: temporary file, `fsync`, atomic replace. It runs when a file has
  at least 64 lines and more than twice as many lines as ids. Tombstones stay, so an old copy that a sync client brings
  back cannot revive a record. Only the holder of `writer.lock` compacts.
- **Damaged lines** are skipped when reading, and reported at open. A writable open first copies the file to
  `.tct/bin/<ULID>/`, then rewrites it from its valid lines.
- **Newer format.** A line with a higher `v` is skipped. Its file is never compacted, repaired or merged, and the base
  opens read-only.
- **Sync conflict copies** (`docs/3f (conflicted copy).jsonl`, `docs/3f-PC-NAME.jsonl`) are found at open. A writable
  open merges them per `(kind, id)`: the highest `at` wins; on a tie the canonical file wins. The copies then go to
  `.tct/bin/<ULID>/`, so nothing disappears silently. A read-only open only reports them.

**Fields of the records.** Provenance and levels are in [Document state](document-state.md); graph objects, knowledge
units and contradictions in [Knowledge model](knowledge-model.md); sheets and discovery sessions
[below](#base-identity-sheet-readmemd); placements under [Taxonomy](#taxonomy). The other two:

- **`capitalisation`**, one per document (its id is the `doc_id`): `{value, disposition (reference, useful, contextual
  or no_value), justification, guard (in_force_decision or null), model, content_id, status (proposed or validated), by,
  at}`. A record counts only while the document has that `content_id`. A model's proposal never replaces a `validated`
  record of the current content.
- **`bundle`**, one per bundle (a ULID): `{subject, synthesis, members [{doc, role, why, rank, content_id?}], status,
  status_by, source, producer, confidence, at}`. A validation stores on each member the `content_id` that the document
  had then; bundles validated before Phase 38 have none. Relations and contradictions between members are ordinary
  records: the bundle copies neither.

## Taxonomy

One version is one file, `.tct/taxonomy/taxonomy-v<N>.yaml`. *Code: `telcontar.core.taxonomy`,
`telcontar.core.placements`.*

```yaml
schema: 1
version: 2
status: draft            # draft, validated or applied
based_on: 1
physical: true           # false: categories without folders
root: ''                 # base-relative folder that holds the tree
conventions: { naming: "{date:%Y-%m-%d} {type} - {title}", max_depth: 3, notes: '' }
categories:
  - id: steering         # stable slug
    name: Pilotage
    definition: Plans, committees, reporting and decisions.
    match: { types: [steering_minutes] }
    status: proposed     # proposed or validated
```

The header also has `profile`, `template`, `created_at`, `created_by`, `updated_at`, `updated_by`, `validated_at`,
`validated_by` and `applied_by` (plan ids). A category also takes:

| Key | Meaning |
|---|---|
| `folder` | the folder name (the `name` if absent) |
| `parent` | a category id |
| `why` | the reason, at most 500 characters; `definition` says what the category receives |
| `unless` | at most 20 exceptions `{when, to, match}`: the case in words, the category they go to (or none), the rule that finds them |
| `match` | one rule, or a list of alternatives |
| `include`, `exclude` | at most 20 each |
| `examples` | at most 10 document ids |
| `estimated_count` | a number of documents |

- **A rule** has `folders`, `names`, `extensions` and `types`: globs that ignore the case, AND across keys, OR within
  one. A name pattern without a wildcard matches a name that contains it.
- **Validation.** 1 to 500 categories with unique ids; parents exist and form no cycle; depth at most `max_depth` (1 to
  6, default 3); folder names valid on every OS, not `.tct`, unique among siblings; `root` inside the base. The
  placeholders of `conventions.naming` are checked: `{field}`, with a format only on `{date:…}` (`%Y`, `%m`, `%d`), and
  no `/` or `\`.
- **Status.** A draft is rewritten in place. A change of a validated or applied version makes the next one. Only a
  person validates. A plan that carries this version and does at least one operation marks it `applied`. A status never
  goes back.
- **Files.** A new version is written with a move that cannot overwrite; if the number is taken, the next one is used.
  The YAML limits are those of profiles (at most 1 MiB, no anchors or aliases). A file that does not validate, or whose
  version does not match its name, is skipped and reported, never repaired. A file with another name, such as a sync
  conflict copy, is ignored.
- A plan files into an existing folder whose name differs only in case, with that spelling.

**Placements.** One `placement` record per document (its id is the `doc_id`); the last write wins: `{category,
confidence, stage (rules, neighbours, classifier, llm or human), producer, status (proposed, validated or applied),
evidence, taxonomy_version, by, at}`.

- Without a person, a write never replaces a validated or applied placement, and never takes the stage `human`.
- A model's answer is `llm` and `proposed`. The user's is `human`, `validated`, confidence 1.0.
- The `set_category` of a plan writes `applied` and the `plan_id`. It keeps the earlier fields, or drops them when the
  category changes. A plan made by `placement.plan` copies the confidence, stage and producer of its run, except over
  the user's own choice of the same category.
- A record with no `status` counts as `applied`.

## Approval policy

One version is one file, `.tct/policy/policy-v<N>.yaml`. The behaviour is in
[Safety and policy](safety-policy.md#policy-mec-21).

```yaml
schema: 1
version: 3
status: approved          # proposed, approved, superseded or revoked
rationale: Duplicates and sure placements only.
proposed_by: mcp:claude-code
approved_by: cli
structure: { taxonomy_version: 2 }                  # optional when there is a naming
naming: { pattern: "{date:%Y-%m-%d} {type} - {title}", max_length: 120, lang: fr }   # optional; lang is set by policy.propose
trash_criteria: [exact_duplicate_non_canonical, empty_file]
quarantine_criteria: [failed_extraction]
archive_criteria: []
thresholds: { placement_min_confidence: 0.9, rename_min_confidence: 0.8 }
control_sample: 0.05
```

| Key | Values |
|---|---|
| `trash_criteria` | `exact_duplicate_non_canonical`, `empty_file`, `temp_office_file`, `system_file` |
| `quarantine_criteria` | `failed_extraction`, `conflicting_type` |
| `archive_criteria` | `superseded_after_capitalisation` |
| `thresholds` | 0.5 to 1 (defaults 0.9 and 0.8) |
| `control_sample` | 0 to 1 (default 0.05) |

- An empty list makes no operation of that kind automatic. The header also has `proposed_at`, `approved_at` and
  `revoked_at`.
- The digest is a SHA-256 of the rules only (`structure` to `control_sample`), not of the header.
- The limits and the handling of unreadable files are those of the [Taxonomy](#taxonomy).

## Journal

```text
.tct/journal/
├── history-YYYY-MM.jsonl     what was done to the base (tct log, tct://kb/log)
└── undo/<plan_id>.jsonl      what is needed to revert each operation of a plan
```

What the documents tell is not here: those are Event nodes in the graph ([Knowledge model](knowledge-model.md)).

**Undo journal.** One line per step: `{v, at, seq, step, op, ...}`, with `step` `begin`, `done`, `skipped`, `failed`,
`reverted` or `revert_skipped`. Each `begin` and each step of an undo is `fsync`ed, the other lines with the next one; a torn last line is skipped. See
[Safety and policy](safety-policy.md#plan-lifecycle).

**History.** One file per UTC month (*code: `telcontar.core.repository.history`*). One JSON object per line:

```json
{"v":1,"id":"<ULID>","at":"<UTC ISO, ms>","by":"tct/<version>","actor":"cli","kind":"scan","data":{…},"summary":"…"}
```

`actor` says who asked (`cli`, `app`, `mcp:<client>`, `daemon`, `in-process`, `system`). `summary` is one line for a
person. The kinds:

| Area | Kinds |
|---|---|
| Base | `init`, `scan`, `repair`, `migration`, `archived_1x`, `profile.saved` |
| Documents and notes | `doc.metadata`, `doc.state`, `note.saved`, `memory.added`, `registers.exported` |
| Analysis and discovery | `analysis.started`, `analysis.done`, `discovery.round`, `discovery.closed`, `sheet.updated`, `readme.written` |
| Knowledge | `graph.upsert`, `graph.merge`, `ku.upsert`, `contradiction.resolved`, `bundle.upsert` |
| Taxonomy, placement, policy | `taxonomy.saved`, `taxonomy.validated`, `taxonomy.applied`, `placement.suggested`, `placement.calibrated`, `policy.proposed`, `policy.approved`, `policy.revoked` |
| Plans and trash | `plan.approved`, `plan.amended`, `plan.rejected`, `plan.applied`, `plan.undone`, `trash.restored`, `trash.purged` |

A kind matches `^[a-z][a-z0-9_.]*$`. Unknown kinds are accepted and read back unchanged.

- **`scan`** is appended once per `scan_id`, even after a crash. Its `data` is `scan_id`, `job_id`, `status`
  (`completed`), `started`, `finished`, `counts`, `hashed` (`{files, bytes}`) and `records`. The newest one gives the
  latest completed scan, which the [file axis](document-state.md#file-axis) needs.
- **`repair`** says what a writable open repaired or merged: `truncated`, `corrupt`, `merged`, `unmerged`, `newer`,
  `history_merged` and `history_unmerged`.
- **Append.** One `write()`, a flush and an `fsync` per event. History is never rewritten, compacted or repaired.
- **Reading** never writes. It skips lines that do not parse, or have a newer format. Events are ordered by `(at, id)`;
  between colleagues the order is only as good as their clocks.
- **Sync conflict copies** of a month file are read together with the canonical file, by event id. A writable open
  appends the missing events and moves the copy to `.tct/bin/<ULID>/` (`reason` `sync-conflict`).

**Query** (`kb.log`), the newest first by default:

| Parameter | Meaning |
|---|---|
| `since` | a date (from midnight UTC) or a date-time with a time zone, both inclusive; or an event id, itself excluded |
| `until` | a date (that whole day) or a date-time with a time zone, inclusive |
| `kinds` | keep only these; empty keeps all |
| `limit` | 1 to 500, default 50 |
| `cursor` | the `next_cursor` of the page before, with the same filters |
| `order` | `desc` (default) or `asc` |

An unknown event id or a malformed kind is `invalid_argument`.

## Trash (`.tct/bin/`)

A batch is a folder `.tct/bin/<batch>/` that keeps the original relative paths, with a `manifest.json`. The rules of
trash, restore and purge are in [Safety and policy](safety-policy.md#undo-and-trash).

| Batch | Name | `reason` |
|---|---|---|
| a plan's `trash` operations | the plan id | `plan` |
| the plan of the 1.x `_quarantine/` | `migrated-1x` | `plan` |
| what an undo sets aside | a new ULID | `undo` |
| a copy of a damaged record file, or a merged conflict copy | a new ULID | `repair` or `sync-conflict` |

- The manifest is `{plan_id, at, reason, entries}`. An entry is `{original, stored, content_id, why}`, and for a plan
  also `doc_id` and `doc_paths`.
- A name already taken gets a numbered suffix: nothing in the trash is overwritten.
- The user's purge of the trash is the only deletion of documents in the product. A move to another volume raises `not_supported`, because it would
  need a deletion.

## Notes and memory (`.tct/notes/`, `.tct/memory.md`)

`note.save {kind, text, name?}` (the MCP tool `note_save`) writes both. They are plain Markdown files that a colleague can
edit by hand, not records.

- **`note`** creates a **new** file `.tct/notes/<name>.md`, at most 256 KiB. The name has letters, digits, spaces, dots,
  dashes and underscores, starts with a letter or a digit, and has at most 100 characters: no folder, no `..`, no dot or
  space at the end. The default is `note-<date>`. A taken name gets a number.
- **`memory`** appends to `.tct/memory.md`: `## <date> · <actor>`, then the text (at most 4,000 characters). The file has
  at most 256 KiB; a full one raises `invalid_argument` and asks the user to tidy it. No command rewrites or removes an
  entry.
- `kb.memory` and the resource `tct://kb/memory` read it.

## Derived registers (`.tct/notes/registers/`)

`kb.export` writes `decisions.md`, `glossary.md`, `actors.md`, `chronology.md`, `INDEX.md` and `manifest.json` (`{v: 1,
kb, scan, documents}`), when asked, or when `tct ventilate` completes the ones already there. *Code: `telcontar.core.registers`.*

- **Same base, same bytes.** The content comes only from the records and the latest scan. The headings are in the base's
  language, else the user's, else `en`.
- **Untrusted text** is kept on one line and cut. In a table it cannot break a cell, make a link or open a tag; in
  `INDEX.md` it sits in a fenced block. `manifest.json` holds the raw field values.
- **Never over a hand edit.** A file is replaced only if its hash is one that a `registers.exported` event recorded for
  that path. Otherwise the outcome is `edited`, and the file stays.
- The search index does not read this folder.
- **Into a folder of the base,** the files go by a plan, with the same rule. See
  [MCP surface](mcp-surface.md#bundle-candidates-and-registers).

## Local state

```text
<user data dir>/telcontar/            %LOCALAPPDATA%\telcontar\ · ~/.local/share/telcontar/
├── kbs/<kb_id>/
│   ├── state.db                      SQLite: jobs, inventory, projection of the records, FTS5
│   ├── graph/<engine>/               graph engine files (relate or ladybug)
│   ├── graph/<engine>.json           stamps that say whether that graph is fresh
│   ├── cache/text/<xx>/<hex>.txt     extracted text, with its sidecars
│   ├── bundles/bc-<job_id>.json      bundle candidate runs
│   ├── kb.json                       last known root path(s) of the base, last open time
│   ├── policy.json                   the policy approved on this machine
│   ├── calibration.json              measured stage thresholds, per taxonomy version
│   ├── check.json                    what the app's last health check found (`kb.check_new`)
│   └── writer.lock                   single-writer lock of the base
├── models/<repo>/<rev[:12]>/         local inference weights (`/` of the repo is `--`)
├── daemon/                           pid, socket name, logs
└── config.toml                       user settings
```

- **Root.** `TCT_HOME`, else `platformdirs.user_data_path("telcontar", appauthor=False, roaming=False)`.
  `telcontar.core.home` is the only code that reads either. Tests must set `TCT_HOME`.
- **An id from `kb.toml` is untrusted**, because a colleague can edit it. `kb_dir(kb_id)` accepts only a ULID, else
  `kb_invalid`.
- Reading creates nothing. `ensure_private_dir` creates a `0700` folder, and on POSIX refuses a symlink or a folder of
  another user.
- **`kb.json`** is `{kb_id, roots, last_open}`, the latest root first. A base id given to `kb.open` uses the first root
  that still holds `.tct/kb.toml`, else `kb_not_found`.
- **`writer.lock`** is an advisory lock that the OS releases when the holder dies. A second opener gets a read-only
  handle. It is in the local state, not in the shared folder.
- **What a rebuild cannot give back.** `tct rebuild` makes everything again from `.tct/`, without model cost, except: the
  local-only tables of `state.db`; `policy.json` (approve the policy again); `calibration.json` (calibrate again); and
  the candidate runs in `bundles/`, which are never pruned.
- **Portable mode** (the local state in `.tct/local/`) is not available: `kb.init` with `portable` raises
  `not_supported`. It must be refused on a synced or network path (OneDrive, SharePoint, Dropbox, UNC).

### Text cache and sidecars

The extracted text of a content is `cache/text/<hex[:2]>/<hex>.txt`, where `<hex>` is the digest without `sha256:` (a `:`
is illegal in a Windows file name). It is written atomically, in valid UTF-8 with `\n`, and never pruned.

- The file is hashed again before its text is cached, so a file that changed since the scan does not poison the cache.
- An empty text (a scan, an image) is cached: it is not a failure. A permanent failure (`encrypted`, `corrupt`,
  `too_large`, `suspicious_archive`, `unsupported`) sets the `failed` marker of the content; `timeout` sets none.

| Sidecar | Holds |
|---|---|
| `<hex>.fragments.json` | `{v, fragmenter, chars, fragments}`; per fragment `locator`, `units`, `start`, `end`, `text_hash`, `chars`, `tokens` |
| `<hex>.pii.json` | `{producer, spans [[start, end, "person", score]]}`, offsets into the whole text |

- The fragment sidecar is read only when `fragmenter` is the current one (`tct-fragment@1`) and `chars` matches the text;
  otherwise the text is cut again. Raising the version of the fragmenter redoes every sidecar and `fragment` record.
- The entity stage of `kb.analyze` writes the PII sidecar from the whole text. A missing file means "no spans known", so
  a `person` rule fails closed ([Safety and policy](safety-policy.md#sensitivity-policy-mec-16-q-26)).

### `config.toml`

A missing file gives the defaults, and a read never creates it. A running engine reads it again when it changes; the
`[daemon]` keys are read once, at start. A file that is not valid raises `config_invalid`. Other keys and tables are kept.

| Table | Keys | Page |
|---|---|---|
| top level | `schema`, `language` (`en`, `fr`, `de`) | [Configuration](../../../getting-started/configuration.md) |
| `[daemon]` | `idle_timeout`, `watch`, `watch_debounce` | [Daemon & CLI](daemon-cli.md#daemon-lifecycle) |
| `[approval]` | `mode` (default `policy`) | [Safety and policy](safety-policy.md#approval) |
| `[egress]` | `mode` (`allowed` default, `local_only`), `local_runtimes` (`mcp:<client>` names) | [Safety and policy](safety-policy.md#egress-dep-03) |
| `[sensitivity]` | `enabled` (default `false`), `default`, `labels`, `pii` | [Safety and policy](safety-policy.md#sensitivity-policy-mec-16-q-26) |
| `[routing]`, `[models]` | one key per task (`local` or `runtime`); `mirror` | [Local inference](local-inference.md) |
| `[graph]` | `engine` (`relate` default, `ladybug`) | [Knowledge model](knowledge-model.md#graph-engine-and-access-layer-mec-08-adr-09) |
| `[runtime]` | `provider`, `reasoning_effort` | [App & embedded runtime](app-runtime.md#embedded-runtime-adr-05-adr-15) |
| `[providers.<id>]` | `base_url`, `model`, `api`, `api_version`, `price_input_per_m`, `price_output_per_m` | same page |

A provider key is never in the file: it is in the OS keyring.

### `state.db`

A SQLite file in WAL mode, in the local state, never in the shared folder (ADR-07).

**Schema.** Versioned migrations; the version is `PRAGMA user_version` (11 today, so 2.0.x refuses this index). A later change appends a script and never
edits an old one. A newer version than the code knows, or a Python whose `sqlite3` has no FTS5, makes `kb.open` fail with
`not_supported`. Moving `state.db` aside lets the base open and rebuild its index.

**Projection tables** can be rebuilt from `.tct/records/`: `documents`, `doc_versions`, `contents`, `fields` and
`fragments`, with `meta` and `record_shards`. They hold the raw inputs of the file axis, never a computed `state` or
`duplicate`.

**Local-only tables** are lost when the file is set aside:

| Table | Holds |
|---|---|
| `jobs` | the durable jobs |
| `scan_work` | the running scan, cleared when it ends |
| `fingerprints`, `fp_untrusted` | the hash cache; the racy paths to hash again |
| `egress` | one row per fragment that `doc.text` served or refused to an actor that is not local: `at`, `actor`, `destination`, `doc_id`, `content_id`, `fragment_id`, `chars`, `decision`, `reason` |
| `ledger` | tokens and price per analysis operation, for reports only |
| `worklist`, `worklist_item` | the analysis and placement worklists, and the state of each item (`pending`, `offered`, `read`, `done`, `skipped`, `gone`) |
| `offer` | the [read-once record](document-state.md#analysis-worklists-and-the-read-once-rule): `doc_id`, `depth`, `text_hash`, `count`, `at` |
| `placement_run`, `placement_item` | the placement runs, and the answer for each document |

After the file is set aside, the next scan hashes every file again, and the file-axis states stay the same
([ADR-31](../decisions.md#adr-31-file-axis-state-semantics)).

**Catch-up and rebuild**

- `record_shards` stores the stamp (size, mtime) of each record file when it was last replayed. At every open, a file
  whose stamp differs is replayed in full, in one transaction. `ignored` is computed again for every document, because
  `.tctignore` can change without a record write.
- After telcontar writes the fragments or the `failed` marker of one content, it replays that one record file
  (`StateDB.catch_up_file`), not the base. The result must equal a rebuild (`tests/core/test_index_follows_changes.py`).
- A missing `state.db` means that every file changed: the same code serves the open, the crash recovery and the rebuild.
- `kb.rebuild` clears the projection and replays every file in place. It keeps the local-only tables. Deleting `state.db`
  or rebuilding it gives an identical projection.
- A file that SQLite reports as corrupt is renamed `state.db.corrupt-<UTC stamp>`, with its `-wal` and `-shm`, and a fresh
  one is built. Nothing is deleted.
- A busy database becomes `job_running` ("another telcontar process is using this base's index"); any other SQLite failure
  becomes `internal`. There is one connection behind one lock, so a long rebuild blocks the other calls.

**Jobs.** `kb.open` attaches the job store of a writable base, and marks the jobs that a crash left `queued` or `running`
as `interrupted`. `kb.close` detaches it. A read-only base is not attached: its jobs belong to the process that holds the
writer lock. With the in-memory store of the tests, jobs are not durable.

**Search index.** `search_fts` (FTS5, `unicode61`, diacritics removed) has one row per indexed text:

| `kind` | `ref` | `locator` | Refreshed |
|---|---|---|---|
| `content` | content id | the field name | with the content records |
| `fragment` | content id | the fragment locator | by the scan, and when its fragments change |
| `note` | path of `memory.md` or `notes/*.md` | size and mtime | at each search, when the file changed; symlinks and files over 256 KiB are skipped |
| `ku` | content id of the source | the unit id | at each search of a writable base, when the record files changed |
| `concept`, `entity` | node id | – | the same |

- Rejected units and nodes, and merged nodes, are left out.
- **The scan indexes every text,** after the pre-qualification, without a model: 50 s for the 2,069 files of `sirh` M (2
  cores), then only new or changed contents. It skips a file that is only in the cloud, unless the scan had to download
  it. A scanned page has no text until an analysis or `doc.text` reads it. A base scanned by an older version gets its
  index at its next scan.
- `kb.rebuild` refills the whole index. The first search refills it too when the state was rebuilt from the records (a new
  machine). When the scans kept the index whole, the search skips that refill, which took minutes on a base of 2,000
  documents.
- `search_row` keeps the row number of each `content`, `fragment` and `note` row. To index a content or a note again,
  telcontar deletes its rows by number and does not scan the index; looking for a changed note reads only the note rows.

The rules of the search itself are in [Safety and policy](safety-policy.md#search).

## Creating and opening a base

**`kb.init`** writes only inside `<root>/.tct/`: `kb.toml` and the first history event. On Windows it hides `.tct` (best
effort). It creates no `.tctignore` and no `README.md`.

- It is idempotent: with an existing `.tct/kb.toml` it reports that base (`created: false`) and rewrites nothing.
- The folder must exist. The profile must be a built-in id.
- It refuses with `invalid_argument` a drive or filesystem root, the user's home folder, and telcontar's own data folder
  or any folder inside it.
- A folder that holds `.organizer/` and no `.tct/kb.toml` raises `migration_required`.

**`kb.open`** takes a folder or a base id. A folder is resolved upwards to the nearest one that holds `.tct/kb.toml`, like
git. Without one it raises `kb_not_found`, or `migration_required` inside a 1.x folder. Opening an open base returns the
same handle.

- **Read-only**, with a `read_only_reason`, when `kb.toml` has a newer `schema`, a record file has lines of a newer format,
  or another process holds `writer.lock`.
- **A writable open** repairs the record files, merges the conflict copies, catches up `state.db` and attaches the jobs, in
  this order.

**`kb.close`** refuses with `job_running` while a job of the base is not final. Otherwise it fsyncs the records, closes the
graph and `state.db`, and releases the lock.

The parameters and results of these commands, of `kb.scan` and of `kb.rebuild` are in
[Daemon & CLI](daemon-cli.md#bases-and-history).

## Base identity sheet (`README.md`)

The sheet says what the base is about. It is generated at the root of the folder, then the user may edit it (Q-12).

```markdown
<!-- tct:begin generated — edits inside this block are read back as confirmations -->
…
<!-- tct:end -->
```

The text outside the markers is never touched. An edit inside is read back and marked `confirmed`, source `human`.

*Code: `telcontar.core.identity` (model and rendering), `telcontar.core.sheet` (records and README rules).*

- **Sections**, in order: `purpose`, `where_to_find`, `reference_documents`, `naming`, `careful`, `key_concepts`,
  `main_actors`, then the older `theme_domain`, `audience`, `scope`, `organisation`, `profile`, which are still read
  and shown but no longer asked for ([ADR-48](../decisions.md#adr-48-the-identity-sheet-is-for-its-readers)). Each is
  `{name, text, status, source, producer, at, comment}`, with the status `hypothesis` or `confirmed`; `comment` is what
  the user asked to write again, and is never in the README. A text that contains `tct:begin`, `tct:end` or
  `tct:section` is refused.
- **Block.** A section with no text is left out. Each other one has an anchor `<!-- tct:section NAME -->`, or
  `<!-- tct:section NAME unconfirmed -->` for a hypothesis. The `_(hypothesis)_` line that telcontar 2.3 and older
  wrote under the anchor is never read as an edit.
- **Records.** A version of the sheet is the record `v<N>` of `sheet.jsonl`: `{version, sections, session_id, at}`. The
  record `readme` is a pointer `{rendered_version, created, at}`: the version that the file shows, and whether the base
  ever made the file. Saving the same sections makes no new version.
- **Discovery sessions** are in `discovery.jsonl`, one record per session: `{status (open or closed), created, rounds
  [{n, picks [{doc_id, path, zone, reason, detail, state (picked, read or skipped)}], digest_at_start, at}], hypotheses
  [{id, about, statement, status (hypothesis, refuted or confirmed), confidence, evidence, source, producer, round, at}],
  closed {by, reason, at}}`. A statement has at most 500 characters, and at most 10 pieces of evidence. The journey is in
  [MCP surface](mcp-surface.md#discovery-tools).

### When the README is written

Writing the block needs no plan: the markers are the user's standing consent. The write is atomic, from a temporary file in
`.tct/tmp`.

| Outcome | When |
|---|---|
| `created` | no README existed; the base makes one once, never over an existing file |
| `updated`, `unchanged` | the block was written, or already right |
| `no_markers` | the README has no markers: never touched |
| `damaged` | a marker is doubled, missing or out of order: not touched |
| `missing` | the user deleted the README: not made again. An empty file that holds the two marker lines brings it back |
| `unreadable` | a symlink, or a file that is not UTF-8 |
| `edited` | the user saved the file meanwhile: nothing is written |
| `busy` | the file is locked: the sheet is saved, and the README follows at the next save |
| `none` | there is no sheet yet |

`kb.status` gives the state of the file as `readme` (`none`, `current`, `edited`, `no_markers`, `damaged`, `missing` or
`unreadable`). `tct status` prints a `README:` line for the last four.

### Reading an edit back

- The file is compared with the version that the pointer names, never with the latest saved one. The pointer moves only
  after the README was written, so a crash in between is never read as a person's edit.
- A section that the user edited becomes `confirmed`, source `human`, producer `user`, in a new version.
- A section whose anchor is missing is unchanged. A damaged block (a doubled or unknown anchor, a reserved string) is not
  read at all: telcontar never guesses.
- A model never overwrites a section that is `confirmed` or `human`: the item is listed in `dropped`.

## Source interface

The core reaches the files of a base through a `Source`, not through the file system directly (`telcontar.core.source`,
ADR-19). It has `root`, `walk(ignored)`, `open(rel)` and `stat(rel)`. `FileSystemSource` is the only implementation.

- Paths are relative to the root, POSIX, **exactly as the OS returns them**. `open` and `stat` try the given spelling, then
  its NFC and NFD forms. They confine the path, because it comes from a record (`path_outside_base`).
- `walk` returns `items` (`rel`, `size`, `mtime_ns`, `offline`), `skipped`, `sub_bases` and `dirs`, each sorted. It never
  hashes a file and never follows a link. It does not enter `.tct` or an ignored folder.
- `offline` is true for a file that is only in the cloud (Windows file attributes); always false on POSIX.

| `skipped` | Meaning |
|---|---|
| `link` | a symlink or a junction |
| `sub_base` | a folder with its own `.tct/kb.toml`, also listed in `sub_bases` |
| `unreadable` | the OS refused the read |
| `undecodable` | a name that is not valid UTF-8 |
| `special` | a socket or a device |

## Kept for later

- **Nested bases (MEC-20).** A scan stops at a folder that holds its own `.tct/`, and reports it. Nothing more in 2.0.
- **Remote sources.** The `Source` interface leaves room for a fingerprint per version and for declared write capabilities.
