# Spec — Testing, validation and synthetic corpora

How telcontar is tested: the layers of tests, the synthetic corpora with their ground truth, the scripted
runtime and the fake provider, the benchmarks, the acceptance scenarios, and the gates where the user
checks the product.

*References: INT-03, ADR-22 (synthetic corpora only), and section 11 of the specification. The commands a
contributor needs every day are in [Contributing](../../contributing.md).*

## Test strategy

The shape is few redundant unit tests, more journey tests, and a high coverage.

| Layer | What it checks | Where | Runs |
|---|---|---|---|
| Core unit tests | invariants of each core module: states, provenance, plan checks, path guards, record files | `tests/core/` | every commit (`/test-select`) |
| Contract tests | the MCP surface, the IPC protocol, the CLI `--json` schemas | `tests/contract/`, `tests/mcp/`, `tests/cli/` | every commit |
| Journeys | each workflow end to end on a synthetic corpus, with the scripted runtime | `tests/journeys/` | every commit on a small corpus; larger ones are `slow` |
| View tests | the shared views in four adapters | `views/test/` | the `views` CI job |
| Benchmarks | accuracy, cost and latency on larger corpora, with a report | `benchmarks/` | on demand, and at each gate |
| Runtime checks | real runtimes that drive the server | the test book of each gate | at gates |

Slow scenarios are marked `@pytest.mark.slow` and left out by default. No scheduled workflow runs them:
use `pytest -m slow`.

### Isolation

- Every test runs with `TCT_HOME` in a temporary directory (autouse fixture).
- The journeys go further: they move the home directory and the XDG and Windows data folders into a fake
  home. After each journey they check that nothing named telcontar appeared there, and that the real user
  data folders did not change.
- There is no session-wide check in CI: a person running the 1.x app at the same time would make it fail
  for a reason that is not the tests.

### Coverage gate and the slow MCP tests

The Linux job of `ci.yml` has two gates: 85 % overall and 90 % for `telcontar/core/`.

`[tool.coverage.run]` in `pyproject.toml` also counts the daemon and the MCP facade, which run in child
processes: `patch = ["subprocess"]`, `parallel = true`, and `sigterm = true`, so that a daemon stopped by
`SIGTERM` still writes its data. `telcontar/daemon/_win32.py` is left out: only the Windows job runs it.

A second step runs `pytest tests/mcp -m slow`: the startup gate of the facade, and
`tests/mcp/test_sdk_v1_client.py`. That test starts an SDK 1.30 client that has its own `pyproject.toml`
and lock (`tests/mcp/client_v1/`). It needs `uv` and the network, and is skipped without `uv`.

### Windows x64 and ARM64

`ci-windows.yml` runs `tests/core`, `tests/daemon`, `tests/mcp`, `tests/contract`, `tests/web`,
`tests/agent` and `tests/install/test_explorer_windows.py` on `windows-latest` and `windows-11-arm`. A
smoke test follows: `tct --version`, and an import of `lxml`, `openpyxl`, `pypdfium2` and `xlrd`.

- `uv.lock` holds one `onnxruntime` for all platforms, so `[tool.uv] required-environments` asks for a
  Windows ARM64 resolution (Python below 3.15).
- `relate-db` has no ARM64 wheel: `.github/actions/relate-wheel` builds the sdist once (about 5 minutes) and
  keeps the wheel in its own cache, by version. `relate-wheel.yml` fills the cache of `main`, which every
  branch, tag and pull request can read.
- Both install with `UV_PYTHON_PREFERENCE=only-managed`, because LadybugDB needs OpenSSL DLLs that a
  uv-managed Python ships ([POC-1](../poc/graph-engine.md)).
- A broken install does not mark documents corrupt: an `ImportError` in the reader process becomes
  `TctError(internal)`.

## What the main suites guarantee

The test names say each case. This section gives what is not obvious from them.

### Daemon

`tests/daemon/test_acceptance.py` holds the scenarios of [POC-6](../poc/daemon-ipc.md). The table of
[Daemon & CLI](daemon-cli.md#acceptance-criteria) maps them to the acceptance criteria.

`tests/daemon/test_watcher.py` runs the file watcher on a real folder with a short debounce. An injected
failure tests the overflow path. Only `ci-windows.yml` exercises the real Windows behaviour.

### MCP facade startup

The MCP tests use the SDK client and a real daemon. Most run the facade in the test process
(`in_memory` in `tests/mcp/conftest.py`), because each `tct mcp` process costs about 3 seconds. The tests
about its start, arguments, folder and streams, and one journey per family, drive the real process over
stdio (`server_params`). Two rules
protect the start time:

- importing `telcontar.mcp.server` loads no engine, `duckdb`, `lxml`, `openpyxl`, `pypdfium2` or
  `onnxruntime`;
- the first answer comes in under 10 s with no daemon started (wide: the suite runs in parallel). The slow test
  `test_twenty_starts_stay_near_the_budget` gates the median under 2 s and the worst under 3 s.

The first budget was 1.5 s. Gate G2 (2026-12-08) raised it, because the SDK import alone takes 0.95 s.
Measured at G2: a median of 1.2 to 1.3 s on the Windows ARM64 laptop; 5.2 to 6.2 s (worst 11 s) on a slow
managed x86 PC, which is accepted as a property of that machine.

### Index and scale

`tests/core/test_index_follows_changes.py` compares an index kept up by scans, reads and edits with a full
rebuild: same projection, same full-text rows. Its slow test sets the time budget at 10,000 documents: 120 s for
the first scan and 30 s for the rebuild. Measured on 2 cores on 2026-12-22, on the `sirh` L corpus: 52 s and 5.4 s.

### Graph engines

`tests/core/test_graph_engines.py` is the contract of the graph access layer. It runs every test on both
engines, Relate and LadybugDB. The main guarantees:

- a rebuild loads exactly what the projection says, and both engines then hold the same graph;
- a write applied in place equals a rebuild, and applying it twice changes nothing;
- a crash during a rebuild leaves a graph that the next read rebuilds;
- every call runs on one thread, and the store never reads the home folder.

A test is skipped when its engine is not installed. `TCT_REQUIRE_GRAPH_ENGINES=1` turns that skip into a
failure. `ci.yml` and `ci-windows.yml` set it, so an engine that fails to install never makes the suite pass
silently.

### Cypher allow-list

`tests/support/cypher_fuzz.py` holds the fuzz list of the `graph_query` checker.

- `REFUSED`: `(statement, reason)` pairs. They cover write clauses in any case or spacing, `CALL`, `LOAD`,
  `COPY`, `EXPORT`, `IMPORT`, `INSTALL`, `ATTACH`, stacked statements, comments, unbounded or too deep
  variable-length patterns, and unknown or namespaced functions.
- `ACCEPTED`: reading statements that must pass, among them the journey queries in both dialects.

`tests/core/test_graph_cypher.py` runs the list on the checker. `tests/mcp/test_graph_tools.py` runs it over
MCP on both engines, and checks that the graph did not change.
`tests/core/test_dialogue_templates.py` takes every Cypher template of the `tct-dialogue` skill, checks it
against the allow-list, and runs it on both engines: the rows must be the same.

### Knowledge commands

| Area | Files |
|---|---|
| Concepts and entity resolution | `tests/core/test_graph_resolution.py`, `test_commands_concepts.py`; `tests/mcp/test_concepts.py` |
| Knowledge units, contradictions | `tests/core/test_graph_ku.py`, `test_commands_ku.py`; `tests/cli/test_cli_contradictions.py`; `tests/mcp/test_ku.py` |
| Discovery and identity sheet | `tests/core/test_discovery.py`, `test_commands_discovery.py`; `tests/cli/test_cli_sample.py`; `tests/mcp/test_discovery.py` |
| Search and dialogue | `tests/core/test_state_search.py`, `test_graph_render.py`; `tests/mcp/test_dialogue.py`, `test_prompts.py` |

Each area checks the same rules: a bad item writes nothing, a repeat changes nothing, a model cannot act as
the user, and a forged delimiter does not reach a prompt.

### Views

Most view tests run in four adapters (`views/test/adapters.js`):

| Adapter | What the view talks to |
|---|---|
| `bridge` | a fake MCP Apps `App` |
| `local` | the local view server |
| `app` | the app |
| `host` | the real `App` of `@modelcontextprotocol/ext-apps`, linked in memory to the host side of the SDK (`AppBridge`) |

`tests/journeys/test_views.py` opens the pages in a real browser with Playwright, under the CSP. A console
error fails the test.

## Synthetic corpus factory

Package: `benchmarks/corpusgen/`, in the dev and test groups only; it is never shipped. It is
deterministic: the same seed and version give byte-identical files. It never imports `telcontar`.

### Corpora

| Corpus | Domain | Language | Profile | Sizes |
|---|---|---|---|---|
| `sirh` | an HR system project: work packages, steering committees, suppliers | French, some English | `is_it_project` | S 150 · M 2,000 · L 10,000 |
| `household` | personal files: bills, contracts, health, taxes, travel, school | British English | `personal_files` | S 150 · M 2,000 |
| `labo` | bibliography and drafts of a research group | German (about 65 %) and English | `research_papers` | S 150 · M 2,000 |

- **S** is committed under `tests/fixtures/corpora/` (about 9 MB; at most 1 MB per file). **M** and **L**
  are generated on demand into a gitignored cache.
- Counts are exact and cover documents only. Clutter files (`Thumbs.db`, lock files) come on top.
- S is **not** a subset of M or L. The sizes share one world and draw their own documents, so a held-out
  set taken from M never holds a document of S.
- `tests/fixtures/organizer-1x/sirh-S/` is not a corpus. It is a real 1.x directory state for the migration
  tests, generated once by the frozen 1.3 tools. See [Migration from 1.x](migration-1x.md#test-fixture).

### Layout and commands

```text
<root>/<corpus>-<size>/
├── ground_truth.json.gz   gzipped JSON: the plain file passes the 1 MB cap
├── tree/                  the documents
└── .corpusgen-complete    written last; generator version, seed, source fingerprint
```

`<root>` is `tests/fixtures/corpora/` for the committed corpora, else `benchmarks/.cache/corpora/`
(directory name `<corpus>-<size>-s<seed>`).

```bash
uv run python -m benchmarks.corpusgen --corpus sirh --size M [--seed 42] [--jobs 2] [--force]
#   --out <root>        write to <root>/<corpus>-<size>/
#   --update-fixtures   rewrite the committed S corpus
#   --manifest-only     ground truth only, no files; content_id is then not a file hash
```

- A corpus is built in a temporary directory and renamed into place. A folder without the marker is never
  replaced. A cached corpus is rebuilt when the generator sources or the writer libraries change.
- The marker of a committed corpus has no source fingerprint. A test regenerates S and compares the bytes,
  so a change of the generator needs `--update-fixtures` for each corpus.
- In Python: `benchmarks.corpusgen.cache.ensure_corpus(name, size, seed)` and `load_ground_truth(path)`.
  Without the package: `json.load(gzip.open(directory / "ground_truth.json.gz", "rt", encoding="utf-8"))`.
- Tests never change a generated corpus. They copy it with `tests/support/corpora.py::copy_corpus`, which
  also restores the modification times and the empty folders that git does not keep.

### Content generation

- A seeded **world model** per corpus: organisations, people with roles and name variants, concepts and
  acronyms, a timeline of events, and work packages, life domains or research topics.
- Documents come from templates filled from the world model, with banks of paragraphs per language. The
  banks are committed. Generation never calls a model.
- Formats: `.docx`, `.pptx`, `.xlsx`, `.pdf`, `.md`, `.txt`, `.eml`, `.csv`, and `.png` images without text.
  There is no `.msg`, because no practical library writes it.
- Each corpus has a module (`corpora/<name>.py`) and a text bank (`banks/<name>.toml`). `household` and
  `labo` are data only: `corpora/generic.py` builds them.
- Personal data is fictitious: `.example` domains, reserved phone ranges, and IBANs that pass the mod-97
  check for a bank that does not exist.

### Determinism

Each document draws from its own stream, seeded by `sha256(seed:corpus:key)`. OOXML packages are packed
again with sorted entries and fixed timestamps, and their `docProps` are rewritten. PDFs use the invariant
mode of reportlab with the creation date of the document. Byte identity holds for one generator version and
one set of library versions, on the same zlib build.

### Extraction limits that shaped the generator

These are limits of markitdown 0.1.6, which telcontar used until December 2026. The generator still follows
them:

- It has no `.eml` converter: non-ASCII headers stay RFC 2047 encoded.
- It can decode UTF-8 French without a BOM as another code page. The generator writes `.md`, `.txt` and
  `.csv` with a byte-order mark.
- Its CSV converter splits on commas only. The generator writes English CSV files with `,` and keeps commas
  out of those separated by `;`.

### Planted phenomena (each one recorded in the ground truth)

`phenomena.py` plants them and `phenomena_summary` counts them. A test computes every count again from the
rest of the manifest. The counts are those of an S corpus; M multiplies most of them by 13.

| Phenomenon | Summary key (S) | Recorded as | Exercises |
|---|---|---|---|
| exact duplicates (same bytes, other folder or name) | `exact_duplicate` (6) | `duplicate_of`, bundle | file axis, bundles |
| near-duplicates (minor edits) | `near_duplicate` (6) | `near_duplicate_of`, bundle | MinHash candidates |
| version families of 3 or 4 (`v1`, `final2`, dated names) with "cancels and replaces" sentences | `version_family` (5), `superseded_version` (12) | `version_of`, `supersedes`, bundle; knowledge units on the latest only | supersedes relations |
| contradicting decisions across documents | `contradiction` (4) | `contradictions`, `contradicts` | contradictions |
| decisions replaced by a later one, and questions (`sirh` only) | `question` (24), `replaced_decision` (9) | `questions` with `superseded_sources` | dialogue |
| title slides, near-empty last pages | `title_slide`, `trailing_poor_fragment` | `fragment_list[].poor` | merge of poor fragments |
| the same slide in several decks | `fragment_reuse` (4–6) | `reuses_fragment` | fragment reuse |
| decks on several topics | `composite_deck` (3) | `template: composite_deck` | composite documents |
| wrong or default Office and PDF metadata ("User") | `wrong_metadata` (10) | `embedded_metadata_wrong` | L1 pre-qualification, provenance weights |
| Purview-like labels (`MSIP_Label_*`, OOXML) | `sensitivity_label` (12) | `sensitivity` | MEC-16 |
| personal data (names, e-mails, phones, IBANs) | `personal_data_document` | `pii` | PII detection |
| password-protected or corrupt files | `encrypted_file` (3), `corrupt_file` (3) | `expected_failure` | `failed` marker |
| a messy tree: root dumps, "Nouveau dossier (2)", generic names, empty folders, `Thumbs.db`, `~$` files | `root_level_file` (7), `stray_folder_file` (12), `empty_dir` (3), `clutter_file` (7) | paths, `empty_dirs`, `clutter` | taxonomy, ventilation |
| very long paths (over 260 and over 400), forbidden characters, reserved names, trailing dot or space, case collision | `plan_check_case` (15) | `plan_check_cases` | plan checks |
| image files with no text | `text_free_file` | `has_text: false` | "nothing to extract" |

- Password-protected files are frozen assets (`assets/protected/`, built once by `make_protected.py`),
  because encryption is not reproducible. A corpus holds at most six.
- Long, forbidden and reserved names are never committed. `hostile.apply_hostile_overlay(tree, truth)`
  creates them in a working copy, on POSIX only.
- Planted facts have sentences of their own. The knowledge units of the ordinary templates may contradict
  one another, so `contradictions` does not measure the precision of a contradiction detector.

### Ground truth manifest

`<corpus>/ground_truth.json.gz` is validated against `benchmarks/corpusgen/schema.json` (JSON Schema
2020-12, no additional properties) and checked for dangling references. The key of a document is its path
relative to `tree/` (POSIX, NFC). A fragment reference is `<path>#<locator>`.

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
  profile. `category` is one of `world.taxonomy`; its first segment is the level-1 category.
- `kind` of a mention: `person`, `organisation`, `date` (the entity is then the ISO date). `kind` of a
  personal datum: `email`, `phone`, `iban`, `person`.
- `relations.kind`: `duplicate_of`, `near_duplicate_of`, `version_of`, `supersedes`, `complements`,
  `contradicts`, `reuses_fragment`. Bundle roles: `canonical`, `complementary`, `superseded`, `duplicate`.
- `expected_failure`: `null`, `encrypted`, `corrupt`. Such a file has `language`, `date` and
  `embedded_metadata` null, and no fragments.
- `value_class`: `reference`, `useful`, `contextual`, `no_value`. A superseded version is `contextual`
  (unless it was already `no_value`); a near-duplicate copy and the extra file of an exact duplicate are
  `no_value`. Raw meeting notes (`sirh`) are `contextual`.
- `clutter.kind`: `system_file`, `lock_file`. Plan-check violations: `path_too_long`,
  `path_too_long_sharepoint`, `forbidden_character`, `reserved_name`, `trailing_dot_or_space`,
  `name_collision`.
- `fragment_list` holds the native fragments with their body words. `fragments` is the count once the poor
  ones are merged. Facts point at the native locator; `merged_into` gives the fragment that took a poor one.

### Locator grammar

| Locator | Format | Rule in the generator |
|---|---|---|
| `slide=N` | pptx | 1-based slide |
| `page=N` | pdf | 1-based page |
| `section=N[.M]` | docx, md | dotted ordinal of the headings of level 1 and 2 |
| `sheet=<name>` | xlsx, csv | the sheet of a CSV is always `sheet=csv` (no file name in an id) |
| `sheet=<name>,rows=a-b` | xlsx, csv over 200 rows | blocks of 200 spreadsheet rows, header included |
| `msg=1` | eml | one message per file |
| `block=N` | txt | about 1,500 words, cut between paragraphs |

A poor fragment (under 30 words of body text, heading left out) merges into the next one. The last one, if
poor, merges into the previous one. The generator keeps every fragment under 22 or over 45 words, so a
count by tokens agrees.

### Mutation scripts

`benchmarks/corpusgen/mutate.py` applies a seeded set of mutations to a working copy. It returns the
file-axis state that each file must then have. The tests copy, scan, mutate, scan and compare.

```bash
uv run python -m benchmarks.corpusgen.mutate <corpus dir> <work tree> [--seed 1] [--set default]
```

In Python: `mutate.apply_mutations(tree, corpus_dir, seed, mutation_set)`, in place, on an untouched copy
(the product may already have added `.tct/`). It refuses a tree inside the committed or cached corpora,
unless forced. Sets: `default` (every row below), `relocations`, `contents`.

| Operation | Expected state (ADR-24) |
|---|---|
| move, rename | `moved`, with `from` |
| modify (rendered again with one change, later mtime) | `modified` |
| delete | `missing` |
| copy | the copy is `new`; copy and source are `duplicate` |
| add | `new` |
| `.tctignore` entry `/<folder>/` | every file of the folder is `ignored` |

A document is touched once, and only documents with unique content are changed, so no case is ambiguous.
The result holds `base` (corpus, size, seed, ground truth hash), `mutation_seed`, `set`, `operations`,
`states` (`path`, `state`, `from`, `duplicate`, `content_id`) and `not_asserted` (clutter files and
`.tctignore`).

## Scripted runtime

`tests/support/scripted_runtime.py` is an MCP client with no model. It follows the steps of a skill and
answers from fixed values or from the ground truth. It exercises the server, the tool sequences of the
skills and the core, without cost or flakiness. It says nothing about the quality of a real model.

| Method | Journey |
|---|---|
| duplicate clean-up | status, scan, duplicates, trash plan, preview, apply; the approval form is accepted, declined, cancelled or absent |
| `analyse(depth, titles=, selection=, model=)` | the loop of `tct-analyse-document`: `analyze`, `tct://kb/profile`, then `doc_text` and `doc_set_metadata` for each item, until the batch is empty |
| `discover(max_rounds=)` | the loop of `tct-discover`: `discovery_sample`, `doc_text`, `discovery_save`, until the zones are covered and a round changed nothing |

The runtime injects no errors itself. The benchmarks of ventilation, capitalisation and bundles script
their own error rate.

## Fake provider and runtime tests

The embedded runtime is tested against a fake model provider, never a real one.

- **`tests/support/fake_llm.py`** (`FakeLLM`) is an HTTP server on `127.0.0.1` that speaks the OpenAI wire
  formats: `/chat/completions`, streamed or not, and `/responses`, not streamed. It returns `usage` and
  records every request. A policy reads the conversation (`Turn`) and returns the next tool call or the
  final text; `script(*steps, final=)` is the usual one. With `key` set, any other key gets a 401.
- **`reject`** makes that endpoint answer the 400s that the `reasoning_effort` ladder must survive:

    | Value | Refused |
    |---|---|
    | `param` | any request that sends an effort |
    | `tools` | tools with an effort other than `none` |
    | `always-tools` | tools with any effort, `none` too |
    | `needs-none` | tools without `none` (a model that reasons by default) |

- **No real keyring.** An autouse fixture in `tests/conftest.py` sets `PYTHON_KEYRING_BACKEND` to
  `keyring.backends.fail.Keyring`, which a daemon inherits. A test that needs keys uses `InMemoryKeyring`
  (`tests/support/keyring.py`).
- **No real network.** An autouse fixture in `tests/agent/conftest.py` makes a connection fail for any
  address outside `127.0.0.1`, `::1` and `localhost`. A test that tries to reach a real provider fails
  instead of spending money.
- **Contract test** (`tests/agent/test_contract.py`). `pydantic-ai-slim` is exactly 2.84.0 (`openai` 3.x,
  `mcp` 2.4.x, `fastmcp-slim` 4.2.x). The model sees exactly the tools of any MCP client. The core and the
  CLI import none of `pydantic_ai`, `openai`, `fastmcp`, `keyring` or `telcontar.agent.model`. When you bump
  `pydantic-ai-slim`, run `tests/agent` and update the versions.
- **Tool errors** (`tests/agent/test_runtime.py`). A tool that the model invents never reaches the server.
  Refused calls reach the model and do not end the run.
- **Headless runs:** `tests/agent/test_driver.py` for the driver; `tests/cli/test_cli_runtime_run.py` for
  `tct analyze --run` and `tct ventilate --llm`.
- **Setup:** `tests/install/test_setup.py` runs `tct setup` against a fake home;
  `tests/core/test_commands_setup.py` runs `setup.plan` and `setup.apply`, and checks that no file under the
  home or the base holds the key.
- **Screens:** `views/test/app.test.jsx`, `dialogue.test.jsx` and `settings.test.jsx`. The events that the
  dialogue polls are in `tests/agent/test_chat.py`, the profile editor's commands in
  `tests/core/test_commands_profile.py`, and the subgraph in `tests/core/test_commands_subgraph.py`.
- **Dialogue:** `tests/agent/test_chat.py` runs `runtime.chat` against `FakeLLM` in an in-process client.
  A turn streams its text, tools and views as events, and a second turn with the `chat_id` sees the first.
  A form goes to the user as `runtime.chat.ask`, and only the user's own answer approves a plan; a model
  starts no turn and a URL form is declined without an event; a turn stops at 30 requests
  (`stopped` `limit`); and every skill of the plugin loads as a deferred capability.
- **Dashboard** (Phase 37, AL2a): `views/test/dashboard.test.jsx` tests the treemap (the documents
  counted directly in each folder; nothing drawn that cannot be, empty for no value), the page (the
  counts, the folders, the next steps) and the scan button; `views/test/app.test.jsx` covers the app
  screens; `tests/mcp/test_views.py` checks that
  `kb_dashboard` carries `ui://tct/dashboard` and opens the `dashboard` view; and the dashboard
  journey of `tests/journeys/test_views.py` opens the page in a real browser through Playwright
  under the CSP, with the map drawn (`rect` elements) and no console error.

## Acceptance scenarios

Each phase of the roadmap left one scenario file. Its name keeps the phase number.

### Phase 30: status, profiles and golden files

`tests/journeys/test_phase30_acceptance.py` drives the real Typer app on copies of the three S corpora:
`init`, `scan`, `status`, a mutation set, `scan`, `status`, `show`, `log` and `rebuild --index`.

- Every `--json` output is validated against the JSON Schema of its core result model (`KbStatus`,
  `StatsResult`, `DiffResult`).
- The file axis is compared with the mutation oracle.
- The `status` JSON is the same before and after `rebuild --index`, and holds no absolute path.
- `tct duplicates` lists as many files as the `duplicate` count of `tct status`.
- The same file holds the [profile acceptance](profiles.md#acceptance-criteria) and the 1.x migration
  through the CLI. An interrupted and resumed run equals a clean run; a second run is `nothing_to_do`;
  nothing under `.organizer*` is listed; the 24 documents that 1.x did not know are `new`.

**Golden files.** The human output of `status`, `log --oldest-first` and `show` is compared with
`tests/journeys/golden/<corpus>-S-<command>.txt`. `golden.py` replaces ULIDs, timestamps, durations and the
base folder by placeholders, and fixes the terminal (`COLUMNS=200`, `NO_COLOR=1`).
`TCT_UPDATE_GOLDEN=1 pytest tests/journeys -k phase30` rewrites them: review the diff before you commit.
They are Linux output, so these journeys do not run on the Windows CI.

### Phase 33: analysis

`tests/mcp/test_phase33_acceptance.py` drives a real `tct mcp` and a real daemon with the scripted runtime.
Titles come from the ground truth, so the search checks measure the index.

- **Fragment counts** (`slow`, the three corpora): `doc.text` reports the `fragment_count` of the manifest.
  A document with a unit of more than 3,000 words is left out: the fragmenter cuts such a unit, the
  generator does not.
- **`sirh` at L3:** every batch has the source `fulltext`; the documents reach L3; every fragment read has
  an `allowed` egress row; a second run offers nothing. Five titles come back in the first five hits of
  `search`.
- **`household` at L2:** every batch has the source `excerpt`. A document whose required field is `embedded`
  stays at L1, because an embedded value outranks an excerpt reading
  ([ADR-34](../decisions.md#adr-34-analysis-worklist-read-once-budget-and-local-stages)). An L3 run then
  reads again, with the source `fulltext`.
- **An edited slide** offers one fragment after a scan: the one that changed.
- **Local-only mode:** every document is counted `blocked`, `analyze` writes no egress row, and `doc_text`
  fails with `egress_blocked` (`reason` `local_only`) and one `blocked` row per fragment.
- **A killed daemon** (`slow`): the new daemon resumes `kb.analyze` once, with the same job id and one
  `analysis.started` event.
- **Real tier-0 weights:** skipped unless `TCT_TEST_MODELS` names a `TCT_HOME` that holds them. The test
  checks that no "used the runtime" warning appears, that `local_cpu_minutes` is above 0, and that a
  `.pii.json` sidecar with `person` spans exists.

### Phase 34: graph, discovery and dialogue

`tests/journeys/test_phase34_acceptance.py` runs on `sirh` S with Relate by default:

- the graph rebuilt from the records equals the one that the writes kept up to date;
- the discovery samples, covers every zone and survives a restart between rounds;
- the dialogue answers the question set.

Marked `slow`: the same on LadybugDB, both engines on the same records, and the discovery and the dialogue
on M. `tests/support/graph_truth.py` writes the ground truth through `graph.upsert` and `ku.upsert`, so the
test exercises the product's own writes. The main actors and the theme that the discovery writes are copies
of the generator's world model (see [Security model](../../security-model.md), section 8).

### Phase 35: placement

`tests/journeys/test_phase35_acceptance.py` runs on the S corpora with both models scripted. `household` and
`labo` are `slow`.

- AMI at least 0.8, and at least 60 % of the documents decided by stages 1 to 3, on the three corpora. At
  least 90 % of the decided documents are right on `sirh` and `household`. `labo` reaches 87 % and has no
  gate on accuracy.
- `sirh`: a plan with guesses below the policy waits for the user. Once approved, each file is where the
  preview said. The undo gives the tree back byte for byte.
- A run wholly within the policy applies with no approval, records `policy:v1` with a control sample, and
  can be undone.

Real tier-0 numbers are not measured. The token and `Origin` refusals of the view server are in
`tests/web/test_http.py`.

`tests/core/test_ventilation.py` also checks that a placement worklist offers every copy of identical files.

### Phase 36: bundles and capitalisation

`tests/journeys/test_phase36_acceptance.py` runs on the S corpora, with the judgement scripted at 10 %
error. `household` and `labo` are `slow`.

- **Bundles** (`sirh`, `household`): every exact duplicate is found, the pairwise F1 is at least 0.85, and
  every planted contradiction is open and listed by the health check.
- **Capitalisation** (the three corpora): at least 80 % of the proposals are the class of the truth. No
  document that holds a decision in force is proposed for the trash, nor trashed by the approved plan. The
  plan applies with no failed or skipped operation, and the undo gives the tree back byte for byte.
- `labo` has no bundles step. Its `risk` units are left out, because the `research_papers` profile does not
  define that type.
- **The beta scenario** (`slow`) runs the journeys in turn on one `sirh` M base: discovery, bundles and
  their plan, capitalisation, ventilation (reported, not gated), dialogue, health check. Every plan is then
  undone, and the tree is back byte for byte.

### Phase 37: app and embedded runtime

`tests/journeys/test_phase37_acceptance.py` runs in process on `sirh` S, with a fake provider and a price of
1.0 and 2.0 USD per million tokens. The criteria are in
[App & runtime](app-runtime.md#acceptance-criteria).

- **Headless:** `tct analyze --run --yes` serves its worklist to the end, at a price above 0. Then, under a
  validated two-category taxonomy, `tct ventilate --llm --yes` places every document that the model was
  given, and the default approval mode applies the plan. 14 documents of 157 stay undecided (system files,
  protected files, pictures): they have no text to read, so a second placement analysis offers no item.
- **Interactive:** the `check` prompt runs as the dialogue screen runs it. The server asks the user once and
  the user accepts. The copies are gone and the canonical files stay. `plan.undo` restores the tree byte for
  byte.
- **Language:** `settings.save {language: fr}` in the app changes the next MCP session and the next headless
  run. Then `kb.set_lang de`, the pin of the base, wins over it.

The wizard, the catalogues and the HTTP refusals are tested where the code is:
`tests/install/test_setup.py`, `tests/core/test_commands_setup.py`, `tests/web/test_catalogues.py` and
`tests/web/test_http.py`.

### Phase 38: policy, Explorer menu, uninstall

`tests/journeys/test_phase38_acceptance.py` runs on Linux in the fake home of the journeys, with an
in-memory registry and keyring.

- **Policy lock.** An administrator's file sits over a user config that asks for less. `settings.get` lists
  the three locked settings and names the file. A `settings.save` that holds one locked value fails with
  `policy_locked` and writes nothing, not even the other values. A provider host outside the list is refused.
  `tct setup --answers` with such a provider exits 3 and writes nothing. The same file owned by the user is
  ignored, and `settings.get` says why (POSIX, not as root).
- **Explorer round trip.** `tct install explorer` writes the four verbs under both HKCU roots. A second run
  changes nothing. `tct uninstall explorer` gives the registry back as it was, with another program's menu
  key and the HKLM policy key.
- **Connect and disconnect,** once with `--keep-data` and once with `--remove-data`. `tct setup --answers`,
  then `tct install` of the six runtimes and `explorer`, over config files and a skill of the user's own;
  then the command line of the MSI's `RemoveIntegrations` action, read from `telcontar.wxs`. After it:
    - the files of the fake home are byte-identical to the snapshot, the registry is as before, and the
      keyring holds only another program's entry;
    - the base has the same sizes and times, and the output says how to delete its `.tct/` by hand;
    - with `--keep-data` the data folder stays, with no install record and with the setup's settings taken
      back; with `--remove-data` it is gone.
- **Release files** (no network). `telcontar.wxs` parses as XML and is a per-user package whose version comes
  from the build. The command of the MCPB manifest is its `entry_point`. The Python files of
  `packaging/windows/` parse. The version of `pyproject.toml` is canonical PEP 440. Each line of
  `.github/pip-audit-exceptions.txt` has an id, a reason and a `review by` date that has not passed. Only
  the `audit` job of `ci.yml` checks `uv.lock` against the advisory databases.

Proven only on Windows:

| What | Where |
|---|---|
| MSI install, upgrade, uninstall; the real right-click menu | `packaging/windows/msi_check.ps1`, in `windows-build.yml` (x64 and ARM64) |
| the menu in a real registry | `tests/install/test_explorer_windows.py`, in `ci-windows.yml` |
| policy values in a real registry, the owner check of the policy file | `tests/core/test_machine_policy_windows.py`, in `ci-windows.yml` |

### Phase 39: the assistant and the app

`tests/journeys/test_phase39_acceptance.py` runs in process on eight small text files, with a fake provider
and a price of the user.

- **An analysis from the app** (#88, #89). As the `app` actor: prepare, read the estimate, and check that no
  request left; serve and cancel after the first document; prepare again (no document is `skipped`) and
  finish; then depth `L3`. Every document has a type of the profile.
- **What the assistant is told** (#91). In French: the instructions of the turn, then the help skill with the
  French names of the screens. The answer of a real model is for Gate G6.

The docstring of the file names the tests of the other issues, beside their code.

### Phase 42: what telcontar could not read

`tests/journeys/test_phase42_acceptance.py` runs in process on a text file and a damaged PDF, by the
commands the app calls. The health check of the scanned base names one document to read by hand. The user
types its title, type and summary, and the document leaves the list. A model cannot write over the user's
words, and the next check has nothing new.

The docstring of the file names the tests of the other items, beside their code. A file that really opens on
Windows is not proven by a test. The agreement of a real model on the value of a document, and the comparison
with and without telcontar, are records, not tests.

## Benchmarks

`uv run python -m benchmarks.run <name>` runs one benchmark, from a source checkout only. The scripted ones
measure the engine around a model, not the model.

| Name | Measures | Output |
|---|---|---|
| `status` | accuracy of the file axis after mutations | report; exit 1 below 100 % |
| `tier0` | accuracy, calibration, speed and memory of the local models | report; exit 1 below 0.2 docs/s |
| `graph` | rebuild time, query p50 and p95, disk size, peak memory | report; exit 1 over a budget |
| `dialogue` | right answers, right sources, citations of replaced decisions | report; exit 1 below the thresholds |
| `ventilation` | AMI, accuracy and decided share per stage | JSON |
| `capitalisation` | agreement with the value classes; holders of a decision proposed for the trash | JSON |
| `bundles` | precision, recall and F1 of the relations; exact duplicates found | JSON |
| `compare` | answers of a real model with and without telcontar ([Comparison benchmark](#comparison-benchmark)) | JSON |

A report is `benchmarks/reports/<name>-<date>.md` (gitignored). At a gate, a summary is committed under
`docs/developer/v2/poc/` or attached to the gate's note in the roadmap.

### Status benchmark

It takes `sirh` S with the sets `default`, `relocations` and `contents`, and `household` S and `labo` S with
`default`. It scans, mutates, scans again, and compares every path of `doc.list` with the mutation oracle
(`tests/support/oracle.py`). Result at gate G1: 790 of 790 paths.

### Tier-0 benchmark

`uv run --extra local python -m benchmarks.run tier0 [--corpus sirh|household|labo] [--size S|M]
[--docs N] [--speed-docs N] [--no-classify]`. Defaults: `sirh`, `S`, 30 documents, 4 speed documents.
Install the weights first (`tct models pull`). The run is slow: never run it next to the test suite.

- **Entities and PII.** Exact match on `(kind, normalised value)` per document, against the `pii` list of the
  ground truth, for the kinds that the model labels name. It gives the micro and macro F1, the expected
  calibration error (10 bins), and a 95 % bootstrap interval over documents (500 rounds, seed 7). The
  thresholds were fitted on `S`; `--size M` is the held-out check.
- **Speed.** Sequential calls on inputs of about 1,000 tokens, after one warm-up, with 2 threads. The peak
  memory is that of one process with both models loaded. The floor is 0.2 docs/s.
- **Classification** has no floor: its accuracy is only reported (gate G0). `--no-classify` skips it.

### Graph benchmark

`… graph [--size S|M|L] [--engine relate|ladybug|both]` (defaults `M`, both) works on `sirh`. It writes the
ground truth into the graph, then measures each engine in a child process.

| Measure on M | Budget | Relate | LadybugDB |
|---|---|---|---|
| rebuild | under 120 s | 8.4 s | 5.6 s |
| p95, queries of two hops or fewer | under 300 ms | under 220 ms | under 220 ms |
| peak memory | at most 600 MB, a gate for Relate only | 360 MB | 648 to 657 MB |

LadybugDB is the opt-in engine, so its memory is reported and not gated. A buffer pool of 128 MiB changed
nothing, so `BUFFER_POOL` stays 256 MiB. The graph holds the ground truth only (about 18,000 nodes and
24,000 relations), so do not compare these figures with those of [POC-1](../poc/graph-engine.md).

### Dialogue benchmark

`… dialogue [--size S|M|L]` (default `M`) works on `sirh`. An asker without a model
(`tests/support/scripted_dialogue.py`) follows the `tct-dialogue` skill: `kb.search` in mode `any`, a
new ranking by word stems, then `graph_query` for the validity and the source of each unit.

It exits 1 below 90 % right, below 90 % cited from the right fragment, or with any citation of a replaced
decision or a superseded document. Result: `sirh` S 24 of 24; `sirh` M 23 of 24 (question 17 picks a sibling
unit).

### Ventilation benchmark

`… ventilation [--corpus sirh|household|labo] [--size S|M] [--tier0]` (defaults `sirh`, `S`). The taxonomy is
the corpus's own categories. A 30 % sample gives the folder rules, and the user places that sample. The
stages are calibrated, then run on the other 70 %.

The model is scripted with a 10 % error rate. So is the local classifier (30 %), unless `--tier0` runs the
real one. The synthetic folders follow the categories closely (about 9 documents in 10 share the category of
most of their folder), so rules and neighbours do better than on a real tree. The cost per stage is not
measured.

### Capitalisation benchmark

`… capitalisation [--corpus sirh|household|labo] [--size S|M] [--base <path>]` (defaults `sirh`, `S`). A model
scripted from the value classes with a 10 % error rate calls `capitalise.set`; a scripted user decides as the
truth says; `capitalise.plan` drafts the plan. The report holds the agreement, the confusion counts,
`guarded`, `holders_proposed_for_trash` and `plan_guarded`.

`--base` scores the proposals already recorded in a base made from that corpus, for example after a real
client ran the journey there. It writes nothing. Scripted result on `sirh` S with the classes of 2.4
(2026-12-28): agreement 0.927, and no holder of a decision in force proposed for the trash.

`--claude MODEL [--docs 60]` asks a real model through Claude Code (`benchmarks/headless.py`), with the skill
and the tool description of this copy of telcontar, in sessions of 15 documents. It takes the same documents
each time, as many of each class. The sessions count on the plan of the person who runs it.

**Real model, 2026-12-28** (`benchmarks.run capitalisation --claude MODEL --docs 60`): `sirh` M,
`claude-sonnet-5-6`, Claude Code 2.1.358, the same 60 documents (15 per class) and the same new classes for
both runs.

| | Before the ordered rule | After |
|---|---|---|
| Agreement | 0.383 | 0.65 |
| Agreement on the action (keep / archive / trash) | 0.533 | 0.70 |
| Guarded proposals | 3 | 0 |
| API equivalent cost | 1.77 USD | 2.35 USD |

Confusion after the rule (truth → proposal):

| Truth | Proposals |
|---|---|
| `contextual` | contextual 10, reference 2, useful 3 |
| `no_value` | contextual 8, no_value 5, useful 2 |
| `reference` | reference 15 |
| `useful` | contextual 3, reference 3, useful 9 |

The margin is about ±12 points. These figures do not compare with the 0.518 of gate G4 (other classes, model
and sample). The main miss left: extra exact copies are archived rather than trashed, because the model
follows the guard about decisions.

### Bundles benchmark

`… bundles [--corpus sirh|household] [--size S|M]` (defaults `sirh`, `M`) runs the product's
`bundle.candidates`. A model scripted with a 10 % error rate relates only the documents that the candidates
put together. It misses one true relation in ten and invents as many. It declares a planted contradiction
when its two units are side by side.

Relations are compared pair by pair: duplicates (exact and near) and versions (through whole chains).
`complements`, `contradicts` and reused fragments are left out.

| Corpus | Precision | Recall | F1 | Exact duplicates |
|---|---|---|---|---|
| `sirh` S | – | – | 0.87 | 6 of 6 |
| `sirh` M | 0.92 | 0.88 | 0.90 | 80 of 80 |

On M there are about 6,000 candidate groups, and all 53 planted contradictions are among them.

### Comparison benchmark

`… compare --work DIR --model MODEL [--size S|M] [--questions N] [--budget USD] [--cells …]` (defaults `S`, 5
questions, $0.10 a question; BL49) asks Claude Code the same questions with and without telcontar, on a messy
`sirh` folder and on the same folder cleaned with telcontar. "With" adds the MCP server and the skills, and one
sentence that says the folder is a base; "without" works on a copy that has no `.tct`. Every cell gets the same
model, prompt and built-in tools (tool search and skills included), and one new session for each question.

- **Cells.** `messy-without`, `clean-without` and `clean-with` by default. `messy-with` is not asked unless
  `--cells` names it: telcontar on a base it has not read finds little.
- **Questions.** 28 on `sirh` S: 24 facts, and 4 "which file is the version in force?". 70 on M, of which the
  first 28 were asked.
- **Cleaning.** By the skills, never from the ground truth: exact duplicates to the trash, analysis at `L2`,
  bundles of versions, taxonomy, filing, naming, useless files to the trash (`tidy`: system files, and what a
  bundle calls replaced or repeated), then analysis at `L3` (`knowledge`), the only depth that fills the graph.
  The harness plays the user and accepts every proposal unchanged.
- **Score**, from the ground truth only: right answer, replaced value given, source file cited (by its bytes,
  whatever its name is now). The report compares the cells on the questions that all of them answered. It also
  gives the cost of the cleaning, and the questions whose source the cleaned folder lost.
- **Budget.** `--budget` caps one question, at API prices. A session that reaches it, the turn limit or the time
  limit is a wrong answer. A Sonnet question costs about $0.20: give a larger budget for that model.
- **Resume.** Each session goes to `DIR/results.jsonl`, so a run that stops (plan limit) goes on with the same
  command. `DIR` must be outside the repository. The sessions count on the Claude plan of the person who runs it.
- **Profile.** `… profile --work DIR [--sessions]` reads the transcripts kept in `DIR/transcripts` and says where
  the tokens and the time went. No model runs.

**Result, 2026-12-30** (28 questions, one pass; costs are API equivalents):

| Base and model | Cell | Right | Replaced value | Median time | Tokens, cache included | Cost |
|---|---|---|---|---|---|---|
| S, Haiku 5.5 | messy, without | 24 | 2 | 30.8 s | 9.5 M | $0.48 |
| | clean, without | 26 | 1 | 36.5 s | 11.2 M | $0.49 |
| | clean, with | 26 | 0 | 13.0 s | 4.3 M | $0.22 |
| S, Sonnet 5.6 | messy, without | 26 | 0 | 28.2 s | 5.1 M | $4.68 |
| | clean, without | 28 | 0 | 29.4 s | 5.6 M | $4.72 |
| | clean, with | 28 | 0 | 16.6 s | 5.0 M | $5.32 |
| M, Haiku 5.5 | messy, without | 15 | 4 | 51.9 s | 17.1 M | $0.69 |
| | clean, without | 14 | 1 | 66.7 s | 21.5 M | $0.70 |
| | clean, with | 17 | 1 | 22.6 s | 9.0 M | $0.43 |

`messy-with`: 11 of 28 (S, Haiku), 20 of 28 (S, Sonnet), 3 of 22 (M, Haiku, stopped). The cleaning cost $8.70 and
34 minutes on S (Sonnet for `L2` to naming, Haiku for `L3`), $44.76 and 7 hours on M (Haiku).

- Telcontar halves the time of an answer, and its cost with Haiku. The gaps in right answers on clean bases are too
  small for one pass of 28 questions.
- On M the cleaning lost documents: of the 379 that the bundles called superseded, 251 were still valid (same title,
  other date), and 5 of the 28 questions lost their source. The harness accepted each proposal and used the trash
  where the skill archives.
- Full-text search matched exact words only (`badgeuse` missed `badgeuses`), a hit on a fragment had no text, and a
  document entered the full-text index only once something read it (84 of 1,920 on the messy M). BL51 changed the three.

**The search of BL51, 2026-12-30** (Haiku 5.5, the same cleaned bases, `clean-with` only, 28 questions a pass):

| Base | Search | Right | Source cited | Median time | Tokens, cache included | Cost | `search` / `doc_text` calls |
|---|---|---|---|---|---|---|---|
| M | before, two passes | 17, 16 | 16, 15 | 22.6, 20.4 s | 9.0, 9.3 M | $0.43, $0.42 | 158 / 101, 158 / 97 |
| | BL51, two passes | 22, 22 | 21, 21 | 15.8, 15.2 s | 7.2, 6.2 M | $0.43, $0.34 | 125 / 55, 120 / 38 |
| S | before, one pass | 26 | 26 | 13.0 s | 4.3 M | $0.22 | 94 / 36 |
| | BL51, one pass | 28 | 28 | 12.9 s | 3.2 M | $0.18 | 66 / 18 |

- On M, 5 of the 28 questions have no source left after the cleaning: 22 right answers of the 23 that were possible.
- The bases were scanned once with the new code first (1,429 of 1,509 live contents indexed on M; the 80 others are
  corrupt, encrypted or of an unsupported type).

**Limits:** a synthetic corpus of this project, short questions in French, one or two passes, every proposal accepted.

## Gates

Gates are the points where the user validates (◆ in `ROADMAP.md`). A sprint never crosses one on its own.
The checklist of each gate is in its block of the roadmap.

| Gate | After | The user checks | Evidence |
|---|---|---|---|
| G0 Decisions recorded | Phase 28 | the POC reports; graph engine, view stack, tier-0 models, IPC design, package format | `docs/developer/v2/poc/*.md`, decisions page |
| G1 `tct status` reliable on three corpora | Phase 30 | `tct init`, `scan`, `status`, `log`, `show` on the three S corpora and one folder of their own (optional); the migration output on the 1.x fixture | [status benchmark](#status-benchmark): 100 % after mutations |
| G2 One journey end to end in two runtimes | Phase 32 | the duplicate clean-up in Claude Code and opencode on `sirh` S: elicitation, fallback, undo by the CLI; the Windows pipe | contract suite and scripted journey green; checklist |
| G3 Alpha 2.0.0a1 | Phase 34 | discovery and dialogue in Claude Code and one other runtime on `sirh` M; the answers and their sources | dialogue and discovery benchmarks; `/release` of 2.0.0a1 |
| G4 Beta 2.0.0b1 | Phase 36 | all six journeys; taxonomy apply and undo; bundles and capitalisation reviews | all journey benchmarks; `/release` of 2.0.0b1 |
| G5 Release 2.0.0 | Phase 38 | install on a clean Windows VM, right-click menu, setup wizard, enterprise policy lock, the docs | release CI with SBOM and attestations; checklist |

Known limit: the numbers on model quality are synthetic (ADR-22).

### Gate G4, first run (x86 work PC, opencode, 2026-12-15 to 2026-12-17)

The first edition of the G4 test book (artifact `ec14fde6…`, code at `b462ac0`) was run on the
managed x86 PC with opencode, tests R-00 to R-07. The book was then rewritten (full run on the ARM64
laptop with Claude, short run on the x86 PC with opencode), so its answers are summed up here.

| Test | Verdict | What was seen |
|---|---|---|
| R-00 install, R-01 bases | ok | `sirh` M: 2069 files, 160 duplicates, graph seeded in 890 s (17973 nodes, 3897 KUs). `household` S: 157 files, seeded in 29 s. |
| R-02 plan view, Approve | ko | No link given by the runtime; the user had to insist, and the model found the URL by reading the code. Approve worked in the page; a changed token was refused. Asked: approving in the page should apply at once; a rejection should make the runtime go on (new plan, or ask the user). |
| R-03 drag and drop, keyboard | ko | Drag and drop worked from the table to the tree only. A folder emptied by a change left the choices. Enter on the row removed the line. Paths hard to read. |
| R-04 discovery | ok | Right subject, organisations and actors. The `organisation` section was first read as the folder structure. One correction round cost 210 tool calls. |
| R-05 dialogue | ok | Q1 and Q2 right with sources. Q3 answered three years (truth: five). The `ask` arguments were split on spaces by opencode (`combien` / `le`). The first `search` took several minutes (as at G3). |
| R-06 taxonomy, apply, undo | ko | `ui://` link given instead of the local URL. Saving failed with "deeper than 1 levels": the model had set `max_depth = 1`, the view still allowed nesting. Rules written as plain words (`paie`) matched nothing. 1707 moves took 15 minutes to apply (8 ms a move on Linux); undo was slow too; files identical after undo. Asked: the taxonomy is approved by its intents ("these documents go here because…, unless…"), not by its rules. |
| R-07 ventilation under policy | ko | Forms worked (one asked twice). `match names g4-facture*` added to a category that already had another key: keys combine with AND, so nothing matched. Links "expired" quickly. |


Causes found and fixed after the run:

- The view link was only in the text part of the result, and opencode's code mode passes only the structured
  part to the model. The link is now also in `view_link`.
- `tct install` did not write `TCT_HOME` into the runtime's server entry. So the server read another home:
  English texts, and another daemon whose restart voids the links.
- A category had a single rule whose keys combine with AND. It now has a list of alternatives, and a name
  pattern without a wildcard is a contained word.
- The taxonomy view allowed nesting beyond `max_depth`.
- An emptied folder left the choices of the plan view.

Changed on the user's request:

- Approving in a view applies the plan.
- After a gesture in the page the runtime goes on by itself: `ui/message` in a client with views, the
  `plan_wait` tool otherwise.
- The taxonomy reads as intents (receives, because, except), and a plan under a taxonomy shows them first.

Left as measures for later (ROADMAP backlog): the speed of `plan.apply` on Windows, the first `search`, the
number of tool calls of the discovery, the readability of the plan view, the links that die with the daemon,
the truth of R-05 Q3.

### Gate G4, second run (ARM64 laptop, Claude Desktop, 2026-12-18)

Edition `e2` of the test book, code at `884ef68`, full run R-00 to R-09 on `sirh` M and `household`
S with Claude Desktop (Store version). The short x86 run with opencode was still going on.

| Test | Verdict | What was seen |
|---|---|---|
| R-00 install | ok | Laborious: the Store version reads its config in `%LOCALAPPDATA%\Claude-Data\…` (fixed in `884ef68`), and its menu is not the documented one. |
| R-01 bases | ok | `sirh` M seeded in 166 s, `household` S in 8 s. |
| R-02 plan view | ok | The view showed, with no link. After Approve the runtime went on; after Reject it did not, and the message reached the conversation much later. Claude Desktop asks once to let telcontar send messages. |
| R-03 drag and drop, keyboard | ko (not blocking) | Drag and drop does not work in the Claude Desktop frame; the keyboard path works. The "after" tree does not show the files of each folder. |
| R-04 discovery | ko | About thirty tool calls. The user confirmed sections in a form and saving failed. |
| R-05 dialogue | ok | Q1 to Q3 right, with sources; Q3 states the 3-or-5-years conflict. Asked: a clickable link to a cited document. |
| R-06 taxonomy, apply, undo | ok | Classifying did not start after « Valider », nor the follow-up after « Approuver et appliquer »: the user had to write. Apply and undo took seconds. |
| R-07 ventilation under policy | ko | `tct ventilate` answered `approval_required` for 3 moves the rule had decided. |
| R-08 bundles, contradictions | ok | 53 open contradictions, 54 after one was resolved (52 expected). Asked: a plan made of decisions the user already took should not need another approval. |
| R-09 capitalisation | ok | The view showed several times with an empty list. Agreement 0.518 on 56 documents (contextual and no_value confused 10 times each way), no holder proposed for the trash; files back to the start after undo. |

General remark of the user: the experience is too complex. Answers are verbose and approvals come
from everywhere; telcontar should hide the approval logic and rely on the model's judgement, asking
only when it is unsure.

Causes found and fixed after the run:

- R-07: the target taxonomy was the highest *applied* version before a newer *validated* one. After
  R-06 applied v1, the v2 that added the `g4-facture` rule was ignored: the run placed by v1, and the
  policy covered v2, so every move deviated (`deviation:structure`). The target is now the highest
  validated or applied version (`taxonomy.target`).
- R-04: Claude Desktop did not complete the confirmation form. On the user's decision (2026-12-18),
  the user's answer in the chat confirms a discovery section or hypothesis: `discovery_save` has no
  form any more, and the item is stored with producer `chat`. A claim in `reason` still confirms
  nothing, and a hypothesis never overwrites a confirmed section.
- R-02 and R-06: a `ui/message` sent while the model's turn runs came late or not at all, and
  `plan_wait` gave up after two minutes. The model now calls `plan_wait` after every `plan_preview`,
  with a view too (50 s a call with views, 5 min otherwise, progress notifications); an act in the
  view carries `heard` when a `plan_wait` runs, and the page then sends no message. Validating a
  taxonomy in its view now sends a message, so the model goes on.
- R-09: `capitalise_list` carried the capitalisation view, and the model pages through it: each
  call showed the view, empty before any proposal. Only `capitalise_set` opens it now.
- R-08: no code path adds a contradiction when one is resolved. The likely cause is the bundles
  skill, whose step 4 records new contradictions with `ku_upsert`: 53 − 1 + 2. To be checked in the
  base with `tct log --kind ku.upsert --kind contradiction.resolved`.

Left for the next sprint: the plan view's graphics and drag and drop in the Claude Desktop frame
(R-03); a link to a cited document (R-05); an easier install for Claude Desktop (R-00); why the MCP
form failed in Claude Desktop (R-04: the other trust writes outside the views still use forms); the
approval relaxations below, approved by the user on 2026-12-18 and planned in Phase 37 (AL8 to
AL11). The user then validated the gate (decisions D-01 to D-04 in the ROADMAP, AK7).

#### Approvals the user meets, and relaxations proposed (approved 2026-12-18)

| Gesture | Where | Proposed |
|---|---|---|
| Approve a plan | view, form or `tct plan approve` | Keep for a plan the user has not decided. A plan made only of decisions already taken (validated bundle roles, accepted capitalisation choices, a validated taxonomy's placements at or above the threshold) runs at once, with a one-line summary and `tct undo`. |
| Approve a policy | view or form | Put the default policy (no trash, quarantine of failed extractions, placement at 0.9, 10 % control sample) in force when the taxonomy is validated: one gesture instead of two. |
| Placement by the model | `below_threshold` until calibrated | Trust the model's own confidence at or above the policy threshold, the control sample still listing operations to check by hand. |
| Validate a bundle, resolve a contradiction | view or form | Validate the surest bundles in one gesture; show a contradiction only where it changes what to read. |
| Validate a taxonomy | view or form | Keep: it is the user's intent. |
| Confirm a discovery section | chat (since this run) | Done. |
| Human values in the graph, metadata, placements | form | Same rule as discovery: the user's answer in the chat, relayed by the model. |
| Verbose answers | prompts and skills | Ask for a short summary, lists only on request. |

*Implemented (ADR-40):*

- **The human values in the chat.**
- **Approve a plan:** a plan made only of decided operations (validated bundle roles and capitalisation
  choices) runs at once. The placements of the validated taxonomy run through the policy.
- **Approve a policy:** the default policy, or the one in force carried over, comes in force with the
  taxonomy validation, with a consent sentence. The default approval mode is `policy`.
- **Placement by the model:** the `llm` stage has a floor of 0, so a placement at or above the policy
  threshold conforms. `placement.plan` also leaves the unsure filings out.

The bundle row is built too: the tool `bundle_review` lists the proposed
bundles, the sure ones first and checked, in the batch review page, so the user validates them in one
click (`bundle.decide`); a contradiction is shown only where it changes which document to read (the
bundle view, `tct check`), and `tct contradictions` still lists them all. Rules:
[Safety and policy](safety-policy.md#approval).

### Gate G5, first run (x86 work PC, opencode, 2026-12-21)

Edition `e1` of the G5 test book, packages of a `release.yml` dry run (version `2.0.0.dev0`), short
run on the x86 work PC: R-00 to R-04 and R-09 (R-11, the docs read-through, not done). The session
was not an administrator and could not elevate, so the administrator half of R-04 stayed undone.
The user's verdict: nothing blocks.

| Test | Verdict | What was seen |
|---|---|---|
| R-00 packages | ok | MSI, zip and SBOM present. |
| R-01 MSI without admin | ok | SmartScreen as described, no UAC, `tct 2.0.0.dev0` in `%LOCALAPPDATA%\Programs\Telcontar`. The "Apps" entry sat under **HKLM**, not HKCU, though step 1 answered `False` and `AlwaysInstallElevated` was `0x0` in both hives. Cause not found (a managed PC that elevates installs is the likely one). The CI saw the same on an administrator runner. No effect on use: the entry shows in Settings and uninstalls (R-09). The HKCU entry of a real standard account stays to prove on the laptop. |
| R-02 setup, runtimes | ok | The wizard had been run in the app already, so the real `tct setup` step was skipped; `tct install --list` right; opencode saw the 40 tools; the fake provider key is in Credential Manager as `telcontar.provider.<id>`. Remark: the key form is far from the provider form and the page does not say so. |
| R-03 right-click | ok | The submenu shows with its four actions, with no icon. "Open dashboard" lists bases deleted since earlier runs and cannot remove them. "Discover" creates the base and opens the app. "Ventilate" on that new base ended on `invalid_argument: this base has no taxonomy yet`. |
| R-04 machine policy | partial | Without rights: the file the user wrote locks nothing (approval `policy`, egress `allowed`); the wording the screen gives about an ignored file was not reported. The test with rights was not run. The book asked to change the approval mode in the app, which never offers it (shown, never changed): a book error. |
| R-09 MSI uninstall | ok | Program, `PATH`, daemon, opencode entry, Explorer verbs and provider keys gone; the documents and `.tct` unchanged (hash comparison). Left behind: the eight `tct-*` skills of `~/.config/opencode/skills`, and two 1.x Credential Manager entries (`llm_api_key@telcontar`, `telcontar`), which 2.x never touches. |

Causes found and fixed after the run:

- R-09: the skills were byte-identical to the package's, put there by an earlier install whose
  record was gone. `tct install` saw them equal, wrote nothing and recorded nothing, so `tct
  uninstall --all` had no hash to match. An identical file is now recorded as ours.
- R-03: the Explorer submenu has the icon of `tct.exe` (`Icon` on the two roots; the same icon as
  the program until a design icon exists, `icon=` in `telcontar.spec`).
- R-03: `kb.forget` and the "Remove from the list" button of the Bases screen take a base off the
  list (nothing is deleted; opening the base again lists it again).
- R-03: "Ventilate new files" on a base with no taxonomy prints why and opens the app on the
  taxonomy journey, as it does for a plan to approve.
- R-02: a line in the provider form says the key goes in the form below it.

Left for the ARM64 laptop run (edition `e2` of the book, which corrects the R-04 steps): R-04 with
administrator rights (file and `HKLM` lock, `policy_locked`), the per-user "Apps" entry under HKCU
on a real standard account, `relate-db` on ARM64, the named pipe refused to a second account,
attestations, the `.mcpb` in Claude Desktop, the 2.0 docs read-through.

### Gate G5, second run (ARM64 laptop, Claude Code and Claude Desktop, 2026-12-23)

Edition `e2`, packages of dry run 51273451573 (develop 89ae5a7), full run except R-11 (the docs
read-through, still to do). The account is an administrator of the laptop, so the "Apps" entry sat under
HKLM, as expected; the per-user entry of a real standard account was not seen on any machine.

| Test | Verdict | What was seen |
|---|---|---|
| R-00, R-01 | ok | Packages and MSI. Asked: a way to test the endpoint in the setup, and the state of each step after "Make these changes". |
| R-02 runtimes | ok | Claude Code, Claude Desktop, and Vibe Code. Vibe Work takes remote servers only. |
| R-03 right-click, app | **ko** | The link of an answer showed as raw text; no way back to the conversation after the taxonomy was validated, nor to past ones; a new browser tab at each opening. |
| R-04 machine policy | ok | A file without rights is ignored, and Settings says so ("is not owned by an administrator"); with rights, the file and the HKLM key lock. |
| R-05 graph on ARM64 | ok | `relate` rebuilds. |
| R-06 other account | later | One account on the laptop. CI proves it at each run (`ci-windows.yml`, x64). |
| R-07 attestations | ok | `gh` prints nothing on success when its output is piped. Checked again on 2026-12-23: exit code 0 for the five files. |
| R-08 `.mcpb` | ok | The 40 tools, one server. |
| R-09 MSI uninstall | **ko** | `telcontar` still in the two Claude configs, and the eight skills of December 11 to 18. |
| R-10 `tct uninstall --all` | **ko** | The second run with `--remove-data` crashed: the data folder was gone already. |

Causes, and what changed:

- R-10: `_remove_data` listed a folder that did not exist. It now says that it is gone.
- R-09, configs: when the record of an earlier install was gone, the backup taken by the next one held the
  old telcontar entry, and uninstall restored it. An entry already there was not recorded either. Both are
  fixed. This is the cause that the code shows; the two files were not read, and `.claude.json` may also
  name telcontar in its list of projects, which is Claude Code's own.
- R-09, skills: they are older versions, put there by test installs whose record is gone. `tct install`
  never overwrites a file it cannot prove its own, so they stay. No released version is concerned.
- R-03: the dialogue (see [App & embedded runtime](app-runtime.md#the-dialogue-screen-al12)) opens the
  links to its views, keeps the conversations and leads back to them.
- R-01: `setup.check` and the progress of the steps
  ([the wizard](app-runtime.md#the-setup-wizard-al5b)).
- In the ROADMAP backlog: one tab for the app, the modern menu of Windows 11, Vibe Work.

**Docs read-through (R-11) and decisions, 2026-12-24.** R-11 is ok, with sixteen comments, all treated: three
languages for the user docs, the approval mode in Settings, the migration and the 1.x settings offered by
themselves, the quick start in three ways, an icon, a clearer `tct status`, Python 3.14 and 3.15. The
decisions: **D-01** release 2.0.0; **D-02** do the four small defects before it (view links across a restart,
links to the cited documents, plan view, speed of `plan.apply`), with no new dry run by hand; **D-03**
`policy.revoke` stays open to the model.

### After 2.0.0: no base in Documents (issue #84, 2026-12-24)

On the day of the release, `tct init` in a folder of Documents (in OneDrive) ended on `internal`. Defender's
controlled folder access was refusing the write. It is off by default. Where it is on, a program without a
reputation cannot write in Documents, Desktop or Pictures, and gets "file not found" (WinError 2). Reproduced on
x64 and ARM64 with the published 2.0.0; once `tct.exe` is allowed, the same command works.

Why nobody saw it:

| Safety net | Why it let this through |
|---|---|
| `msi_check.ps1`, `smoke_test.py` | Their bases were in a temporary folder. In Documents too they would have passed: a GitHub runner excludes `C:\` from Defender, which turns this protection off with the rest. |
| `ci-windows.yml` | Same runner, same temporary folders, and an unpackaged Python. |
| Test books G0 to G5 | Every base was under `%USERPROFILE%\g0` to `g5`, never in a folder Windows protects. |
| Docs read-through (R-11) | Read, not played: the quick start does `cd "C:\Users\me\Documents\Project"`, then `tct init`. |
| The error itself | Any unexpected `OSError` becomes `internal`, "reload the page": it hid the cause. |

The user tried the button on the ARM64 laptop with the package of the fix (2026-12-24): it works, the
administrator prompt included, which CI cannot show.

What changed: the error `write_refused`, `tct allow-folders` and its button in the app, and a check of the MSI
with the exclusions taken out, the protection on, and a base in Documents.

**Rule for the next test books:** the first base is made in Documents, with the published package, on a PC whose
controlled folder access is on, by following the quick start word for word.

`scripts/windows/clean_test_machine.py` takes the traces of every acceptance run (G0 to G5) off a PC. It
only lists them unless `--apply` is given.
