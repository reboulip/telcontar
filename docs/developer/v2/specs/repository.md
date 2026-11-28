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
└── .tct/                  shared with the directory
    ├── kb.toml            identity, profile, settings of the base
    ├── memory.md          durable instructions and decisions (MEC-15)
    ├── profile.md         optional per-base profile override (see Profiles spec)
    ├── policy/            approved policies, versioned (MEC-21)
    │   └── policy-v<N>.yaml
    ├── taxonomy/          classification plans, versioned (YAML)
    │   └── taxonomy-v<N>.yaml
    ├── records/           records and knowledge units (JSONL shards)
    ├── notes/             notes and syntheses from dialogue (Q-21), Markdown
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

## Identifiers

*Accepted — ADR-24 (implemented in Phase 29).*

| Id | Form | Meaning |
|---|---|---|
| `kb_id` | ULID | One base. Keys the local state folder. |
| `content_id` | `sha256:<hex>` | Identity of a file's bytes. Analysis, fragments and extracted metadata attach to it, so a moved or renamed file keeps its analysis (the 1.x guarantee). |
| `doc_id` | ULID | One document's lineage. Follows a file across moves and modifications. A modification keeps `doc_id`, gets a new `content_id`, and records the old one as a previous version. |
| `fragment_id` | `<content_id>#<locator>` | A fragment of one content (`#slide=12`, `#page=3`, `#sheet=Budget`, `#section=2.1`, `#msg=4`). Its own text hash is stored alongside for reuse detection. |
| `ku_id`, `concept_id`, `bundle_id`, `event_id`, `plan_id`, `job_id`, `session_id` | ULID | Other objects. |

Rules:

- No identifier embeds a file path (ADR-19 keeps the door open for non-file sources). A record
  stores the location separately, as a path **relative to the base root**, POSIX separators.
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
├── bundles.jsonl            bundles and member roles
├── placements.jsonl         document → category assignments with confidence
└── embeddings/              optional, closed Parquet files only (ADR-08)
```

`<xx>` = the first two hex characters of a hash of the id (256 shards at most). Rationale: a few
hundred mid-size files instead of thousands of tiny ones (sync, antivirus, NTFS) or one huge file
(sync conflicts, full rewrites).

Line format — one JSON object per line, UTF-8, `\n`:

```json
{"v": 1, "op": "upsert", "kind": "content", "id": "sha256:…", "at": "2026-12-01T10:00:00Z",
 "by": "tct/2.0.0", "data": { … full current state of the object … }}
```

- `op` is `upsert` or `tombstone` (logical removal; files are never deleted by a record op).
- **Last write wins** per `(kind, id)` in file order.
- **Compaction** rewrites a shard with one line per live id: write `<xx>.jsonl.tmp`, `fsync`,
  atomic replace. Runs when a shard has more than 2× superseded lines, never while a writer holds
  it (the daemon is the single writer).
- **Crash safety**: append is one `write()` of a complete line followed by flush; a truncated last
  line is ignored and reported on the next open.
- **Sync conflict copies** (`docs/3f (conflicted copy).jsonl`, `docs/3f-PC-NAME.jsonl`) are detected
  on open, merged by last-write-wins on `at`, and the copy is moved to `.tct/bin/` — never silently
  dropped.

Field-level content (provenance, levels) is defined in [Document state](document-state.md); graph
objects in [Knowledge model](knowledge-model.md).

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

## Trash (`.tct/bin/`)

- A plan's `trash` op moves the file to `.tct/bin/<batch_id>/<original relative path>`; the batch
  manifest `.tct/bin/<batch_id>/manifest.json` records original paths, `content_id`s, plan id, date,
  reason.
- Restore = an undo of that plan, or `tct restore <batch_id> [path]`.
- **Purge** (`tct purge [--older-than 30d] [batch_id]`) is the only deletion in the product: user-only,
  confirmed, journaled in history. No MCP tool can purge.
- On a different volume (rare: `.tct/` is in the directory), trashing falls back to copy + verify
  hash + remove source, journaled.

## Local state

*Accepted — ADR-26 (implemented in Phase 29).*

```text
<user data dir>/telcontar/            %LOCALAPPDATA%\telcontar\ · ~/.local/share/telcontar/
├── kbs/<kb_id>/
│   ├── state.db                      SQLite: operational state, file inventory, FTS5, jobs
│   ├── graph/                        graph engine files
│   ├── cache/text/<xx>/<content_id>  extracted text and fragments
│   └── kb.json                       last known root path(s) of the base, last open time
├── models/                           local inference weights (tct models pull)
├── daemon/                           pid, socket name, logs
└── config.toml                       user settings (language, routing, runtime choice)
```

- Resolved with `platformdirs`; the whole root is overridable by `TCT_HOME` (tests must set it —
  see the CLAUDE.md rule on never leaking into real user folders).
- Portable mode puts `kbs/<kb_id>/` content in `<directory>/.tct/local/` instead. Refused when the
  path is detected as synced or remote: OneDrive / SharePoint (path under a `OneDrive*` root or
  `Files On-Demand` attributes on Windows), Dropbox (`.dropbox` marker in an ancestor), UNC or
  mapped network drive.
- Everything here is rebuildable: `tct rebuild [--graph|--index|--all]` reconstructs from `.tct/`
  without model cost.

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

## Constraints kept for later features

- **Nested bases (MEC-20, desirable, after 2.0).** A scan stops at a subfolder that holds its own
  `.tct/`; the parent records it as a sub-base reference. Nothing more in 2.0.
- **Remote sources (annex C, after 2.x).** The core reaches files only through a `Source` interface
  (list items, read content and metadata, fingerprint per version, declared write capabilities). The
  file system is the only implementation in 2.0.
