# Spec — Repository (`.tct/`) and local state

Covers MEC-01, MEC-02, MEC-06 (storage side), MEC-13, MEC-18, MEC-20 (constraint only), Q-02,
Q-03, Q-04, Q-12, Q-21, ADR-07, ADR-08, ADR-24–26. Implemented in Phases 29–30.

## Principles

- The directory stays the reference for documents; telcontar keeps their memory beside them, like
  `.git/` beside code. Explorer, Office and SharePoint keep working.
- What is **expensive or decided** (analysis results, human validations, taxonomies, policy,
  journal) is **text that travels with the directory**. What is **recomputable** (indexes, graph,
  caches) is **local** and rebuildable.
- The core never writes into a user document. Metadata lives in `.tct/`. (An explicit export to
  Office/XMP properties or SharePoint columns may come later as an approved plan operation.)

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

Unknown keys are preserved on rewrite. A newer `schema` than the running telcontar supports opens
the base read-only with an explicit message.

*Implemented in Phase 29 (`telcontar.core.repository.kbtoml`).*

- The example above is only an example. `kb.init` writes the keys in that order, with the `[budget]`
  and `[tct]` tables, and the profile `generic` unless the caller names another. `lang` is written
  only when it is set. `created_by` is the telcontar version; `created` follows the timestamp rule
  under [Record files](#record-files).
- Reading checks that `id` is a valid ULID, `schema` a positive integer, and `name` and `created`
  strings. A file that is not valid TOML, or that fails one of these checks, raises `kb_invalid`.
  The other keys have defaults: `profile` `generic`, `portable` `false`, `budget.cap_tokens` `0`,
  `budget.warn_ratio` `0.8`; a `lang` that is not a string is ignored.
- `update_kb_toml(path, changes)` rewrites top-level keys and keeps comments, order and unknown keys;
  a value of `None` removes the key. Since Phase 37 (AL2b) two user commands write `kb.toml` with it:
  `kb.set_lang` writes or removes `lang`, and `profile.save` sets `profile = "local"` when the base
  held a built-in id (see [Daemon and CLI](daemon-cli.md) and [Profiles](profiles.md)).
- `approval_mode` (optional top-level string; Phase 32) asks for a stricter plan approval mode for
  this base: it can never lower the mode set in the user's `config.toml`, and an unknown value
  counts as `always`. A value that is not a string is ignored. See
  [Safety and policy](safety-policy.md#approval).
- The `[egress]` table (optional; Phase 33) restricts what `doc.text` may serve to a runtime for
  this base: `mode` (a string; `local_only` makes egress stricter than the user's setting, never
  looser) and `allowlist_dirs` (a list of base-relative folders with `/` separators; empty or
  absent means no restriction). A value of another type is ignored. Read into
  `KbSettings.egress_mode` and `KbSettings.allowlist_dirs`. See
  [Safety and policy](safety-policy.md#egress-dep-03).
- The `[discovery]` table (optional; Phase 34) sets the size of a discovery round: `sample_ratio`
  (the share of the documents, default 0.10, clamped to 0.01 to 1) and `sample_cap` (the most
  documents in one round, default 30, clamped to 1 to 200). Read into `KbSettings.discovery_ratio`
  and `KbSettings.discovery_cap`. See [Base identity sheet](#base-identity-sheet-readmemd).
- `update_kb_toml(path, changes)` rewrites top-level keys through `tomlkit`, atomically: comments,
  key order and unknown keys survive.
- A newer `schema` is not an error when reading. The base opens read-only and says why (see
  [Creating and opening a base](#creating-and-opening-a-base)).

## `.tctignore`

*Implemented in Phase 29 (`telcontar.core.repository.ignore`).*

- Gitignore syntax, matched by `pathspec`'s `GitIgnoreSpec`, which follows git's own rules,
  re-inclusion edge cases included. The file is `<root>/.tctignore`, UTF-8 (a BOM is accepted); a
  missing file means no pattern. The matcher is loaded afresh for every scan and never cached. On
  Windows, patterns and paths compare case-insensitively.
- Four exclusions are made in code, before any pattern runs, so a line such as `!.tct/` cannot
  bring them back: any component named `.tct` (in any letter case; this covers the repository, the
  trash and nested bases), the root `.tctignore` file itself, telcontar's data folder when it
  sits inside the base, and the 1.x state folder, any component named `.organizer` or starting with
  `.organizer.migrated-` (the renamed copy once [migrated](migration-1x.md#implementation-phase-30)).
- A folder-only pattern (`/folder/`) matches a directory, because the matcher adds a trailing slash
  to a directory before it matches. As in git, a file below an ignored folder is ignored, whatever a
  later pattern says.
- Since Phase 34 the root `README.md` (any letter case) is also excluded when it holds a line that
  starts with `<!-- tct:begin`, because it is then the identity sheet that the base maintains and
  not a document. `IgnoreMatcher.load` and the daemon watcher both check it (the watcher ignores its
  writes). A README without that marker stays an ordinary document; a symlink or an unreadable file
  counts as having no marker. See [Base identity sheet](#base-identity-sheet-readmemd).
- `kb.init` does not create a `.tctignore`.

## Identifiers

*Accepted — ADR-24 (implemented in Phase 29).*

| Id | Form | Meaning |
|---|---|---|
| `kb_id` | ULID | One base. Keys the local state folder. |
| `content_id` | `sha256:<hex>` | Identity of a file's bytes. Analysis, fragments and extracted metadata attach to it, so a moved or renamed file keeps its analysis (the 1.x guarantee). |
| `doc_id` | ULID | One document's lineage. Follows a file across moves and modifications. A modification keeps `doc_id`, gets a new `content_id`, and records the old one as a previous version. |
| `fragment_id` | `<content_id>#<locator>` | A fragment of one content (`#slide=12`, `#page=3`, `#sheet=Budget`, `#section=2.1`, `#msg=1`; also `#block=N`, `#sheet=<name>,rows=a-b` and `<locator>,part=N`, see [Knowledge model](knowledge-model.md#fragments-mec-19-q-30)). Its own text hash is stored alongside for reuse detection. |
| `ku_id`, `concept_id`, `bundle_id`, `event_id`, `plan_id`, `job_id`, `session_id` | ULID | Other objects. |

Rules:

- No identifier embeds a file path (ADR-19 keeps the door open for non-file sources). A record
  stores the location separately, as a path **relative to the base root**, POSIX separators.
- A ULID is 26 upper-case Crockford base32 characters (digits and letters, no `I`, `L`, `O`, `U`):
  a 48-bit millisecond timestamp, then 80 random bits. `telcontar.core.ids.new_ulid()` is the one
  source of ULIDs. Ids from one process are strictly increasing, even within one millisecond.
  Only the canonical upper-case form is valid; `normalize_ulid` upper-cases typed input.
- A `content_id` is `sha256:` followed by 64 lower-case hex digits (`is_content_id`;
  `content_id_from_hex` builds one from a digest). `hash_stream` hashes a binary stream in blocks.
- `DocId` and `ContentId` (`telcontar.core.ids`) are strict Pydantic types for these two ids: a
  `DocId` is a canonical upper-case ULID (lower case is rejected, not normalised), a `ContentId`
  is `sha256:` and 64 lower-case hex digits. A value that does not fit fails validation. The record
  models use `ContentId` for every content id they hold.
- Duplicates are several locations (`doc_id`s) sharing one `content_id`; the analysis is shared.
- Matching on rescan: same path + same size + same mtime → unchanged without hashing; otherwise
  hash. Same hash at a new path and the old path gone → moved (same `doc_id`). Same path, new hash
  → modified (same `doc_id`, new version).

## Record files

*Accepted — ADR-25 (implemented in Phase 29).*

```text
.tct/records/
├── docs/<xx>.jsonl          document records, sharded by doc_id
├── contents/<xx>.jsonl      content records (metadata fields with provenance), by content_id
├── fragments/<xx>.jsonl     fragment records, by content_id
├── ku/<xx>.jsonl            knowledge units
├── graph/concepts.jsonl     concepts (SKOS)
├── graph/entities.jsonl     persons, organisations
├── graph/relations.jsonl    typed relations with properties
├── graph/events.jsonl       domain-history events
├── graph/contradictions.jsonl  contradictions between two knowledge units
├── bundles.jsonl            bundles and member roles
├── sheet.jsonl              versions of the base identity sheet, and the README pointer
├── discovery.jsonl          discovery sessions (rounds, hypotheses)
├── placements.jsonl         document → category assignments with confidence
├── capitalisation.jsonl     what each document is still worth, and the user's choice
└── embeddings/              optional, closed Parquet files only (ADR-08)
```

`<xx>` = the first two hex digits of `sha256(shard_key)` (256 shards at most). Ids are not hex (a
ULID starts with its timestamp), hence the hash. The shard key is the record id, except for a
fragment, which follows its content id (the part of the `fragment_id` before `#`): a content and
its fragments get the same `<xx>`. Four kinds are sharded: `doc`, `content`, `fragment` and `ku`.
The other kinds (`concept`, `entity`, `relation`, `event`, `contradiction`, `bundle`, `sheet`, `discovery`, `placement`, `capitalisation`) are one file each,
as the tree shows. Rationale: a few hundred mid-size files instead of thousands of tiny ones (sync,
antivirus, NTFS) or one huge file (sync conflicts, full rewrites).

Line format — one JSON object per line, UTF-8, `\n`:

```json
{"v": 1, "op": "upsert", "kind": "content", "id": "sha256:…", "at": "2026-12-01T10:00:00Z",
 "by": "tct/2.0.0", "data": { … full current state of the object … }}
```

- The encoder writes the keys in the order shown (`v`, `op`, `kind`, `id`, `at`, `by`, `data`), with
  compact separators and non-ASCII characters unescaped; the example is spaced for reading. All of
  `v`, `op`, `kind`, `id`, `at` and `by` are required. The id lives in the envelope only, not in
  `data`. An `upsert` carries `data` (an object); a `tombstone` has none.
- `op` is `upsert` or `tombstone` (logical removal; files are never deleted by a record op).
- **Last write wins** per `(kind, id)` in file order. `upsert` writes nothing when its data equals
  the current state, so a rescan of an unchanged corpus appends no line.
- **Timestamps** come from `telcontar.core.clock`: UTC, ISO 8601, millisecond precision, `Z` suffix
  (`2026-12-01T10:00:00.000Z`; the example above is shortened). The parser also accepts second
  precision and offsets, and rejects a timestamp without a time zone.
- **Compaction** rewrites a file with one line per `(kind, id)`, sorted by kind then id: write
  `<name>.jsonl.tmp`, `fsync`, atomic replace (retried when Windows reports a sharing violation).
  Tombstones are kept, so an old copy that a sync client brings back cannot resurrect a record.
  After a flush, a file is compacted when it has at least 64 lines (`COMPACT_MIN_LINES`) and more
  than twice as many lines as ids. A file with newer-format lines is never rewritten, and a
  read-only store never compacts. Only the writer compacts: the base's `writer.lock` makes it single.
- **Crash safety**: an append writes the complete lines of a batch in one `write()`, then flushes;
  `sync()` fsyncs the touched files (at a job checkpoint and at the end). If a file does not end
  with a newline, a leading newline keeps the new lines off the torn fragment.
- **Torn and corrupt lines.** A last line without a final newline that does not parse (a torn line),
  and a line in the middle that does not parse (a corrupt line), are skipped when reading and
  reported on open. A writable open copies the file to `.tct/bin/<ULID>/` and rewrites it from its
  valid lines. A read-only open only reports them.
- **Newer format.** A line whose `v` is above the supported version is skipped when reading. A file
  that holds one is never compacted, repaired or merged, and the base opens read-only.
- **Sync conflict copies** (`docs/3f (conflicted copy).jsonl`, `docs/3f-PC-NAME.jsonl`) are detected
  on open: a sibling file named like the canonical one, then a space, `-`, `.`, `_` or `(`, ending
  in `.jsonl` (`3f2.jsonl` is another file). A writable open merges the copies with the canonical
  file per `(kind, id)`: the line with the highest `at` wins, an unparsable `at` loses, and on a tie
  the canonical file wins, then the earlier copy name. The merged file replaces the canonical one
  atomically, and each copy is moved to `.tct/bin/<ULID>/` — never silently dropped. A group in
  which any file has newer-format lines is not merged. A read-only open reports the copies and
  changes nothing.

Field-level content (provenance, levels) is defined in [Document state](document-state.md); graph
objects in [Knowledge model](knowledge-model.md) (since Phase 34 that page also lists the fields of
`ku` records: `type`, `statement`, `provenance`, `about`, `validity`, `status`, `status_by`,
`replaced_by`; and of `contradiction` records, whose id is the two unit ids sorted and joined by
`|`).

**Capitalisation** (Phase 36, AK3). One `capitalisation` record per document (the record id is the
`doc_id`): `{value, disposition (reference, useful, contextual or no_value), justification, guard
(in_force_decision or null), model, content_id, status (proposed or validated), by, at}`. A record
counts only while the document has that `content_id`. `capitalise.set` writes `proposed` and never
replaces a `validated` record of the current content; `capitalise.decide` writes `validated`
(see [MCP surface](mcp-surface.md#capitalisation-tools)).

**Bundles** (Phase 36, AK2). One `bundle` record per bundle (a ULID) in `bundles.jsonl`: `{subject,
synthesis, members [{doc, role, why, rank, content_id?}], status, status_by, source, producer,
confidence, at}`. A `validated` save stores on each member the `content_id` the document had then
(Phase 38, RV6); bundles validated earlier have none. Relations between members are ordinary `relation` records and contradictions ordinary
`contradiction` records: the bundle copies neither (see [MCP surface](mcp-surface.md#bundle-tools)).

## Taxonomy

*Implemented in Phase 35 (AJ1; `telcontar.core.taxonomy`, `telcontar.core.placements`).*

One version is one file, `.tct/taxonomy/taxonomy-v<N>.yaml`.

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

- The header also has `profile`, `template`, `created_at`, `created_by`, `updated_at`,
  `updated_by`, `validated_at`, `validated_by` and `applied_by` (plan ids).
- A category also takes `folder` (the folder name; the `name` if absent), `parent` (a category id),
  `include` and `exclude` (at most 20 each), `examples` (at most 10 document ids),
  `estimated_count`, `why` (the reason of the intent, at most 500 characters; `definition` says
  what the category receives), `unless` (at most 20 exceptions `{when, to, match}`: in words, the
  category id they go to or none, the rule that finds them; `to` must be a category) and `match`
  (one rule or a list of alternatives; a rule has `folders`, `names`, `extensions`, `types`:
  case-folded globs, AND across keys, OR within one; a name pattern without a wildcard matches a
  name that contains it). The view shows each category as its intent (receives, because, except),
  the rules folded below (gate G4). `placement.suggest` evaluates them (see
  [Placement tools](mcp-surface.md#placement-tools)). A plan files into an existing directory
  whose name differs from the folder only in case, with that spelling
  (`placements.folders_on_disk`).
- **Validation.** 1 to 500 categories with unique ids; parents exist and form no cycle; depth at
  most `max_depth` (1 to 6, default 3); folder names valid on every OS, not `.tct`, unique among
  siblings; `root` inside the base. `conventions.naming` is checked (`{field}` placeholders, a
  format only on `{date:…}` with `%Y`, `%m`, `%d`, no `/` or `\`); nothing renders it yet.
- **Status.** A draft is rewritten in place; a change of a validated or applied version makes the
  next one. Only a person validates (see [MCP surface](mcp-surface.md#taxonomy-tools)). A plan that
  carries this `taxonomy_version` and does at least one op marks a validated version `applied` and
  adds its id to `applied_by` (history `taxonomy.applied`); a draft stays a draft. A status never
  goes back.
- A new version is written with a no-clobber move: if the number is taken, the next one is used.
- YAML limits are those of profiles (at most 1 MiB, no anchors or aliases). A file that does not
  parse or validate, or whose version does not match its name, is skipped and reported, never
  repaired. A file with another name (a sync conflict copy) is ignored.

**Placements.** One `placement` record per document (the record id is the `doc_id`), the last write
wins: `{category, confidence, stage (rules, neighbours, classifier, llm or human), producer, status
(proposed, validated or applied), evidence, taxonomy_version, by, at}`. Without a person,
`placements.save_placements` never replaces a validated or applied placement and refuses the stage
`human` and those statuses. `placement.set` and `review.decide` call it: a model's answer is `llm`
and `proposed`, the user's is `human`, `validated`, confidence 1.0. `set_category` of a plan writes
placement records too, with `status` `applied` and `plan_id`, keeping the earlier fields (`confidence`,
`stage`, `producer` and `evidence` are dropped when the category changes). A plan made by
`placement.plan` also copies the `confidence`, `stage` and `producer` of its run, from the local
tables of `state.db`, except over a record of the stage `human` with the same category: the user's
choice keeps its stage after the apply. A record with no `status` (written before Phase 35) counts as `applied`.

## Approval policy

*Implemented in Phase 35 (AJ2; `telcontar.core.policy`). Behaviour is in
[Safety and policy](safety-policy.md#policy-mec-21).*

One version is one file, `.tct/policy/policy-v<N>.yaml`.

```yaml
schema: 1
version: 3
status: approved          # proposed, approved, superseded or revoked
rationale: Duplicates and sure placements only.
proposed_by: mcp:claude-code
approved_by: cli
structure: { taxonomy_version: 2 }
naming: { pattern: "{date:%Y-%m-%d} {type} - {title}", max_length: 120 }   # optional
trash_criteria: [exact_duplicate_non_canonical, empty_file]
quarantine_criteria: [failed_extraction]
archive_criteria: []
thresholds: { placement_min_confidence: 0.9, rename_min_confidence: 0.8 }
control_sample: 0.05
```

- The header also has `proposed_at`, `approved_at` and `revoked_at`.
- **Values.** `trash_criteria`: `exact_duplicate_non_canonical`, `empty_file`, `temp_office_file`,
  `system_file`; `quarantine_criteria`: `failed_extraction`, `conflicting_type`;
  `archive_criteria`: `superseded_after_capitalisation`. An empty list makes no op of that kind
  automatic. Thresholds are from 0.5 to 1 (defaults 0.9 and 0.8); `control_sample` is from 0 to 1
  (default 0.05).
- The digest is a SHA-256 of the rules only (`structure` to `control_sample`), not of the header.
- YAML limits and the handling of unreadable or oddly named files are those of
  [Taxonomy](#taxonomy). A new version is written with a no-clobber move.

## Journal

```text
.tct/journal/
├── history-YYYY-MM.jsonl     base history: scans, analyses, plans applied, validations,
│                             taxonomy and policy versions, migrations (MEC-07, part 1)
└── undo/<plan_id>.jsonl      per-plan undo records: one line per executed op, with what is
                              needed to revert it
```

The history replaces 1.x's undo journal, archive log and plan files as the user-facing log
(`tct log`, `tct://kb/log`). Domain history (what the documents tell) is not here: it is Event
nodes in the graph ([Knowledge model](knowledge-model.md)).

*History implemented in Phase 29 (`telcontar.core.repository.history`). The `undo/` folder is
written since Phase 32 (AG2) by `plan.apply`: one line per step of a plan, `{v, at, seq, step,
op, ...}` with `step` `begin`, `done`, `skipped` or `failed`, and `reverted` or `revert_skipped`
when `plan.undo` runs. It is appended and `fsync`ed, and a torn last line is skipped on read. See
[Safety and policy](safety-policy.md#plan-lifecycle).*

- **Files.** One file per month: `history-YYYY-MM.jsonl`, the month being the UTC month of the
  event's `at`.
- **Event line.** One JSON object per line, UTF-8, `\n`, compact separators, keys in this order:
  `{"v":1,"id":"<ULID>","at":"<UTC ISO, ms>","by":"tct/<version>","actor":"cli","kind":"scan",
  "data":{…},"summary":"…"}`. `actor` says who asked (`cli`, `mcp:<client>`, `in-process`,
  `system`); `summary` is one human line; `data` is an object.
- **Kinds.** A kind is a free string matching `^[a-z][a-z0-9_.]*$`. The known kinds are `init`,
  `scan`, `records`, `migration` and `repair`; other kinds are accepted and read back unchanged.
  Only `init`, `scan`, `repair`, `migration`, `archived_1x`, `plan.applied`, `plan.undone`,
  `plan.approved`, `trash.restored`, `trash.purged`, `doc.metadata`, `doc.state`, `note.saved`,
  `memory.added`, `registers.exported` and `bundle.upsert` are emitted so far (`migration` and `archived_1x` by
  `kb.migrate`, see [Migration from 1.x](migration-1x.md#implementation-phase-30)). `kb.init` appends `init` when it creates a
  base (`data`: `kb_id`, `name`, `profile`, `schema`; summary `Base created: <name>`). A writable
  open that repaired or merged something appends one `repair` event. Its `data` is the record repair
  report (`truncated`, `corrupt`, `merged`, `unmerged`, `newer`: file names relative to
  `.tct/records/`) plus `history_merged` and `history_unmerged` (relative to `.tct/`). A read-only
  open writes nothing.
- **The `scan` event.** A scan appends one when it finishes, with the actor that asked for it. The
  summary reads `Scan completed: <n> documents, <n> new, <n> modified, <n> moved, <n> missing`
  (the total counts every tracked document, ignored and missing ones included).
  `data` is `scan_id` (the job id), `job_id`, `status` (`completed`), `started`, `finished`,
  `counts` (as in the scan result), `hashed` (`{files, bytes}`) and `records` (`{doc, content}`: the
  number of record lines the scan planned). It is appended once per `scan_id`: a replay after a
  crash finds the event and skips it. The newest `scan` event gives the latest completed scan, which
  the file-axis derivation needs (see [Document state](document-state.md#file-axis)).
- **Append.** One `write()`, a flush and an `fsync` per event, so an event reported as recorded
  survives a crash. A file is only ever appended to: history is never rewritten, compacted or
  repaired. A torn last line stays where it is, and the next append starts on a new line.
- **Reading.** Reading never writes. It skips lines that do not parse, lines of a newer format (`v`
  above 1) and lines without a usable `id`, `at` or `kind`. Events are ordered by `(at, id)`, `at`
  compared as a time. Across colleagues the order is only as good as their clocks.
- **Sync conflict copies** of a month file (`history-2026-12 (conflicted copy).jsonl`) are read as a
  union with the canonical file, by event id. A writable open appends the events the canonical file
  lacks (in `(at, id)` order, original text) and moves the copy to `.tct/bin/<ULID>/` with a
  `manifest.json` (`reason` `sync-conflict`). A copy that holds newer-format lines is left in
  place and reported as unmerged. A read-only open merges nothing: queries still see the union in
  memory.
- **Query** (`History.query`, behind `kb.log`), newest first by default:

    - `since`: a date (`2026-12-05`, from midnight UTC, inclusive), a date-time with a time zone
      (inclusive), or an event id (the events after that one, itself excluded; an unknown id
      raises `invalid_argument`).
    - `until`: a date (that whole day is included) or a date-time with a time zone (inclusive).
    - `kinds`: keeps only those kinds; empty or absent keeps all. A malformed kind raises
      `invalid_argument`.
    - `limit`: 1 to 500, default 50. `History.query` clamps it; `kb.log` rejects a value outside
      the range as invalid params.
    - `cursor`: the opaque `next_cursor` of the previous page (base64url of the last event's
      `at|id`), used with the same filters; `next_cursor` is null on the last page.
    - `order`: `desc` (default) or `asc`.
    - `last(kind=None)` returns the newest event (of that kind), or `None`.

## Trash (`.tct/bin/`)

- A plan's `trash` op moves the file to `.tct/bin/<batch_id>/<original relative path>`; the batch
  manifest `.tct/bin/<batch_id>/manifest.json` records original paths, `content_id`s, plan id, date,
  reason.
- Restore = an undo of that plan, or `tct restore <batch_id> [path]`.
- **Purge** (`tct purge [--older-than 30d] [batch_id]`) is the only deletion in the product: user-only,
  confirmed, journaled in history. No MCP tool can purge.
- On a different volume (rare: `.tct/` is in the directory), trashing falls back to copy + verify
  hash + remove source, journaled.
- The repository layer already writes batches (`telcontar.core.repository.bin`) when it repairs
  record files at open: a copy of a damaged file, or a merged conflict copy that is moved. A batch
  is `.tct/bin/<ULID>/<original relative path>`, with a `manifest.json`
  `{plan_id, at, reason, entries}`. Here `plan_id` is `null`, `reason` is `repair`, and each entry is
  `{original, content_id, stored, why}` with `content_id` `null` and `why` `repair` or
  `sync-conflict`. A name that is already taken gets a numbered suffix: nothing in the trash is
  overwritten.

*Plan trash, restore and purge implemented in Phase 32 (AG2; `plan.apply`, `trash.list`,
`trash.restore` and `trash.purge`, see [Safety and policy](safety-policy.md#plan-lifecycle)).*

- **Plan batch.** The batch name is the `plan_id`, except for the plan of the 1.x `_quarantine/`
  migration: its core-only `batch` field is `migrated-1x`, so its files land in
  `.tct/bin/migrated-1x/_quarantine/<path>` (not under the 1.x origin path; the origin is in each
  entry's `why`, see [Migration from 1.x](migration-1x.md#implementation-phase-30)). The manifest is `{plan_id, at, reason: "plan",
  entries}`, and each entry is `{original, stored, content_id, why, doc_id, doc_paths}`: `why` is
  the `reason` of the `trash` op, `content_id` and `doc_id` are null for a folder, and `doc_paths`
  maps each document under the entry to its old path. A trashed document gets the `trashed` marker.
  `plan.undo` also writes a batch (`reason` `undo`, a new ULID) for the folders and files of the
  plan that it sets aside.
- **Restore.** `tct restore [batch] [--path P] [--list]` calls `trash.restore {batch, path}` (or
  `trash.list`). It moves each entry back to `original`, with a numbered name if that is taken,
  skips any entry under `.tct/`, clears `trashed` and appends `trash.restored`. `skipped` counts
  the entries not restored. It is user-only.
- **Purge.** `tct purge [batches...] [--older-than-days N] [--list] [--yes]` calls `trash.list`,
  then `trash.purge {batches}`. With no batch named, it takes every batch that `--older-than-days`
  selects. The CLI asks for confirmation unless `--yes`. `trash.purge` removes whole batches
  through `telcontar/core/repository/purge.py` (the batch name must be one plain folder name, and a
  link is never followed), and appends `trash.purged`. It is user-only: the core refuses any actor
  that is not `cli`, `app` or `in-process` with `approval_required`.
- **Different volume.** Not implemented: a move to another volume raises `not_supported` (the
  copy, verify and remove fallback above would be a deletion, and only the purge module deletes).

## Notes and memory (`.tct/notes/`, `.tct/memory.md`)

*Implemented in Phase 32 (AG4, `telcontar.core.commands.notes`).* The core command
`note.save {kind, text, name?}` (the MCP tool `note_save`) writes both. Neither is a record: both
are plain Markdown files that a colleague can edit by hand.

- **`kind` `note`** creates a **new** file `.tct/notes/<name>.md`. The name is a plain one: a
  letter or digit first, then letters, digits, spaces, dots, dashes and underscores, at most 100
  characters, no folder, no `..`, no trailing dot or space; a `.md` suffix is dropped before the
  check. The default name is `note-<date>` (the UTC date). A taken name gets a numbered suffix
  (`plan (2).md`): nothing is overwritten. The text is at most 256 KiB. A plan's `write_file` can
  also create files under `.tct/notes/`, which is the only part of `.tct/` it may write.
- **`kind` `memory`** appends an entry to `.tct/memory.md`: a blank line, `## <date> · <actor>`,
  then the text. An entry is at most 4,000 characters, and the file at most 256 KiB (a full file
  raises `invalid_argument` and asks the user to tidy it by hand). The file is only appended to,
  with `fsync`; no command rewrites or removes an entry.
- **Result and history.** The result is `{kind, path, chars}`. The history gets `note.saved`
  (`data`: `path`, `chars`) or `memory.added` (`data`: `chars`).
- **`kb.memory`** is read-only and returns `{text, chars}` for `.tct/memory.md` (empty text when the
  file does not exist). The MCP resource `tct://kb/memory` serves it.

## Derived registers (`.tct/notes/registers/`)

*Implemented in Phase 36 (AK4; `telcontar.core.registers`, `telcontar.core.commands.export`,
command `kb.export`).*

- **Files.** `decisions.md`, `glossary.md`, `actors.md`, `chronology.md`, `INDEX.md` and
  `manifest.json` (`{v: 1, kb, scan, documents}`). They are written only when asked for.
- **Content.** A pure function of the records and the latest scan: the same base gives the same
  bytes. Markdown headings are in the base's language (`kb.toml lang`, else the user's `language`,
  else `en`; `en`, `fr`, `de`). Text from documents is kept on one line and cut; in the tables it
  cannot break a cell, link or open a tag, and in `INDEX.md` it sits in a fenced block.
  `manifest.json` holds the raw field values.
- **Never over a hand edit.** A file that differs from what would be written is replaced only if its
  hash is among those a `registers.exported` history event recorded for that path (`data.files`:
  path to sha256). Otherwise the outcome is `edited` and the file stays. The event is appended when
  files were written, or when a plan that writes them was drafted (then with `data.plan_id`), and
  lists only those files.
- **Not searched.** The search index reads `notes/*.md` only, not `notes/registers/`.
- **Into a folder of the base** the files go by a plan instead, with the same hand-edit rule (see
  [MCP surface](mcp-surface.md#bundle-candidates-and-registers)).

## Local state

*Accepted — ADR-26 (implemented in Phase 29).*

```text
<user data dir>/telcontar/            %LOCALAPPDATA%\telcontar\ · ~/.local/share/telcontar/
├── kbs/<kb_id>/
│   ├── state.db                      SQLite: operational state, file inventory, FTS5, jobs
│   ├── graph/<engine>/               graph engine files (engine: relate or ladybug)
│   ├── graph/<engine>.json           stamps of that graph (state, versions, record file stamps)
│   ├── cache/text/<xx>/<hex>.txt     extracted text (and <hex>.fragments.json, its fragments)
│   ├── bundles/bc-<job_id>.json      bundle candidate runs
│   ├── kb.json                       last known root path(s) of the base, last open time
│   ├── policy.json                   the policy approved on this machine: version, digests, date, by
│   ├── calibration.json              measured stage thresholds, per taxonomy version
│   └── writer.lock                   single-writer lock of the base
├── models/<repo>/<rev[:12]>/         local inference weights (tct models pull; `/` of the repo is `--`)
├── daemon/                           pid, socket name, logs
└── config.toml                       user settings (language, routing, runtime choice)
```

- **Text cache** (`telcontar.core.extraction.text`, Phase 30). The whole extracted text of a content
  goes to `cache/text/<hex[:2]>/<hex>.txt` under the base's local folder (`kb.local_dir`), where
  `<hex>` is the hex digest without the `sha256:` prefix (a `:` is illegal in a Windows file name).
  It is written atomically and never pruned. A file is hashed again before its text is cached, so a
  file that changed since the scan neither poisons the cache nor sets a marker. An empty text (a
  scan, an image) is cached and is not a failure. When extraction fails for a permanent reason
  (`encrypted`, `corrupt`, `too_large`, `suspicious_archive`, `unsupported`), the content record
  gets its `failed` marker with that reason (see
  [Document state](document-state.md#knowledge-axis)); `timeout` sets no marker. No product code
  calls it yet. The cached text has `\n` line ends and valid UTF-8 (a lone surrogate is replaced),
  so a read of the cache gives the same string and offsets as the first extraction.
- **Fragment sidecar** (`telcontar.core.extraction.fragments`, Phase 33). Next to the cached text,
  `<hex>.fragments.json` holds `{v, fragmenter, chars, fragments}`: per fragment its `locator`,
  `units` (the native locators it covers), `start` and `end` offsets into the text, `text_hash`,
  `chars` and `tokens`. It is read only if `fragmenter` equals `FRAGMENTER` (`tct-fragment@1`) and
  `chars` equals the length of the text; otherwise the text is fragmented again. Bumping
  `FRAGMENTER` redoes every sidecar and `fragment` record. `content_fragments` also upserts one
  `fragment` record per fragment (id `<content_id>#<locator>`; fields `seq`, `locator`, `units`,
  `text_hash`, `chars`, `tokens`, `fragmenter`) under the writer lock, unless the base is read-only,
  and tombstones the records of fragments a new cut no longer produces.
- **PII sidecar** (`telcontar.core.safety.pii`, Phase 33). `<hex>.pii.json` next to the cached text
  holds `{"producer", "spans": [[start, end, "person", score]]}`, offsets into the whole cached
  text. The sensitivity policy reads it for the `person` class. `write_person_spans` writes it (an
  atomic write); it must cover the whole text, because a missing or unreadable file is "no spans
  known". The `kb.analyze` entity stage writes it from the whole text (every window) when
  `entities` is routed `local` and no valid sidecar exists. Without a sidecar, a `person` rule that
  masks or blocks fails closed with `pii_unchecked` (see
  [Safety and policy](safety-policy.md#sensitivity-policy-mec-16-q-26)).
- Resolved with `platformdirs`; the whole root is overridable by `TCT_HOME` (tests must set it —
  see the CLAUDE.md rule on never leaking into real user folders).
- `telcontar.core.home.TctHome.from_env()` is the only code that reads `TCT_HOME` or calls
  `platformdirs`; everything else receives a `TctHome` value. `TCT_HOME` is read when `from_env`
  runs, not at import. An empty or blank value counts as unset. A set value has `~` expanded and is
  resolved to an absolute path. Unset, the root is
  `platformdirs.user_data_path("telcontar", appauthor=False, roaming=False)`: no author folder,
  and the local (not roaming) profile on Windows.
- `TctHome` exposes the root's children as `config_file` (`config.toml`), `kbs_dir`, `models_dir`
  and `daemon_dir`, plus `kb_dir(kb_id)`. `kb_dir` accepts only a canonical ULID and raises
  `kb_invalid` for anything else: the id comes from `.tct/kb.toml`, which a colleague can edit or
  sync, so it is untrusted and never reaches a path unchecked.
- Reading creates nothing: neither `from_env` nor the path properties create a directory; a caller
  creates one when it writes. `ensure_private_dir(path)` creates a `0700` directory and, on POSIX,
  raises `PermissionError` if the path is a symlink, not a directory, or owned by another user.
- `config.toml` is read by `load_user_config(home)`. A missing file gives the defaults and is never
  created by a read. A running engine reads it again once its modification time or size changes
  (`Engine.config`), so `tct setup` or an editor in another process reaches a running daemon; the
  `[daemon]` keys are still read once, at start. A file that is not valid TOML (a UTF-8 BOM is accepted) or fails validation
  raises `config_invalid`. The typed keys are `schema` (integer ≥ 1, default 1) and `language`
  (`en`, `fr` or `de`; unset by default), plus the `[daemon]` table (`idle_timeout`, `watch`,
  `watch_debounce`) and, since Phase 32, `[approval]` with `mode` (`always`, `destructive_only`,
  `never` or `policy`; default `policy` since Phase 37 (ADR-40), `always` before; an invalid value raises `config_invalid`). The approval
  mode is read from this file only: no environment variable and no tool argument sets it. Since
  Phase 33 it also types `[egress]` (`mode`: `allowed` (default) or `local_only`; `local_runtimes`:
  a list of `mcp:<client>` actor names the user declares local) and `[sensitivity]` (`enabled`,
  default `false`; `default`, `labels`, `pii`: see
  [Safety and policy](safety-policy.md#sensitivity-policy-mec-16-q-26)), `[routing]` (one key per
  task, `local` or `runtime`) and `[models]` (`mirror`); see
  [Local inference](local-inference.md#implementation-phase-33-ah4). Since Phase 34 it types
  `[graph]` with `engine` (`relate`, the default, or `ladybug`; see
  [Knowledge model](knowledge-model.md#graph-engine-and-access-layer-mec-08-adr-09)). Since
  Phase 37 (AL3a) it types `[runtime]` (`provider`, the id of the embedded runtime's provider, none
  by default; `reasoning_effort`, dropped for good if the endpoint refuses it) and one
  `[providers.<id>]` table per OpenAI-compatible endpoint (`base_url`, checked when the runtime
  uses it; `model`; `api`, `chat_completions` by default or `responses`; `api_version`, Azure OpenAI
  only; `price_input_per_m` and `price_output_per_m`, the user's own price, at least 0). The key is
  never in the file: it is in the OS keyring. `update_user_config` removes a key whose value is
  `None`. Other keys and tables are kept as they are, so a newer file still loads.
- `kbs/<kb_id>/kb.json` is `{kb_id, roots, last_open}`. `roots` lists the known roots of the base,
  the latest first, one entry per real path; `last_open` is the time of the last open. Every open
  rewrites it atomically; a failed write is logged and does not fail the open. A base id given to
  `kb.open` is looked up in `roots`: the first root that still holds `.tct/kb.toml` is used, else
  `kb_not_found`.
- `kbs/<kb_id>/writer.lock` is an advisory file lock (`telcontar.core.locks.FileLock`) that the OS
  releases when the holder dies. A writable open takes it. A second opener does not get it and
  receives a read-only handle. The lock lives in the local state, not in the shared folder.
- Portable mode puts `kbs/<kb_id>/` content in `<directory>/.tct/local/` instead. Refused when the
  path is detected as synced or remote: OneDrive / SharePoint (path under a `OneDrive*` root or
  `Files On-Demand` attributes on Windows), Dropbox (`.dropbox` marker in an ancestor), UNC or
  mapped network drive. Not available yet: `kb.init` with `portable` raises `not_supported`.
- Everything here is rebuildable: `tct rebuild [--graph|--index|--all]` reconstructs from `.tct/`
  without model cost. The exceptions are the local-only tables of `state.db` (see below),
  `policy.json` (if it is lost, the user approves the policy again), `calibration.json` (if it is
  lost, calibrate again) and the candidate runs in `bundles/` (run `bundle.candidates` again). Old
  runs are never pruned.
- **Graph** (Phase 34, `telcontar.core.graph`). `kbs/<kb_id>/graph/<engine>/` holds the engine files
  and `graph/<engine>.json` the stamps that say whether they are fresh. Only the holder of
  `writer.lock` opens it. A stale or missing graph rebuilds on the next read, and an engine folder
  that cannot be opened is renamed `<engine>.corrupt-<pid>-<id>`, never deleted. See
  [Knowledge model](knowledge-model.md#graph-engine-and-access-layer-mec-08-adr-09).

### `state.db`

*Implemented in Phase 29 (`telcontar.core.state`; ADR-07).*

- **Where and when.** `kbs/<kb_id>/state.db` is a SQLite file (WAL mode) in the local state, never in
  the shared folder. `open_base` opens it after the record repair and the history merge. It also
  catches up on a read-only open, because it is local state. `KnowledgeBase.close()` closes it
  after the records and the graph, and before the writer lock is released.
- **Schema.** Versioned migrations; the version lives in `PRAGMA user_version`, and script 1 is
  schema version 1. Script 2 (Phase 31, `SCHEMA_VERSION` 2) adds the local-only `egress` table. Script 3 (Phase 32, `SCHEMA_VERSION` 3) adds the `documents.trashed` column. Script 4 (Phase 33) adds the projection table `fragments`. Script 5 (Phase 33) adds the columns `egress.fragment_id` and `egress.reason`. Script 6 (Phase 33) adds the local-only `ledger` table. Script 7 (Phase 33, `SCHEMA_VERSION` 7) adds the local-only tables `worklist`, `worklist_item` and `offer`. Script 8 (Phase 35, `SCHEMA_VERSION` 8) adds the local-only tables `placement_run` and `placement_item`. Scripts are append-only: a later phase adds one and never edits an old one. Each
  missing script runs in one transaction together with its version bump. A `user_version` newer
  than the code knows, or a Python whose `sqlite3` has no FTS5, makes `kb.open` fail with
  `not_supported`. Moving `state.db` aside lets the base open and rebuild the index.
- **Projection tables** (rebuildable from `.tct/records/`): `documents`, `doc_versions`, `contents`,
  `fields` and `fragments` (`fragment_id`, `content_id`, `shard`, `seq`, `locator`, `text_hash`,
  `chars`, `tokens`, replayed from the `fragments/` shards), plus `meta` and `record_shards` (the
  watermark below). Every row of `documents`, `contents`, `fields` and `fragments` carries `shard`, the record file it came from. They hold the raw
  file-axis inputs (`ignored`, `missing_*`, `last_change_*`) and never a computed `state` or
  `duplicate` (see [Document state](document-state.md#file-axis)). `meta` keeps
  `last_catch_up_at` and `last_rebuild_at`, and since Phase 33 `search_filled_at` and one
  `sf:<content_id>` key per content whose fragments are indexed.
- **Local-only tables** (lost when the file is set aside, never rebuilt): `jobs` (the durable job
  store, below), `scan_work` (the fingerprints, change set and pre-allocated document ids of the
  running scan, cleared when it ends), `fingerprints` (the hash cache: path, size, mtime, content
  id, the scan that hashed it), `fp_untrusted` (racy paths to hash again) and `egress` (one row per
  fragment that `doc.text` handed, or refused, to a non-local actor: `at`, `actor`, `destination`
  (`runtime_llm` or `local_runtime`), `doc_id`, `content_id`, `chars`, `decision` (`allowed`,
  `masked` or `blocked`), `fragment_id`, `reason` (null, or `local_only`, `allowlist`,
  `label:<name>`, `pii:<class>`, `pii_unchecked`, `label_unreadable`); it is in
  `LOCAL_TABLES`, never rebuilt, and left out of `dump_projection`) and `ledger` (the token and
  price record of analysis operations, for reports only, never read by a cap: `id`, `at`,
  `operation`, `doc_id`, `content_id`, `producer`, `model`, `tokens`, `price_usd`; see
  [Document state](document-state.md#budget-mec-12)), `worklist` (one row per `kb.analyze` run:
  `worklist_id`, `created_at`, `depth`, `batch_tokens`, `model`, and `selection_json`,
  `estimate_json`, `counts_json`), `worklist_item` (`worklist_id`, `seq`, `doc_id`, `content_id`,
  `fragments_json`, `tokens`, `fields_json`, `offers`, `status` `pending`, `offered`, `done`,
  `skipped` or `gone`) and `offer` (the read-once record: primary key `doc_id`, `depth`,
  `text_hash`; `count`, `at`; see [Document state](document-state.md#analysis-worklists-and-the-read-once-rule)),
  `placement_run` (one row per placement job: `run_id`, `created_at`, `taxonomy_version`,
  `selection_json`, `counts_json`) and `placement_item` (primary key `run_id`, `doc_id`;
  `category`, `confidence`, `stage`, `decided`, `producer`, `candidates_json`, and `tokens`, 0 so
  far). A placement worklist has the `depth` `P2` or `P3`; the classifier and the model log the
  ledger operations `ventilate.classify` and `ventilate.llm`.
  After the file is set
  aside, the next scan hashes every file again and the file-axis states stay identical (see
  [ADR-31](../decisions.md#adr-31-file-axis-state-semantics)). The search table `search_fts`
  (FTS5) is created empty and filled again (see below).
- **Search index** (Phase 33, `telcontar.core.state.search`; no migration: `search_fts` is the
  table script 1 created, `unicode61` with diacritics removed, columns `text`, `kind`, `ref`,
  `locator`). Three kinds of row. `content` (`ref` the content id, `locator` the field name; the
  text of a field value) is kept by the replay of the content shards in `state/db.py`, so a
  catch-up and a rebuild refresh it. `fragment` (`ref` the content id, `locator` the fragment
  locator; the fragment text with its marker lines removed) is written by a hook in
  `content_fragments` the first time a text is fragmented, and rewritten only when the fragment
  `text_hash` signature changes: the `meta` key `sf:<content_id>` holds that signature. `note`
  (`ref` the `.tct`-relative path of `memory.md` or of a `notes/*.md` file, `locator`
  `size:mtime_ns`) is synced by that stamp on each search, under the write lock and only when a stamp changed (checking the stamps takes no lock); symlinks and files over 256 KiB are
  skipped. `kb.rebuild` clears and refills the whole index (`search.refill`: values, notes, and the
  fragments of every content that has fragment records), and sets `meta.search_filled_at`.
  `kb.search` fills the index lazily when `search_filled_at` is missing or older than
  `last_rebuild_at`. When it is missing with no rebuild, and every content of the `fragments` table
  has its `sf:` marker (and field values are indexed whenever there are any), the scans kept the
  index whole: the search only sets `search_filled_at` (G3 R-04: the needless refill of a
  2,000-document base took minutes on a laptop). A state rebuilt from the records (a new machine, a
  moved `state.db`) has fragments but no marker, so its first search still refills. A refill
  deletes no fragment row of a content that has no marker (it has none). A base is therefore searchable for fragments only after their text has been
  fragmented (by `doc.text`, or by a refill that has the records). Known shortcut: reindexing
  contents scans the whole index, so a catch-up over many shards is quadratic. Search itself:
  [Safety and policy](safety-policy.md#search-ah7).
- **Node rows in the search index** (Phase 34, AI6; still no migration). Three more kinds of
  `search_fts` row. `ku`: `ref` the content id of the unit's source fragment, `locator` the unit
  id, text the statement and the rationale. `concept` and `entity`: `ref` the node id, text the
  labels, aliases and (concepts) the definition. Rejected units and nodes, and merged nodes, are
  left out. They are kept in step on each `kb.search` of a writable base: a signature of the record
  files they come from (`ku/*`, `graph/concepts.jsonl`, `graph/entities.jsonl`) is kept in the
  `meta` key `search_nodes_sig`, and when it changed the three kinds are indexed again in full
  (shortcut: no per-record update). `refill` (so `kb.rebuild`) fills them too. A read-only base
  never syncs them: they stay as last written. Liveness at search time: a concept, entity or note
  row needs no document; a `ku` row needs a live document with that content id.
- **Jobs.** `SqliteJobStore` keeps the jobs of one base in its `jobs` table. The engine has one job
  runner for all bases, so it needs a `RoutingJobStore`, which only a facade passes
  (`Engine(job_store=RoutingJobStore())`): `kb.open` attaches the store of a writable base and
  marks the jobs that a crash left `queued` or `running` as `interrupted` (an `interrupted` job stays
  loadable, so a scan is still resumed after several opens), and `kb.close` detaches it.
  A read-only base is not attached: a job running there belongs to the process that holds the
  writer lock. With the default in-memory store, jobs are not durable. After `kb.close`, a job of
  that base is not found in the store (`job_not_found`) unless this process started it.
- **Catch-up.** `record_shards(rel, size, mtime_ns)` stores the stamp each record file had when it
  was last replayed. At every open, and whenever `catch_up()` is called, each file whose stamp
  differs is replayed in full: the rows that came from it are deleted (by `shard`) and its live
  records are inserted again. Last write wins inside a file, a tombstone removes the rows of its
  id, and a file that vanished loses its rows. The whole catch-up is one transaction. Only the
  `docs/` and `contents/` shards are projected for now. Records written after the open reach the
  projection only after `catch_up()`. `ignored` depends on `.tctignore`, which can change without a
  record write, so it is recomputed for every document at every catch-up.
- A missing `state.db` means that every file changed, so opening it is a rebuild. The same code
  serves open, crash recovery and rebuild.
- **Rebuild.** `StateDB.rebuild()` (the command `kb.rebuild`) clears the projection and replays
  every record file, in place and in one transaction. The local-only tables are kept, and the file
  is never replaced or deleted. At open, a file that SQLite reports as corrupt (`CORRUPT` or
  `NOTADB`) is renamed, with its `-wal` and `-shm` files, to `state.db.corrupt-<UTC stamp>`, and
  a fresh one is rebuilt. A suffix `-2`, `-3`… keeps an earlier set-aside file from being
  overwritten, and nothing is deleted.
- **Errors.** A busy database (another process) becomes `job_running` with the hint "another
  telcontar process is using this base's index". Any other SQLite failure becomes `internal`. A
  raw `sqlite3` error never leaves the module.
- `dump_projection()` returns the four projection tables ordered by primary key. It leaves out
  `meta`, `record_shards` and the local-only tables. Deleting `state.db` and reopening the base, or
  calling `rebuild()`, gives an identical dump.
- `StateDB` offers `open`, `path`, `close`, `catch_up`, `rebuild`, `dump_projection`,
  `documents_with_state`, `transaction` and `query`. It has one connection behind one lock, shared
  by command handlers and job threads, so a long rebuild blocks the others.

## Creating and opening a base

*Implemented in Phase 29 (`telcontar.core.repository.base`; commands `kb.init`, `kb.open`,
`kb.close` in [Daemon & CLI](daemon-cli.md#kbclient-interface)).*

- **`kb.init`** writes only inside `<root>/.tct/`: one `kb.toml`, written atomically, and the first
  history event (`init`, in `.tct/journal/`). It creates no `.tctignore` and no `README.md`, so the
  clutter of a raw directory stays visible to the health check. On Windows it sets the hidden
  attribute on `.tct` (best effort: a failure is only logged).
- It is idempotent. When `.tct/kb.toml` exists, it reports that base (`created: false`) and
  rewrites nothing. A folder that holds `.organizer/` and no `.tct/kb.toml` raises
  `migration_required`: the 1.x state is migrated, not started afresh.
- The folder must exist. The `kb_id` is a new ULID, the name defaults to the folder name, and the
  profile defaults to `generic`, and must be a built-in profile id (`invalid_argument`, with the ids
  in the hint). `portable` raises `not_supported`.
- It refuses, with `invalid_argument`: a drive or filesystem root; the user's home directory, when
  the caller says which it is (the facade tells the engine through `Engine(user_home=…)`; the core
  never looks it up); and telcontar's own data folder, or any folder inside it.
- **`kb.open`** takes a folder path or a base id. A path is resolved upwards to the nearest folder
  that holds `.tct/kb.toml`, like git (a file path starts from its folder). An id is looked up in
  the local state (`kb.json`). With neither, it raises `kb_not_found`, unless the path is inside a
  folder that holds `.organizer/` and no `.tct/`: that raises `migration_required`. Opening a base that is
  already open returns the open handle.
- The base opens **read-only**, with the reason in `read_only_reason`, when one of these holds: its
  `kb.toml` has a newer `schema`; a record file (or a conflict copy of one) has newer-format lines;
  another process holds `writer.lock`. A writable open repairs the record files first (torn lines,
  corrupt lines, conflict copies: see [Record files](#record-files)), merges the conflict copies of
  the history files, and appends one `repair` event if it did anything (see [Journal](#journal)).
  Then it opens `state.db` and catches it up (see [`state.db`](#statedb)); a newer `state.db`
  schema, or a Python without FTS5, makes the open fail with `not_supported`. When the engine has a
  routing job store, a writable open attaches the base's jobs and marks crash-left jobs
  `interrupted` (see Jobs under [`state.db`](#statedb)). Opens of the same base are serialised: the
  second one finds the first one's handle. Every open records the root and the time in `kb.json`.
- **`kb.close`** refuses with `job_running` while a job on the base is not final. Otherwise it
  flushes and fsyncs the records, detaches the base's jobs, closes the graph and `state.db` and
  releases `writer.lock`.
- **`kb.scan`** starts a scan job on the base (see the scan in
  [Document state](document-state.md#file-axis)) and returns its `job_id` at once. A scan that is
  already running raises `job_running` (`data.job_id`). A read-only base raises `kb_read_only`. If a
  scan job of the base is `interrupted`, `kb.scan` resumes that job under the same id instead of
  starting a new one. It also works with the in-memory job store, where jobs are not durable.
- **`kb.rebuild`** (`scope` `index`, the default, `graph` or `all`) clears the projection of
  `state.db` and replays every record file (see [`state.db`](#statedb)) for `index`, rebuilds the
  knowledge graph from the records for `graph` (see
  [Knowledge model](knowledge-model.md#graph-engine-and-access-layer-mec-08-adr-09)), and does both
  for `all`. It is synchronous, not a job. It refuses a read-only base with `kb_read_only`, and a
  base with a job that is not final with `job_running` (`data.job_id`). Its result is `{scope,
  shards_replayed, documents, contents, nodes, relations, skipped}`; the counts are the totals after
  the rebuild, and a field is null when its scope was not rebuilt (`shards_replayed`, `documents`
  and `contents` for `graph`; `nodes`, `relations` and `skipped` for `index`).

## Base identity sheet (`README.md`)

Generated at the directory root (Q-12) from the identity sheet record (MEC-06: theme and domain,
purpose, audience, scope, organisation logic and its justification, naming conventions, profile,
key concepts, main actors, reference documents — each section with status `hypothesis` or
`confirmed`). A marker comment delimits the generated part:

```markdown
<!-- tct:begin generated — edits inside this block are read back as confirmations -->
…
<!-- tct:end -->
```

User text outside the markers is never touched. Edits inside are parsed back and marked
`confirmed` with source `human`. If the user deletes the markers, telcontar stops regenerating and
says so in `tct status`.

*Model and renderer implemented in Phase 30 (`telcontar.core.identity`). Persistence and the README
rules are implemented in Phase 34 (AI5, `telcontar.core.sheet`), described after the list below.*

- **Sections.** `SECTION_NAMES` holds the ten slugs, in rendering order: `theme_domain`, `purpose`,
  `audience`, `scope`, `organisation`, `naming`, `profile`, `key_concepts`, `main_actors`,
  `reference_documents`. A `SheetSection` is `{name, text, status, source, producer, at}` (`status`
  is `hypothesis` or `confirmed`); it rejects an unknown name and a text that contains `tct:begin`,
  `tct:end` or `tct:section`. An `IdentitySheet` rejects a duplicate name.
- **Block.** `render_block(sheet, newline="\n")` writes `BEGIN_MARKER`, then for each section the
  anchor `<!-- tct:section NAME -->`, its text and a blank line, then `END_MARKER` (`<!-- tct:end -->`).
  Since Phase 34 a section whose status is `hypothesis` has the line `_(hypothesis)_` right under its
  anchor (`HYPOTHESIS_LINE`); `read_back` skips that exact line, and only as the first line of a
  section, so it is never read as an edit. A line counts as the begin marker when it starts with `<!-- tct:begin`, so a reworded marker still
  counts.
- **Merge.** `merge_readme(existing_text, sheet)` replaces the block and keeps the text outside the
  markers byte for byte (a leading BOM too). The block takes the line ending of the begin line. It
  returns `None` when the markers are missing, duplicated or out of order: the caller must then
  not touch the file. With `existing_text=None` the result is the block and one final newline.
- **Read-back.** `read_back(existing_text, sheet)` returns the sheet with the person's edits: a
  section whose body differs from the rendered one becomes `confirmed`, source and producer `human`,
  with the person's text (`at` is left to the caller, which stamps the time). A section whose anchor
  is missing is unchanged, and a line that is not an anchor belongs to the section above. A damaged
  block (a duplicate anchor, an unknown anchor, any other line that mentions `tct:section`, or an
  edit that holds a reserved string) gives `None`: it never guesses.
- **Files.** `read_readme(path)` returns `None` for a missing file and for a file that is not UTF-8,
  so a caller must not read `None` as "safe to create" (check `path.exists()` first).
  `write_readme(path, text, temp_dir)` writes a temporary file in `temp_dir` (`.tct/tmp`, never the
  user's tree), `fsync`s it and replaces the README atomically. `marker_state(text)` says `none` (no
  marker line), `clean` (exactly one begin and one end, in order) or `damaged`.

*Persistence and README rules, implemented in Phase 34 (AI5; `telcontar.core.sheet`).*

- **Records.** The sheet is stored in `.tct/records/sheet.jsonl`, so it survives a rebuild of
  `state.db` and travels with the folder. A version is the record `v<N>`: `{version, sections
  [SheetSection], session_id, at}`. The record `readme` is the pointer `{rendered_version, created,
  at}`: the version the README file shows, and whether the base ever made it. Saving the same
  sections again makes no new version. Discovery sessions are in `.tct/records/discovery.jsonl`, one
  record per session id (ULID): `{status (open or closed), created, rounds [{n, picks [{doc_id, path,
  zone, reason, detail, state (picked, read or skipped)}], digest_at_start, at}], hypotheses [{id
  `h<N>`, about, statement (at most 500 characters), status (hypothesis, refuted or confirmed),
  confidence, evidence (at most 10), source, producer, round, at}], closed {by, reason, at}}`. The
  journey that writes them is in [MCP surface](mcp-surface.md#discovery-tools).
- **No plan; the markers are the standing consent.** Writing the README block needs no plan and no
  approval. A README **without** markers is never touched (`no_markers`). Damaged markers (a
  duplicate, a missing or reordered one) give `damaged`: not touched. When no README exists, the base
  creates one once, with `move_no_clobber` (never over an existing file). If the user deletes it
  later, it is **not** made again (`missing`, because the pointer says it was created); an empty file
  that holds the two marker lines brings it back. A symlink or a file that cannot be read as UTF-8
  gives `unreadable`. A file locked for writing gives `busy`: the sheet save still
  succeeds and the README is brought up to date at the next save. The bytes on disk are read again
  before the replace; if the user saved meanwhile the outcome is `edited` and nothing is written.
- **Read-back is against the rendered version.** An edit inside the block is compared with the
  version the pointer names (`rendered_version`), never the latest saved version. The pointer moves
  only after the README was written, so a crash between saving a version and writing the README is
  never read as a person's edit. A section the user edited becomes `confirmed`, source `human`,
  producer `user`, and is saved as a new version (history `sheet.updated`, `data.via` `readme`).
  A model never overwrites a section that is `confirmed` or `human`: the item is left out and listed
  in `dropped`.
- **Outcomes** of rendering: `created`, `updated`, `unchanged`, `no_markers`, `damaged`, `missing`,
  `unreadable`, `edited`, `busy`, and `none` (no sheet yet). `kb.status` has the state of the file as
  `readme`: `none`, `current`, `edited`, `no_markers`, `damaged`, `missing` or `unreadable`; `tct
  status` prints a `README: ...` line only for the last four.
- **History kinds** written: `discovery.round`, `discovery.closed`, `sheet.updated` (`data.via`:
  `readme`, `elicitation`, `user` or `model`) and `readme.written` (`data.outcome`, `data.version`).

## Source interface

*Implemented in Phase 29 (`telcontar.core.source`, ADR-19).*

The core reaches the files of a base through a `Source`, not through the file system directly. The
`Source` of Phase 29 has `root`, `walk(ignored)`, `open(rel)` and `stat(rel)`. The rest of the
interface sketched under "Constraints kept for later features" (fingerprint per version, declared
write capabilities) is not part of it yet. `FileSystemSource` is the only implementation.

- Paths are relative to the base root, POSIX, **exactly as the OS returns them**: nothing is
  Unicode-normalised on the way in. `open` and `stat` try the given spelling, then its NFC and NFD
  forms.
- `walk(ignored)` takes a callback `(rel, is_dir) -> bool`, normally `IgnoreMatcher.is_ignored`. It
  returns a `WalkReport` of `items` (a `SourceItem`: `rel`, `size`, `mtime_ns`, `offline`),
  `skipped`, `sub_bases` and `dirs` (the folders visited), each sorted.
- It never hashes a file and never follows a link: a symlink or a junction is reported as skipped
  (`link`) and not entered.
- `.tct` (in any letter case) and every ignored folder are pruned: nothing below them is visited.
  An ignored file is left out.
- A folder with its own `.tct/kb.toml` is a nested base: the walk does not enter it, and lists it in
  `sub_bases` and in `skipped` (`sub_base`).
- What cannot be read is reported in `skipped` and the walk goes on: `unreadable`, `undecodable` (a
  name that cannot be encoded as UTF-8, so the JSONL files could not hold it) and `special` (a
  socket or a device).
- `offline` is true for a cloud-only file: the Windows file attributes include `OFFLINE`,
  `RECALL_ON_OPEN` or `RECALL_ON_DATA_ACCESS`. It is always false on POSIX.
- `open` and `stat` take a path from a record, which is untrusted, so they confine it
  (`path_outside_base` on a bad path). `walk` paths come from the directory listing and are never
  resolved, so they are inside the base by construction.

## Constraints kept for later features

- **Nested bases (MEC-20, desirable, after 2.0).** A scan stops at a subfolder that holds its own
  `.tct/`; the parent records it as a sub-base reference. Nothing more in 2.0.
- **Remote sources (annex C, after 2.x).** The core reaches files only through a `Source` interface
  (list items, read content and metadata, fingerprint per version, declared write capabilities). The
  file system is the only implementation in 2.0.
