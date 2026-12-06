# 1.x fixture (`sirh-S/`)

A real telcontar 1.x directory state, used by the Phase 30 migration (`tct migrate`) tests.
`sirh-S/` is the `Projet SIRH` tree as 1.x left it: the tree itself, `.organizer/`
(registry, undo journal, plans, events, archive log, egress log, memory, graph),
`_quarantine/`, and the root `INDEX.md` / `manifest.json` / `SUMMARY.md`.

Absolute paths inside the state files all start with `/home/demo/Projet SIRH`
(the fixed text that replaced the temp root used at generation time). A test that needs a
usable copy copies `sirh-S/` and rewrites that prefix.

## Source

- Corpus: `tests/fixtures/corpora/sirh-S` (corpus `sirh`, size S, seed 42, generator version 3).
- `ground_truth.json.gz` sha256: `a5aae03210f66f22478cf3eccf972e7858bcbc4e9d55c08f94f6ac243761dd22`.
- 1.x code: telcontar commit `f5eeae159dfa167cff36cede0f53221a6d4820ec` (HEAD when generated;
  the 1.x tools were frozen at that point). Profile `is_it_project`.
- Produced by `generate.py`, which calls `server.tools` directly. No LLM, no env, no config.

## What the state contains

- 136 recorded documents (all documents except the 8 unrecordable ones and the 6 exact-duplicate
  copies): 133 `active`, 2 `quarantined` (superseded versions), 1 `archived` (a superseded version).
  The 8 unrecordable documents (3 encrypted, 3 corrupt, 2 without text) stay in the tree, unrecorded.
- `_quarantine/`: 16 files = 7 clutter files, 6 exact-duplicate copies (never recorded, because the
  registry is keyed by checksum), 2 quarantined versions, 1 archived version.
- 22 events, 2 memory notes, 1 archive entry, 3 egress entries, 4 plans (3 quarantine plans, 1 archive + memory plan).
- Entities: authors with role `author`, other people and organisations with role `mentioned`
  (kinds `person` / `org`).
- The 3 same-name `Thumbs.db` files sit in 3 separate plans, because 1.x picks the quarantine
  name when an op is proposed and two same-name ops in one plan collide.
- Empty folders of the corpus are not kept (git cannot store them).

## Regenerate

`generate.py` called the 1.x `server.tools` and was deleted with the 1.x code in Phase 31 (AF2).
To regenerate, check out the tag `g0-spikes` (the last commit before the removal) and run:

    uv run python tests/fixtures/organizer-1x/generate.py [output_dir]

The output is not byte-deterministic (plan ids, timestamps). Do not regenerate without a reason;
commit the result once. The fixture is excluded from pre-commit hooks and has `-text` in
`.gitattributes`, so its bytes stay as generated.
