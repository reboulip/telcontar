# Spec — Migration from 1.x

Covers Q-24, MEC-01, and the inventory of the specification (section 10). Implemented in Phase 30;
graph and events parts completed in Phase 34.

## Trigger

- `tct migrate [dir] [--dry-run]`, or automatically proposed when a 2.x client opens a directory
  that has `.organizer/` and no `.tct/` (the CLI asks; the MCP server returns `migration_required`
  with the command to run; the app shows a button).
- Idempotent: a second run on a migrated directory does nothing. Resumable after interruption
  (per-step markers in `.tct/journal/`).
- **Non-destructive**: `.organizer/` is left untouched; at the end it is renamed
  `.organizer.migrated-YYYYMMDD/` (a rename, not a deletion) and excluded from scans. The user may
  trash it later with a plan.

## Mapping

| 1.x item | 2.x target | Rule |
|---|---|---|
| `.organizer/registry.json` (`DocumentRecord`: checksum, path, title, type, summary, provenance, date, entities, attributes, status, first_seen, last_analyzed) | `.tct/records/contents/` + `docs/` | one content record per checksum (`content_id = sha256:<checksum>`), one document record per path with a new `doc_id`; each field gets provenance `source: migrated_1x`, `producer: telcontar-1.x`, `confidence: 0.6`, `at: last_analyzed`; level computed (usually L2/L3) — the rescan then fixes the file axis |
| `status: quarantined` | quarantine marker | reason `migrated_1x` |
| `status: archived` | record kept, file-axis from rescan | archive entries give the archive location |
| `type` not in the 2.x profile | kept, flagged | `type` field marked `stale` with reason `profile_mismatch` |
| `entities` (`{name, role, kind}`) | Person/Organisation entities + `AUTHOR_OF` / `MENTIONED_IN` relations, `status: proposed` | Phase 34 projects them into the graph; Phase 30 stores them in `graph/entities.jsonl` / `relations.jsonl` |
| `_quarantine/` (QUARANTINE_DIR) and its contents | `.tct/bin/migrated-1x/<original relative path>` | moved by a **migration plan** shown to the user (preview, approval, journaled, undoable); original paths taken from the undo journal where known. As built (Phase 32): the files land in `.tct/bin/migrated-1x/_quarantine/<path>`, and the original path is kept in each op's reason and the manifest `why` (see [Implementation](#implementation-phase-30)) |
| `.organizer/journal.jsonl` (undo) | `.tct/journal/legacy/journal-1x.jsonl` (copied) + one history entry | 1.x ops are not undoable from 2.x; the history says so |
| `.organizer/plans/` | `.tct/journal/legacy/plans/` (copied) | reference only |
| `.organizer/archive.jsonl` | history entries (`kind: archived_1x`) | |
| `.organizer/events.jsonl` (project events) | `graph/events.jsonl`, `status: proposed`, source `migrated_1x` | |
| `.organizer/graph.json` | dropped | rebuilt from records |
| `.organizer/memory.md` | `.tct/memory.md` | copied verbatim |
| `.organizer/egress.jsonl`, `tokens.jsonl`, `llm-debug.jsonl` | `.tct/journal/legacy/` (copied) | not imported into the 2.x ledgers |
| `.organizer/sessions/` | dropped | sessions are the runtimes' business now |
| `INDEX.md`, `manifest.json`, `SUMMARY.md` at the root | left in place, recorded as documents (type `generated_1x`), excluded from analysis | a later health check may propose trashing them |
| 1.x profile in use | the matching converted built-in profile; a custom TOML is converted to `.tct/profile.md` | `tct profile convert` |
| `~/.telcontar/` user config (endpoint, model, keyring entry) | user `config.toml` for the embedded runtime | key stays in the keyring; only names migrate |

## Steps

1. Read and validate `.organizer/` (report unreadable files; continue with the rest).
2. Create `.tct/` (`kb.toml` with `migrated_from = "1.x"` and the source telcontar version if
   known).
3. Import records, entities, events, memory; copy legacy logs.
4. Scan the directory (file axis), reconcile with imported records.
5. Propose the `_quarantine/` → trash plan; apply only on approval.
6. Rename `.organizer/`; write one history entry summarising counts.

## Implementation (Phase 30)

*Implemented in `telcontar.core.migration` (a pure reader: no write, no import of `server`),
`telcontar.core.commands.migrate` (`kb.migrate`) and `telcontar.cli.commands.migrate`
(`tct migrate`). Where this section differs from the table above, this section is what the code
does.*

- **Command.** `kb.migrate {path, dry_run=false, profile=null}` needs no open base. It returns
  `{status, kb_id, root, profile, counts, problems, quarantine_plan, quarantine_moves,
  renamed_to}`; `status` is `preview` (dry run), `migrated`, `resumed` (an interrupted run was
  finished) or `nothing_to_do`. `counts` has `documents`, `quarantined`, `archived`, `entities`,
  `relations`, `events`, `archive_entries` and `skipped`. It raises `invalid_argument` for a folder
  without `.organizer`, for a 2.x base that has no migration marker, and for an unknown profile; and
  `kb_read_only` if another process holds the base. `tct migrate [dir] [--dry-run] [--profile ID]
  [--yes/-y] [--json]` calls it, then (unless dry run or `nothing_to_do`) opens the base and runs
  `kb.scan` (the file axis is reconciled by that scan; the result gets `scan`, its counts), then
  offers the model key copy (below).
- **Trigger.** `migration_required` (exit code 3, `data.path`, hint `Run tct migrate <path>`) comes
  from `kb.open` (also from a sub-folder of the 1.x folder) and from `kb.init` when a folder holds
  `.organizer/` and no `.tct/`. The CLI prints it as an error: it does not yet ask interactively, as
  the Trigger section says it should.
- **Reader.** It reads `registry.json` (keyed by sha256 hex), `events.jsonl`, `archive.jsonl`,
  `journal.jsonl`, `memory.md` and, as a hint, the root `manifest.json` `target`. An unreadable file
  is listed in `problems` and the rest is still read. 1.x stored absolute paths, with `/` or `\`
  (Windows drive and UNC handled, compared without case for Windows paths). The old root is the
  manifest `target` when at least half of the paths are below it, else the longest shared folder
  prefix, cut after the last segment equal to the base folder name. A path not below the root is
  skipped and reported in `problems`, never guessed. Shortcut: when every document sits below one
  sub-folder, no segment carries the base name and there is no manifest, the prefix is too deep and
  those paths are reported.
- **Profile.** `--profile` (a built-in id), else the built-in profile whose document types cover
  the most registry documents, `generic` on a tie.
- **Marker and steps.** `.tct/journal/migration-1x.json` is `{v, steps, kb_id, profile, counts,
  quarantine_plan, quarantine_moves, renamed_to, started}`, with `steps` among `init`, `records`,
  `logs`, `history`, `rename`. It is written before `init_base`, so a run interrupted inside it
  resumes. Every step is safe to repeat (natural keys). After `init_base`, `kb.toml` gets
  `migrated_from = "1.x"`.
- **Records.** One batch, then a sync. Per registry entry, one content record `sha256:<hex>` (its
  size from the file if present, else the existing one, else 0; `ensure` repairs a differing size)
  with the fields `title`, `type`, `summary`, `date`, `author` (the names with role `author`),
  `purpose` (the 1.x `provenance`, renamed) and `attributes_1x`, each with source `migrated_1x`,
  producer `telcontar-1.x`, confidence 0.6, `at` = `last_analyzed` and
  `basis.profile_version = profile.field_version(name)` (`null` for a field the profile lacks). The
  fields sit on the **content** record. One document record per base-relative path is created with
  scan id `migrated-1x`, so its state is `unchanged` until the first scan. A registry status
  `quarantined` sets the `quarantined` marker, which has no reason slot (the table says reason
  `migrated_1x`). Entities are `person:<casefold name>` or `organisation:<casefold name>`;
  relations `AUTHOR_OF` or `MENTIONED_IN` are keyed by (type, role, entity, content id); events are
  `1x-<uuid>` with a `legacy_id`; all with `status: proposed` and `source: migrated_1x`, in
  `graph/*.jsonl` (Phase 34 projects them). Nothing stored is a stale flag: staleness is derived.
- **Logs and history.** `journal.jsonl` becomes `.tct/journal/legacy/journal-1x.jsonl`; the egress,
  tokens and llm-debug logs and `plans/` are copied under `.tct/journal/legacy/`; `memory.md`
  becomes `.tct/memory.md` verbatim and is never overwritten. One `archived_1x` history event per
  `archive.jsonl` line (keyed by checksum and `archived_at`), and one `migration` event with the
  counts and the note that 1.x operations cannot be undone from 2.x (written once).
- **Rename.** `.organizer` becomes `.organizer.migrated-YYYYMMDD` (`-2`, `-3` if taken), retried 4
  times with a short pause. If the OS refuses, the rename stays pending: `problems` says so and the
  next run finishes it (`status` `resumed`).
- **`_quarantine/` is not moved.** `quarantine_moves` lists each file with its destination
  `.tct/bin/migrated-1x/<original relative path>` (taken from the 1.x undo journal and archive log,
  `unknown/<name>` otherwise), and `quarantine_plan` is `pending`.
- **The `_quarantine/` plan** (Phase 32, AG3). The core command `plan.migrate_quarantine` (CLI
  `tct plan quarantine-1x`; user-only, `approval_required` for an `mcp:*` actor) reads
  `quarantine_moves` from `.tct/journal/migration-1x.json` and drafts a plan with one plain `trash`
  op for each file that is still in place, with the reason `1.x quarantine; was: <original
  path>` (cut to 500 characters). It raises `invalid_argument` when the marker lists no file, when
  every file is already gone, or when there are more than 10,000 files. The plan has the core-only
  field `batch` set to `migrated-1x` (no tool can set it), so the trash batch folder is
  `.tct/bin/migrated-1x/` and a file lands in `.tct/bin/migrated-1x/_quarantine/<path>`. The
  destination written in `quarantine_moves` (`.tct/bin/migrated-1x/<original relative path>`) is
  therefore not used: the original path is only in the op reason and the manifest `why`. The plan
  is then previewed, approved (a person is needed unless the mode is `never`: it is a plan of
  `trash` ops) and applied like any other, and `tct undo` works. Nothing writes the marker back:
  `quarantine_plan` stays `pending`.
- **Root generated files.** `INDEX.md`, `manifest.json` and `SUMMARY.md` are not typed
  `generated_1x`: the scan records them as new documents (a later health check can type them).
  In 2.x an index and a manifest are written on demand (Phase 36, AK4: `tct export index manifest`,
  into `.tct/notes/registers/`, or with `--to` into a sub-folder of the base by a plan); the 1.x
  files at the root are not updated, and `SUMMARY.md` has no export. See
  [Repository](repository.md#derived-registers-tctnotesregisters).
- **Idempotence.** A second run on a migrated folder returns `nothing_to_do` and changes nothing.
- **Model settings and key (`tct migrate` only).** The CLI reads `config.env` in the 1.x user
  folder (`~/.telcontar`, `telcontar.core.home.legacy_1x_config_dir()`): `LLM_BASE_URL`, `LLM_MODEL`,
  `LLM_API_VERSION`. The provider id comes from the host of the base URL (`azure`, `mammouth`,
  `openai`, else a slug of the host, else `openai-compatible`). With consent (`--yes`, or an
  interactive prompt; with `--json` and no `--yes` nothing is copied and the result says `pass
  --yes to copy it`), it reads the 1.x key from the keyring (read only), stores it under the 2.x
  provider entry, and writes `[providers.<id>]` (`base_url`, `model`, `api_version` if set, `api =
  "chat_completions"`) into `config.toml` with `update_user_config` (tables merge; comments and other
  keys stay). It never overwrites an existing 2.x entry or key, and leaves the 1.x entry and
  `config.env` untouched; a keyring failure is reported in the result (`model_key.reason`), not
  raised. The copy lives in the CLI because only `core/safety/keystore.py`, `agent/` and `cli/` may
  import the keyring.
- **Ignored folders.** `.organizer` and `.organizer.migrated-*` are always excluded from scans, like
  `.tct`: no `.tctignore` pattern can re-include them.

## Test fixture

*Committed in Phase 30 (`tests/fixtures/organizer-1x/`).* `sirh-S/` is a real 1.x directory state:
the `Projet SIRH` S-corpus tree as 1.x left it, with `.organizer/` (registry, undo journal, plans,
events, archive log, egress log, memory, `graph.json`), `_quarantine/`, and the root `INDEX.md`,
`manifest.json` and `SUMMARY.md`. `generate.py` (deleted in Phase 31) produced it by driving the frozen 1.3
`server.tools` directly (no LLM) on a temporary copy of the corpus; the absolute temporary root is
rewritten to `/home/demo/Projet SIRH`, so a test that needs a usable copy copies `sirh-S/` and
rewrites that prefix. Its `README.md` records the corpus (seed, generator version), the 1.x commit
and the counts.

- **Content.** 136 recorded documents (133 `active`, 2 `quarantined` superseded versions, 1
  `archived`); 16 files in `_quarantine/` (7 clutter files, 6 exact-duplicate copies that 1.x never
  recorded because its registry is keyed by checksum, and the 3 quarantined or archived versions); 8
  documents left in the tree and unrecorded (3 encrypted, 3 corrupt, 2 without text); 22 events, 2
  memory notes, 1 archive entry, 3 egress entries and 4 plans. The quarantine plans are split so
  that the three `Thumbs.db` files get distinct names. Empty corpus folders are not kept (git cannot
  store them).
- **Self-contained on purpose.** It is not an overlay on `tests/fixtures/corpora/sirh-S`: that
  corpus is regenerated whenever its generator changes, and Phase 31 deleted `server/`, so this
  fixture can never be rebuilt. Phase 31 (AF2) deleted `generate.py`, which imported `server`, and
  kept the README (to regenerate the fixture, use the tag `g0-spikes`).
- **Bytes stay as generated.** `.gitattributes` marks the tree `-text` and the pre-commit config
  excludes it, so line endings and checksums are intact; the integrity test
  (`tests/core/test_organizer_1x_fixture.py`) asserts that every active record's checksum equals the
  hash of its file.

## Acceptance criteria

1. Fixture: a committed 1.x `.organizer/` produced by running the 1.3 tools on the small synthetic
   corpus (generated once, before Phase 31 deleted the 1.x code). After migration: every 1.x record
   is present with `migrated_1x` provenance; `tct status` shows no `new` document that 1.x knew.
2. Running the migration twice changes nothing the second time.
3. Interrupting after step 3 and re-running completes correctly.
4. No file outside `.tct/` and `.organizer*` changes without an approved plan.

*Phase 30 acceptance tests (`tests/journeys/test_phase30_acceptance.py`, through `tct migrate`, on
the fixture above; the rest is pinned by `tests/core/test_commands_migrate.py`).* A run interrupted
after the `logs` step and then resumed gives the same `tct status` as a clean run (apart from ids
and times); a second run is `nothing_to_do` (criteria 2 and 3). After the scan, the 24 documents
that 1.x did not know are `new`, no `new` document is one that 1.x knew, and no path under
`.organizer*` is listed (criterion 1).
