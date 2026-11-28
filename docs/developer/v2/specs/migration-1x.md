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
| `_quarantine/` (QUARANTINE_DIR) and its contents | `.tct/bin/migrated-1x/<original relative path>` | moved by a **migration plan** shown to the user (preview, approval, journaled, undoable); original paths taken from the undo journal where known |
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

## Acceptance criteria

1. Fixture: a committed 1.x `.organizer/` produced by running the 1.3 tools on the small synthetic
   corpus (generated once, before Phase 31 deletes the 1.x code). After migration: every 1.x record
   is present with `migrated_1x` provenance; `tct status` shows no `new` document that 1.x knew.
2. Running the migration twice changes nothing the second time.
3. Interrupting after step 3 and re-running completes correctly.
4. No file outside `.tct/` and `.organizer*` changes without an approved plan.
