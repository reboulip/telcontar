# Spec — Migration from 1.x

`tct migrate` turns a folder organised by telcontar 1.x (`.organizer/`) into a 2.x base (`.tct/`). It
keeps what 1.x knew, and changes no document.

*References: Q-24, MEC-01, specification section 10. Code: `telcontar.core.migration` (a pure reader),
`telcontar.core.commands.migrate` (`kb.migrate`), `telcontar.cli.commands.migrate`.*

## Command

`tct migrate [dir] [--dry-run] [--profile ID] [--yes/-y] [--json]` runs `kb.migrate`, then a first scan,
then offers to copy the [model settings](#model-settings-and-key).

`kb.migrate {path, dry_run=false, profile=null}` needs no open base. It returns `{status, kb_id, root,
profile, counts, problems, quarantine_plan, quarantine_moves, renamed_to}`.

| `status` | Meaning |
|---|---|
| `preview` | dry run: nothing written |
| `migrated` | done |
| `resumed` | an interrupted run was finished |
| `nothing_to_do` | already migrated; nothing changed |

- **When it is needed.** Opening or creating a base in a folder that has `.organizer/` and no `.tct/`
  fails with `migration_required` (exit 3) and the command to run. Nothing starts the migration by
  itself, but every facade offers it to a person: a command at a terminal and `tct app` ask "Migrate it now?"
  (default yes) and then go on; the app's Bases screen shows a button; the setup wizard lists it among its
  changes. With `--json` or without a terminal, only the error comes.
- **Refusals.** `invalid_argument` for a folder without `.organizer/`, a 2.x base that was never
  migrated, or an unknown profile. `kb_read_only` when another process holds the base.
- **Profile.** `--profile`, else the built-in profile whose document types cover the most 1.x documents
  (`generic` on a tie).

## What goes where

| 1.x item | 2.x target |
|---|---|
| `registry.json` | one content record per checksum, one document record per path |
| status `quarantined` | the `quarantined` marker |
| a type that the profile does not have | kept; shown as stale (`profile_mismatch`) |
| entities (name, role, kind) | entities, and `AUTHOR_OF` or `MENTIONED_IN` relations, `status: proposed` |
| `events.jsonl` | graph events, `status: proposed` |
| `archive.jsonl` | one `archived_1x` history entry per line |
| `memory.md` | `.tct/memory.md`, copied as it is, never overwriting |
| `journal.jsonl` (undo) | `.tct/journal/legacy/journal-1x.jsonl` |
| plans; egress, token and LLM debug logs | copied under `.tct/journal/legacy/`, for reference only |
| `_quarantine/` | the trash, by [a plan](#the-_quarantine-folder) |
| `INDEX.md`, `manifest.json`, `SUMMARY.md` | left in place; the scan records them as new documents |
| `graph.json`, `sessions/` | not taken |
| `~/.telcontar/` settings and key | offered by [the CLI](#model-settings-and-key) |

- **Fields.** `title`, `type`, `summary`, `date`, `author`, `purpose` (the 1.x `provenance`, renamed) and
  `attributes_1x` go to the content record. Each has the source `migrated_1x`, the producer
  `telcontar-1.x`, the confidence 0.6 and the date `last_analyzed`.
- **1.x operations cannot be undone from 2.x.** The history says so.
- **Paths.** 1.x stored absolute paths, Windows or POSIX. The old root is the `target` of `manifest.json`
  when at least half of the paths are under it, else the longest shared folder prefix, cut after the last
  segment that has the name of the base folder. A path outside the root is skipped and listed in
  `problems`, never guessed.
- **Known limit.** When every document is in one sub-folder, no segment has the name of the base and
  there is no manifest, the prefix is too deep: those paths are listed in `problems`.

## Steps

1. Read `.organizer/`. A file that cannot be read goes to `problems`, and the rest continues.
2. Create `.tct/`, with `migrated_from = "1.x"` in `kb.toml`.
3. Write the records in one batch.
4. Copy the logs and the memory.
5. Write the history: the archive entries, and one `migration` event with the counts.
6. Rename `.organizer/` to `.organizer.migrated-YYYYMMDD` (`-2`, `-3` if taken).

- **Interruption.** `.tct/journal/migration-1x.json` records the steps done (`init`, `records`, `logs`,
  `history`, `rename`). Each step is safe to repeat, so the next run finishes the work.
- **Rename refused.** It is tried 4 times, then stays pending: `problems` says so, and the next run
  finishes it.
- **Nothing is deleted.** The renamed folder can go to the trash later, by a plan. Scans always ignore
  `.organizer` and `.organizer.migrated-*`.

## The `_quarantine/` folder

The migration does not move it. It lists its files in `quarantine_moves`, and `tct plan quarantine-1x`
(`plan.migrate_quarantine`, user only) drafts the plan: one `trash` operation for each file still in
place. The plan is reviewed, applied and undone like any other.

- A file lands in `.tct/bin/migrated-1x/_quarantine/<path>`. The destination written in
  `quarantine_moves` is not used.
- The original path, from the 1.x undo journal, is in the reason of the operation (`1.x quarantine; was:
  <original path>`) and in the manifest of the trash.
- `invalid_argument` when no file is listed, when all are gone, or above 10,000 files.
- The migration file keeps `quarantine_plan: pending`, even after the plan is applied.

## Model settings and key

`tct migrate` reads the 1.x `config.env` (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_VERSION`) and proposes to
copy it.

- It asks at a terminal; `--yes` accepts. With `--json` and no `--yes`, nothing is copied and the result
  says so.
- The key goes from the 1.x keyring entry to the 2.x one. `[providers.<id>]` is written in `config.toml`
  with `api = "chat_completions"`. The id comes from the host of the URL: `azure`, `mammouth`, `openai`,
  else a slug of the host.
- An existing 2.x entry or key is never overwritten. The 1.x entry and `config.env` stay as they are.
- A keyring failure is in the result (`model_key.reason`), not an error.

This is in the CLI, because only `core/safety/keystore.py`, `agent/` and `cli/` may import the keyring.

## Test fixture

`tests/fixtures/organizer-1x/sirh-S/` is a real 1.x folder: the small `sirh` corpus as 1.3 left it, with
`.organizer/`, `_quarantine/` and the files generated at the root. The 1.3 tools made it, without a
model. Its `README.md` records the seed, the commit and the counts.

- **It cannot be made again from `develop`:** the 1.x code is gone. The generator is at the tag
  `g0-spikes`. This is why it does not depend on `tests/fixtures/corpora/sirh-S`, which changes with the
  corpus generator.
- **Its absolute root** is `/home/demo/Projet SIRH`. A test copies the folder and rewrites that prefix.
- **Content:** 136 recorded documents (133 active, 2 quarantined, 1 archived); 16 files in `_quarantine/`
  (7 clutter files, 6 exact copies that 1.x never recorded, 3 quarantined or archived versions); 8
  documents not recorded (3 encrypted, 3 corrupt, 2 without text); 22 events, 2 memory notes, 1 archive
  entry, 3 egress entries and 4 plans.
- **Its bytes stay as generated:** `.gitattributes` marks it `-text`, and the pre-commit hooks skip it.
  `tests/core/test_organizer_1x_fixture.py` checks every checksum.

## Acceptance criteria

1. After the migration of the fixture, every 1.x record is present with the source `migrated_1x`, and
   `tct status` shows no `new` document that 1.x knew.
2. Running the migration twice changes nothing the second time.
3. Interrupting after step 3 and re-running completes correctly.
4. No file outside `.tct/` and `.organizer*` changes without an approved plan.

*Tests: `tests/journeys/test_phase30_acceptance.py` through `tct migrate`; the rest in
`tests/core/test_commands_migrate.py`.*
