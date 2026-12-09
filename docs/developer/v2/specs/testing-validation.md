# Spec — Testing, validation and synthetic corpora

Covers the specification's test-pruning comment (section 11), the milestones of the roadmap
sketch, INT-03, and ADR-22. The corpus factory is built in Phase 28; every later phase adds its
acceptance scenario on top.

## Test strategy

The 1.x suite (≈ 1,230 tests) was deleted with the 1.x code in Phase 31 (2026-12-06) — it tested
code that no longer exists. The 2.x suite is built with a different shape: fewer redundant unit tests, more
journey-level tests, high coverage kept.

| Layer | What | Where | Runs |
|---|---|---|---|
| Core unit tests | invariants of each core module (state transitions, provenance, plan checks, path guards, record files) — property-based where it pays (Hypothesis) | `tests/core/` | every commit (`/test-select`) |
| Contract tests | the MCP surface: annotations, schemas, errors, pagination, fallbacks; the IPC protocol; the CLI `--json` schemas | `tests/contract/` | every commit |
| Journey scenarios | each workflow end to end on a synthetic corpus with the scripted runtime | `tests/journeys/` | every commit (small corpus), nightly (medium) |
| Benchmarks | accuracy, cost, latency on medium/large corpora; produce a report | `benchmarks/` | on demand, and at each gate |
| View tests | component tests of the shared views in both adapters | `views/` (JS toolchain) | CI job |
| Runtime checks | real runtimes driving the server | manual checklists + scripted opencode / Claude Code headless where possible | at gates |

Targets: core line coverage ≥ 90 %, overall ≥ 85 % (CI gate from Phase 31; see
[Coverage gate](#coverage-gate-and-the-slow-mcp-tests)). Full-suite runtime
stays under 3 minutes; slow scenarios are marked `@pytest.mark.slow` and run nightly (no scheduled
workflow exists yet: run them with `pytest -m slow`).

**Test isolation.** Every test runs with `TCT_HOME` pointing to a temporary directory (autouse
fixture), the 2.x equivalent of `_isolated_user_config_dir`. The journeys (`tests/journeys/`) go
further: they also move the home directory and the XDG and Windows data folders into a fake home,
and check after each journey that nothing named telcontar appears there and that the real user data
folders are unchanged. There is no session-wide CI check yet: a person running the 1.x app at the
same time would make it fail for a reason that has nothing to do with the tests.

**Windows x64 and ARM64.** `.github/workflows/ci-windows.yml` runs `tests/core`, `tests/daemon`,
`tests/mcp` and `tests/contract` on `windows-latest` and on `windows-11-arm` (D-14), then a smoke
test: `tct --version` and an import of `magika`, `onnxruntime` and `markitdown`. A uv constraint
(`magika<0.6.3`, `[tool.uv] constraint-dependencies`) lets ARM64 resolve an `onnxruntime` that has a
`win_arm64` wheel; drop it when markitdown allows a magika that lifts the pin. `uv.lock` holds one
`onnxruntime` for all platforms, so `[tool.uv] required-environments` asks for a Windows ARM64
resolution (Python below 3.15); the lock then has onnxruntime 1.32, which the first ARM64 job lacked
at install. `_convert` turns an
`ImportError` of markitdown into `TctError(internal)`, and `_parse` re-raises a `TctError`, so a broken
install does not mark documents corrupt. The x64 job ran the daemon and MCP suites green; the ARM64 job result was
not known when this was written.

### Daemon acceptance

`tests/daemon/test_acceptance.py` holds the Phase 31 acceptance of the daemon (POC-6 scenarios):
S2 five clients at once get one daemon; S5 two real `tct scan` processes and one MCP `kb_scan` on
one base, with no lock error (`job_running` is the stable answer); S6 a client killed mid-scan does
not stop the job; S9 the daemon outlives the process that started it (the Windows kill-on-close Job
Object variant is in `test_windows.py`); S10 a daemon `SIGKILL`ed mid-scan is replaced by one that
resumes the scan, with one scan in the history. S1, S3 and S4 stay measurements. S7 (idle stop) is
in `test_lifecycle.py` and S8 (access control) in `test_endpoint.py` and `test_windows.py`; the
other-user part of S8 stays a manual check at Gate G2 (see
[Daemon & CLI](daemon-cli.md#acceptance-criteria)).

### Coverage gate and the slow MCP tests

The Linux job of `ci.yml` runs `pytest --cov --cov-report=`, then two gates: `coverage report
--fail-under=85` (overall) and `coverage report --include="telcontar/core/*" --fail-under=90`.
`[tool.coverage.run]` in `pyproject.toml` counts the daemon and the MCP facade, which run in child
processes: `patch = ["subprocess"]`, `parallel = true` and `sigterm = true` (a daemon stopped by
`SIGTERM` still writes its data). `telcontar/daemon/_win32.py` is omitted: only the Windows job runs
it. Before child processes were counted the baseline was 89.6 % overall and 97.6 % for the core.
A second CI step runs `pytest tests/mcp -m slow`: the startup gate of the facade and
`tests/mcp/test_sdk_v1_client.py`, an SDK 1.28 client with its own `pyproject.toml` and lock
(`tests/mcp/client_v1/`), started with `uv run --project`. It needs `uv` and the network, and is
skipped without `uv`.

### Daemon file watching

`tests/daemon/test_watcher.py` runs the watcher on a real folder, with a short debounce. Its tests
check that a burst of writes is one batch and one scan; that an auto scan does not trigger another
(`.tct/` is filtered out); that changes inside `.tct/` are ignored; that a rename is seen and the
scan finds the new name; that `auto_scan = false` in `kb.toml` marks the base dirty and starts no
scan; that a watcher that fails (an injected failure, the way the overflow path is tested) marks
the base dirty, scans and is started again; that a second batch during a scan makes one more scan;
and that a running daemon rescans a changed base with no client asking. The real Windows watching is
exercised only by `ci-windows.yml`.

### MCP facade startup

`tests/mcp/test_server.py` checks the `tct mcp` facade through a real stdio client and a real
daemon. The tests are: instructions at most 1,200 characters in each language; every tool declares
annotations and an output schema; the nine tools and four resource templates of the read surface are
listed with their annotations; a call relays to the daemon, with the base named (by id or by root
path) or taken from the current folder; a base is created, scanned, listed in pages, read and its
text logged (one `egress` row for the `mcp:` actor); a running job is cancelled and an unknown one
is `job_not_found`; resources return the same JSON as the tools; a subscriber hears about a
finished scan in both protocol eras (`listen` and `resources/subscribe`); structured errors; a
read survives a daemon restart; an import-hygiene test
(importing `telcontar.mcp.server` loads no engine, `duckdb`, `markitdown`, `onnxruntime`, `magika` or
`pypdf`); and the first answer comes in under 3 s with no daemon started. The slow test
`test_twenty_starts_stay_near_the_budget` gates the median under 2 s and the worst under 3 s. The
budget in the spec was 1.5 s, and the median missed it on the dev host (1.4 to 1.6 s, 0.95 s of it the
SDK import). At gate G2 (2026-12-08) the budget was amended to these gates: median under 2 s, worst
under 3 s. Measured at G2: median 1.2 to 1.3 s on the Windows ARM64 laptop; 5.2 to 6.2 s (worst 11 s)
on a slow managed x86 PC, which is accepted as a property of that machine.

## Synthetic corpus factory

Package: `benchmarks/corpusgen/` (dev/test dependency group only; never shipped). Deterministic:
same seed + same version → byte-identical files (fixed timestamps in Office metadata, fixed PDF
creation dates, sorted zip entries).

### Corpora

| Corpus | Domain | Language | Profile | Sizes |
|---|---|---|---|---|
| `sirh` | IS/IT project (an HR information system rollout: work packages, steering committees, suppliers) | French (main), some English | `is_it_project` | S 150 · M 2,000 · L 10,000 |
| `household` | personal files (bills, contracts, health, taxes, travel, school) | English | `personal_files` | S 150 · M 2,000 |
| `labo` | research group bibliography and drafts | German and English | `research_papers` | S 150 · M 2,000 |

S is committed under `tests/fixtures/corpora/` (≈ 10–20 MB budget, about 9 MB today; at most 1 MB
per file). M and L are generated on demand into a gitignored cache. Counts are exact and cover
documents only: clutter files (`Thumbs.db`, lock files) come on top. S is **not** a subset of M or L:
the sizes share one world and draw their own documents, so a held-out set taken from M never holds
a document of S.

A second committed fixture, `tests/fixtures/organizer-1x/sirh-S/`, is a real 1.x directory state
(tree, `.organizer/`, `_quarantine/`) for the migration tests. It is not a corpus: it is generated
once by the frozen 1.3 tools and never regenerated (see
[Migration from 1.x](migration-1x.md#test-fixture)).

### Layout and commands

```text
<root>/<corpus>-<size>/
├── ground_truth.json.gz   gzipped JSON: the plain file passes the 1 MB cap
├── tree/                  the documents
└── .corpusgen-complete    written last; generator version, seed, source fingerprint
```

`<root>` is `tests/fixtures/corpora/` for committed S corpora, otherwise
`benchmarks/.cache/corpora/` (directory name `<corpus>-<size>-s<seed>`). A corpus is built in a
temporary directory and renamed into place; a folder without the marker is never replaced, and a
cached corpus is rebuilt when the generator sources or writer libraries change. The marker of a
committed corpus carries no source fingerprint: a test regenerates S and compares the bytes, so a
change of the generator needs `--update-fixtures` for each corpus.

```bash
uv run python -m benchmarks.corpusgen --corpus sirh --size M [--seed 42] [--jobs 2] [--force]
#   --out <root>        write to <root>/<corpus>-<size>/
#   --update-fixtures   rewrite the committed S corpus
#   --manifest-only     ground truth only, no files; content_id is then not a file hash
```

In Python: `benchmarks.corpusgen.cache.ensure_corpus(name, size, seed)` and
`load_ground_truth(path)`. Without the package, the ground truth reads with the standard library:
`json.load(gzip.open(directory / "ground_truth.json.gz", "rt", encoding="utf-8"))`. Tests never
mutate a generated corpus: they copy it with `tests/support/corpora.py::copy_corpus`, which also
restores modification times and empty folders (git keeps neither). The libraries live in the
`corpus` dependency group, included in `dev` and `test`. `benchmarks.corpusgen` never imports
`telcontar`.

### Content generation

- A **world model** per corpus (seeded): organisations, people with roles and name variants,
  concepts and acronyms, a timeline of events (milestones, decisions, deliveries), work packages /
  life domains / research topics.
- Documents are rendered from templates filled from the world model, with paragraph banks per
  language for body text (written once, committed; optionally drafted with an LLM offline, then
  frozen — generation itself never calls a model).
- Formats: `.docx`, `.pptx`, `.xlsx`, `.pdf`, `.md`, `.txt`, `.eml`, `.csv`, images without text
  (`.png`, for "nothing to extract"). No `.msg`: no practical writer library.
  Writers: python-docx, python-pptx, openpyxl, reportlab, the stdlib e-mail and `zlib` modules.
- One module per corpus (`corpora/<name>.py`) and its frozen text bank (`banks/<name>.toml`).
  `household` and `labo` are data only: world, templates and texts are in the bank and
  `corpora/generic.py` builds them. `household` is British English; `labo` is about 65 % German
  and 35 % English. Personal data is fictitious: `.example` domains, reserved phone ranges, mod-97
  valid IBANs of a non-existent bank.

### Determinism

Each document draws from its own stream, seeded by `sha256(seed:corpus:key)`. OOXML packages are
repacked with sorted entries and fixed zip timestamps, and their `docProps` are rewritten; PDFs use
reportlab's invariant mode with the document's own creation date. Byte identity holds for one
generator version and one set of library versions on the same zlib build.

### Extraction notes (markitdown 0.1.6, as used by 1.x)

- There is no `.eml` converter: the raw message comes back, so the 8bit body is readable but
  non-ASCII headers stay RFC 2047 encoded. The 2.x extractor needs its own `.eml` handling.
- Its charset guess can decode BOM-less UTF-8 French as another code page, so the generator writes
  `.md`, `.txt` and `.csv` with a byte-order mark. The 2.x extractor should try UTF-8 first.
- Its CSV converter splits on commas only. A `;`-separated file keeps its text but loses every
  cell after a decimal comma or a thousands separator. The generator therefore writes English CSV
  files with `,` and keeps commas out of `;`-separated ones. The 2.x extractor must detect the
  delimiter.

### Planted phenomena (each one recorded in the ground truth)

`phenomena.py` plants them; `phenomena_summary` counts each one, and a test recomputes every count
from the rest of the manifest. Counts in an S corpus (M scales most of them by 13):

| Phenomenon | Summary key (S) | Recorded as | Exercises |
|---|---|---|---|
| exact duplicates (same bytes, other folder/name) | `exact_duplicate` (6) | `duplicate_of`, bundle | file axis, bundles |
| near-duplicates (minor edits) | `near_duplicate` (6) | `near_duplicate_of`, bundle | MinHash candidates |
| version families (`v1`, `final2`, dated names) with "cancels and replaces" sentences, chains of 3–4 | `version_family` (5), `superseded_version` (12) | `version_of`, `supersedes`, bundle; knowledge units on the latest only | supersedes relations |
| contradicting decisions across documents | `contradiction` (4) | `contradictions`, `contradicts` | contradictions |
| decisions replaced by a later one, and questions (`sirh` only) | `question` (24), `replaced_decision` (9) | `questions` with `superseded_sources` | dialogue |
| title slides, near-empty trailing pages | `title_slide`, `trailing_poor_fragment` | `fragment_list[].poor` | poor-fragment merge |
| the same slide reused in several decks | `fragment_reuse` (4–6) | `reuses_fragment` | fragment reuse |
| multi-topic decks | `composite_deck` (3) | `template: composite_deck` | composite documents |
| Office/PDF metadata wrong or default ("User") | `wrong_metadata` (10) | `embedded_metadata_wrong` | L1 pre-qualification, provenance weights |
| Purview-like labels (`MSIP_Label_*`, OOXML) | `sensitivity_label` (12) | `sensitivity` | MEC-16 |
| personal data (names, e-mails, phones, IBANs) | `personal_data_document` | `pii` | PII detection |
| password-protected / corrupt files | `encrypted_file` (3), `corrupt_file` (3) | `expected_failure` | `failed` marker |
| a messy tree: root dumps, "Nouveau dossier (2)", generic names, empty folders, `Thumbs.db`, `~$` files | `root_level_file` (7), `stray_folder_file` (12), `empty_dir` (3), `clutter_file` (7) | paths, `empty_dirs`, `clutter` | taxonomy, ventilation |
| very long paths (> 260 and > 400), forbidden characters, reserved names, trailing dot/space, case collision | `plan_check_case` (15) | `plan_check_cases` | plan checks |
| image files with no text | `text_free_file` | `has_text: false` | "nothing to extract" |

- Password-protected files are frozen assets (`assets/protected/`, built once by
  `make_protected.py`: encryption is not reproducible). A corpus holds at most six, so M has six.
- Long, forbidden and reserved names are never committed. `hostile.apply_hostile_overlay(tree,
  truth)` creates them in a working copy, on POSIX only.
- Planted facts use sentences of their own. Knowledge units drawn from the ordinary templates are
  not asserted consistent with one another, so a contradiction detector's precision on them is not
  measured by `contradictions`.
- The hidden 1.x-style `_quarantine/` migration variant is not built here; the migration item
  builds it.

### Ground truth manifest

`<corpus>/ground_truth.json.gz`, validated against `benchmarks/corpusgen/schema.json` (JSON Schema
2020-12, no additional properties) and checked for dangling references. A document's key is its
path relative to `tree/` (POSIX, NFC); a fragment reference is `<path>#<locator>`.

```json
{"corpus": "sirh", "size": "S", "seed": 42, "generator_version": "1.0",
 "profile": "is_it_project", "manifest_only": false,
 "world": {"theme": "…", "period": ["2025-09-01", "2026-11-20"], "main_actors": ["p:…"],
   "people": [], "organisations": [], "concepts": [], "events": [], "work_packages": [],
   "relations": [{"kind": "LEADS", "from": "p:…", "to": "wp:2", "valid_from": "…",
                  "valid_to": null}],
   "taxonomy": ["governance/steering"]},
 "documents": [{"path": "…", "content_id": "sha256:…", "size_bytes": 38211, "format": "docx",
   "type": "releve_de_decision", "generic_type": "minutes", "template": "copil_minutes",
   "language": "fr", "category": "governance/steering", "date": "2026-03-12", "title": "…",
   "authors": ["p:…"], "fs_mtime": "2026-03-14T19:02:00Z",
   "embedded_metadata": {"title": "…", "author": "…", "created": "…", "modified": "…",
                         "last_modified_by": "…"},
   "embedded_metadata_wrong": [], "sensitivity": null,
   "pii": [{"kind": "email", "value": "…", "fragment": "…#section=1"}],
   "mentions": [{"entity": "p:…", "kind": "person", "surface": "Mme …",
                 "fragment": "…#section=1"}],
   "fragment_list": [{"locator": "section=1", "words": 8, "poor": true,
                      "merged_into": "section=1.1"}],
   "fragments": 9, "expected_failure": null, "has_text": true, "value_class": "reference"}],
 "relations": [{"kind": "supersedes", "from": "<newer path>", "to": "<older path>"}],
 "bundles": [{"id": "b1", "members": [{"doc": "…", "role": "canonical"},
                                      {"doc": "…", "role": "superseded"}]}],
 "contradictions": [{"ku_a": "ku:…", "ku_b": "ku:…", "concept": "c:…"}],
 "knowledge_units": [{"id": "ku:…", "type": "decision", "statement": "…", "about": ["c:…"],
   "decided_by": ["p:…"], "date": "…", "validity": "in_force", "fragment": "…#slide=12"}],
 "questions": [{"q": "…", "answer": "…", "sources": ["…#slide=12"], "superseded_sources": []}],
 "phenomena_summary": {}, "empty_dirs": [],
 "plan_check_cases": [{"target": "…", "violations": ["path_too_long"]}],
 "clutter": [{"path": "Notes/Thumbs.db", "kind": "system_file", "size_bytes": 1024,
              "content_id": "sha256:…", "fs_mtime": "2026-11-20T08:00:00Z"}]}
```

- `type` is a document type id of the profile; `generic_type` is the neutral type of the `generic`
  profile. `category` is one of `world.taxonomy` (its first segment is the level-1 category).
- `kind` of a mention: `person`, `organisation`, `date` (the entity is then the ISO date); of a
  personal datum: `email`, `phone`, `iban`, `person`.
- `relations.kind`: `duplicate_of`, `near_duplicate_of`, `version_of`, `supersedes`,
  `complements`, `contradicts`, `reuses_fragment`. Bundle roles: `canonical`, `complementary`,
  `superseded`, `duplicate`.
- `expected_failure`: `null`, `encrypted`, `corrupt`. `value_class`: `reference`, `useful`,
  `contextual`, `no_value`.
- `clutter.kind`: `system_file`, `lock_file`. Plan-check violations: `path_too_long`,
  `path_too_long_sharepoint`, `forbidden_character`, `reserved_name`, `trailing_dot_or_space`,
  `name_collision`.
- A password-protected or corrupt file has `language`, `date` and `embedded_metadata` null and no
  fragments.
- `fragment_list` holds the native fragments with their body words; `fragments` is the count after
  poor ones are merged. Facts point at the native locator; `merged_into` gives the fragment that
  absorbs a poor one.

### Locator grammar

| Locator | Format | Rule in the generator |
|---|---|---|
| `slide=N` | pptx | 1-based slide |
| `page=N` | pdf | 1-based page |
| `section=N[.M]` | docx, md | dotted ordinal of headings of level 1 and 2 |
| `sheet=<name>` | xlsx, csv | a CSV's sheet is always `sheet=csv` (no file name in an id) |
| `sheet=<name>,rows=a-b` | xlsx, csv over 200 rows | blocks of 200 spreadsheet rows, header included |
| `msg=1` | eml | one message per file |
| `block=N` | txt | about 1,500 words, cut between paragraphs |

A poor fragment (under 30 words of body text, heading excluded) merges into the next one; a
trailing poor fragment, which has no next one, merges into the previous one. The generator keeps
every fragment either under 22 or over 45 words, so a token-based count agrees.

### Mutation scripts

`benchmarks/corpusgen/mutate.py` applies a seeded mutation set to a working copy and returns the
file-axis state each file must then have, for the Phase 29–30 acceptance tests: copy, scan,
mutate, scan, compare.

```bash
uv run python -m benchmarks.corpusgen.mutate <corpus dir> <work tree> [--seed 1] [--set default]
```

In Python: `mutate.apply_mutations(tree, corpus_dir, seed, mutation_set)`, in place, on an
untouched copy (the product may already have added `.tct/`). It refuses a tree inside the
committed or cached corpora unless forced. Sets: `default` (move, rename, modify, delete, copy,
add, one `.tctignore` folder), `relocations`, `contents`.

| Operation | Expected state (ADR-24) |
|---|---|
| move, rename | `moved`, with `from` |
| modify (re-rendered with one change, later mtime) | `modified` |
| delete | `missing` |
| copy | the copy is `new`; copy and source are `duplicate` |
| add | `new` |
| `.tctignore` entry `/<folder>/` | every file of the folder is `ignored` |

A document is touched once, and only documents with unique content are moved, renamed, modified,
deleted or copied, so no case is ambiguous. The result holds `base` (corpus, size, seed, ground
truth hash), `mutation_seed`, `set`, `operations`, `states` (`path`, `state`, `from`, `duplicate`,
`content_id`) and `not_asserted` (clutter files and `.tctignore`).

## Scripted runtime

A deterministic fake MCP client + fake LLM (`tests/support/scripted_runtime.py`) that follows a
skill's steps, answers model questions from the ground truth, and injects a configurable error rate
(wrong type, missed entity, wrong relation) with a fixed seed. It exercises the server, skills'
tool sequences and the core under realistic call patterns, without model cost or flakiness. Real
model quality is out of its scope (and out of CI).

*Implemented so far:* `ScriptedRuntime` has the duplicate-cleanup journey (Phase 32: status, scan,
duplicates, trash plan, preview, apply, with an approval form that is accepted, declined, cancelled
or absent) and `analyse(depth, titles=, selection=, model=)` (Phase 33). `analyse` is the loop of
the `tct-analyse-document` skill with fixed values and no model: `analyze` (a job), the resource
`tct://kb/profile`, then for each item of `analyze(worklist_id)` the calls `doc_text` and
`doc_set_metadata`, until the batch is empty. It returns the job result, the batches, the paths
written and the fragment ids offered. There is no error-rate injection yet.

### Phase 33 acceptance

`tests/mcp/test_phase33_acceptance.py` drives a real `tct mcp` and a real daemon with the scripted
runtime, on copies of the synthetic corpora (titles come from the ground truth, so the search
checks measure the index, not the scripted values):

- **Fragment counts** (`slow`, one run per corpus `sirh`, `household` and `labo`): `doc.text`
  reports the `fragment_count` that the manifest holds for each document, except a document with a
  unit of more than 3,000 words (the fragmenter cuts such a unit in parts, the generator does not).
- **`sirh` at L3:** every batch has the source `fulltext`; the documents reach level L3; every
  fragment read has an `allowed` egress row; a second run offers nothing and logs no new row; five
  ground-truth titles come back in the first five hits of `search`. The warning "used the runtime"
  appears because the tier-0 model is not installed.
- **`household` at L2:** every batch has the source `excerpt`. A document whose required field is
  `embedded` stays at level L1 (an embedded value outranks an excerpt reading, MEC-05; the worklist
  does not ask for it at L2, see
  [ADR-34](../decisions.md#adr-34-analysis-worklist-read-once-budget-and-local-stages)); the others
  reach L2. An L3 run then reads again, with the source `fulltext`.
- **An edited slide** offers one fragment: after a `scan`, only the changed fragment of the deck is
  offered again.
- **Local-only mode:** every document is counted `blocked`, `analyze` writes no egress row, and
  `doc_text` fails with `egress_blocked` (`reason` `local_only`) and one `blocked` row per fragment.
- **A killed daemon** (`slow`): `kb.analyze` on a large base is resumed once by the new daemon, with
  the same job id, and the history has one `analysis.started` event.
- **Real tier-0 weights** (skipped unless `TCT_TEST_MODELS` is set to a `TCT_HOME` that holds the
  weights): the test links that home's `models` folder into a test home with a symlink, analyses a
  small text file and checks that no "used the runtime" warning appears, that `local_cpu_minutes`
  is above 0 and that a `.pii.json` sidecar with `person` spans exists.

## Benchmarks (`benchmarks/run.py`, later `tct bench`)

Each benchmark writes `benchmarks/reports/<name>-<date>.md` (gitignored) and, at gates, a summary
committed under `docs/developer/v2/poc/` or attached to the gate's roadmap note:

| Benchmark | Metrics |
|---|---|
| scan | time cold / warm per size; hashes computed |
| status | file-axis accuracy after mutations (`benchmarks/status.py`, see below) |
| graph | rebuild time, query p50/p95 for the journey query set, disk size |
| tier 0 | accuracy and calibration per task and language; docs/s; peak RAM |
| ventilation | accuracy and decided share per stage; cost per stage |
| bundles | pairwise relation precision / recall / F1 |
| dialogue | answer correctness, source match, superseded-citation count |

### Status benchmark (Phase 30)

`uv run python -m benchmarks.run status` (`benchmarks/run.py` takes the benchmark name: `status` or
`tier0`) runs `benchmarks/status.py`. For `sirh` S with the `default`, `relocations` and
`contents` mutation sets, and `household` S and `labo` S with `default`, it copies the corpus,
initialises and scans the base, applies the seeded mutations, scans again, and compares every path
(its `state` and `duplicate` flag, from `doc.list`) with the mutation oracle. It also records the
`files` counts of `kb.status`. The report goes to `benchmarks/reports/status-<date>.md` (gitignored)
and the exit code is 1 below 100 %. Result at the end of Phase 30: 790 of 790 paths, 100 %. It
imports the helpers of `tests/support`, so it runs from a source checkout only.

The oracle helpers (`sha`, `walk_files`, `make_nothing_racy`, `clutter_never_shares_bytes`,
`assert_the_oracle_hides_no_document`, `compare_with_the_oracle`, `assert_counts_are_the_listing`,
`hashed`) live in `tests/support/oracle.py`. The Phase 29 journey and this benchmark share them.

### Tier-0 benchmark (Phase 33, AH11)

`uv run --extra local python -m benchmarks.run tier0 [--corpus sirh|household|labo] [--size S|M]
[--docs N] [--speed-docs N] [--no-classify]` runs `benchmarks/tier0.py`. Defaults: corpus `sirh`,
size `S`, `--docs 30`, `--speed-docs 4`. It measures the product API
(`telcontar.core.inference`), so the weights must be installed (`tct models pull`). The real run is
slow: never run it next to the test suite. Its decisions, repeated in the report header:

- **Entities and PII.** Exact match on `(kind, normalised value)` per document. Gold is the `pii`
  list of the ground truth, restricted to the kinds the model's manifest labels name. Micro and
  macro F1 (macro is the mean over the kinds that have gold), expected calibration error with 10
  bins over the span scores, and a 95 % bootstrap interval over documents (500 rounds, seed 7). The
  thresholds are the manifest ones, fitted on `S`; `--size M` is the held-out check.
- **Speed.** Sequential calls on fixed inputs of about 1,000 tokens, after one warm-up, at 2
  threads (`--speed-docs` inputs). Peak resident memory is of this one process with both models
  loaded (the sum, not one model alone).
- **Classification** is opt-in and has no floor: its accuracy on the document type is reported
  (G0 amendment); `--no-classify` skips it.
- **Floor and exit code.** Entities and PII must reach 0.2 docs/s; the run exits 1 below it.
- The report goes to `benchmarks/reports/tier0-<date>.md` (gitignored). A smoke test with fake
  models, `tests/benchmarks/test_tier0.py`, runs in the normal suite.

### Phase 30 journeys and golden files

`tests/journeys/test_phase30_acceptance.py` drives the real Typer app on copies of the three S
corpora: `init`, `scan`, `status`, a mutation set, `scan`, `status`, `show`, `log` and
`rebuild --index`. Every `--json` output is validated against the JSON Schema of its core result
model (`KbStatus`, `StatsResult`, `DiffResult`); the file axis is compared with the oracle; and the
`status` JSON is the same before and after `rebuild --index` and holds no absolute path. The same
file holds the profile acceptance tests ([Profiles](profiles.md#acceptance-criteria)) and the 1.x
migration through the CLI (an interrupted and resumed run equals a clean run, a second run is
`nothing_to_do`, nothing under `.organizer*` is listed, the 24 documents that 1.x did not know are
`new` after the scan).

The human output of `status`, `log --oldest-first` and `show` is compared with golden files
(`tests/journeys/golden/<corpus>-S-<command>.txt`, nine files). `tests/journeys/golden.py`
`normalise` replaces ULIDs, ISO timestamps, `N ms` durations and the temporary base folder with
`<ULID>`, `<TIME>`, `<N> ms` and `<BASE>`. The terminal is fixed (`COLUMNS=200`, `NO_COLOR=1`).
`TCT_UPDATE_GOLDEN=1 pytest tests/journeys -k phase30` rewrites them: review the diff before
committing. The `status` goldens were regenerated when the human output became Rich tables, and the
journey also checks that `tct duplicates` lists as many files as the `duplicate` count of
`tct status`. They are Linux output, so these journeys do not run on the Windows CI.

## Gates

Gates are user validation points (◆ in `ROADMAP.md`); a sprint never crosses one on its own.

| Gate | After | The user checks | Evidence produced by the sprints |
|---|---|---|---|
| G0 Decisions recorded | Phase 28 | POC reports; confirms graph engine, view stack, tier-0 models, IPC design, package format | `docs/developer/v2/poc/*.md`, decisions page updated |
| G1 `tct status` reliable on three corpora | Phase 30 | runs `tct init/scan/status/log/show` on the three S corpora and one own folder (optional); reads migration output on the 1.x fixture | status benchmark report: 100 % file-axis accuracy after mutations (790 of 790 paths at the end of Phase 30; see [Status benchmark](#status-benchmark-phase-30)) |
| G2 One journey end to end in two runtimes | Phase 32 | runs the duplicate-cleanup journey in Claude Code and opencode on `sirh` S: elicitation, fallback, undo via CLI; Windows pipe check | contract suite green; scripted journey green; checklist |
| G3 Alpha 2.0.0a1 | Phase 34 | discovery + dialogue in Claude Code and one other runtime on `sirh` M; reads answers and sources | dialogue + discovery benchmarks; `/release` of 2.0.0a1 |
| G4 Beta 2.0.0b1 | Phase 36 | all six journeys; taxonomy apply + undo; bundles and capitalisation reviews | all journey benchmarks; `/release` of 2.0.0b1 |
| G5 Release 2.0.0 | Phase 38 | clean Windows VM install, right-click, setup wizard, enterprise policy lock, docs read-through | release CI with SBOM + attestations; checklist |

Each gate's checklist lives in the roadmap's gate block. Known limit: model-quality numbers are
synthetic (ADR-22).
