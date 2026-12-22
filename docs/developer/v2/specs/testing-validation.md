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
| View tests | component tests of the shared views in both adapters (since Phase 37 four: bridge, local, app, and the ext-apps `AppBridge` host) | `views/` (JS toolchain) | CI job |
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

### Graph engines (Phase 34, AI1)

`tests/core/test_graph_engines.py` is the contract suite of the graph access layer and runs every
test on both engines (Relate and LadybugDB): a rebuild loads exactly what the projection says; both
engines hold the same graph; a read finds a stale graph and rebuilds first; a write applied in place
equals a rebuild (and applying twice changes nothing); `apply` gives up when other files changed or a
merge is written, and never opens the store; a second run with unchanged records does not rebuild;
a crash during a rebuild leaves a graph that is rebuilt; a query returns plain nodes, relationships
and paths; several relations may join the same two nodes; `limit`, timeout and errors; `explain`
classifies a statement without running it; every call runs on one thread; and the store never reads
the home folder. `tests/core/test_graph_projection.py` tests the pure projection (the column set of
every row, merged concepts, migrated relations fanning out to every present document of a content,
skipped records, KU relations, the contradiction edge, a merge loop). `tests/core/test_graph_store.py`
tests the store on an open base (the default engine, the engine from `config.toml`, an unknown or a
missing engine, a read-only base, an unreadable store set aside). `tests/support/graph.py` skips a
test when an engine is not installed and says so.

`TCT_REQUIRE_GRAPH_ENGINES=1` turns that skip into a failure. `ci.yml` and `ci-windows.yml` set it,
so a graph engine that fails to install can never make the suite pass silently. On Windows ARM64,
`relate-db` has no wheel: the job installs Rust and LLVM so that uv builds its sdist (about 6 minutes
the first time; the cache keeps the wheel), and x64 installs with `--python-preference only-managed`
because LadybugDB needs OpenSSL DLLs that a uv-managed Python ships (POC-1).

### Cypher allow-list (Phase 34, AI2)

`tests/support/cypher_fuzz.py` holds the fuzz list of the `graph_query` checker: `REFUSED`, a list
of `(statement, reason)` pairs (at least 50 strings: write clauses in any case or spacing,
`CALL`, `LOAD`, `COPY`, `EXPORT`, `IMPORT`, `INSTALL` and `ATTACH`, stacked statements, comments,
unbounded or too-deep variable-length patterns, and unknown or namespaced functions), and
`ACCEPTED`, reading statements that must pass (keywords inside strings and property names, quoted
names, and the journey queries in both engines' dialects). `tests/core/test_graph_cypher.py` runs the list: every refused statement
raises `invalid_argument` with its `data.reason`, every accepted one passes, a `LIMIT` is added only
when there is none, a keyword in a string or after a `.` is not a clause, and a range such as `1..3`
is not read as a decimal. `tests/core/test_commands_graph.py` tests `graph.upsert` and `graph.query`
through `InProcessClient` (provenance, idempotence, one node for two identical new items in a call,
nothing written when one item is bad, the ontology refusing a pair, trust and the form, a node a
person validated, the open graph following a write without a rebuild, rows with the subgraph and
paths, the row limit, a query that is not a plain read, `local_only` keeping free text out of node
objects, a forged delimiter removed, a read-only base). `tests/mcp/test_graph_tools.py` runs the two
tools through a real stdio client and daemon: a model proposes and reads back, a `validated` item
needs the form, and a form the user does not accept writes nothing.

Phase 34, AI3 (concepts and entity resolution): `tests/core/test_graph_resolution.py` tests
`candidates` (a spelling difference, initials and honorifics, accents and case, an alias, no
candidate for a stranger with the list capped at 5, and that every surface form the corpus generator
planted for a synthetic person finds that person). `tests/core/test_commands_concepts.py` tests
the glossary (validated roots with the aliases of what was merged), a merged concept answering with
its root, a forged delimiter kept out of the glossary, a model merging alone only at confidence 0.8
or more, a merge over a person-validated node needing a person, an unmerge being free for a model
merge and not for a person's, a bad merge writing nothing, a merge chain and a merge across types
refused, `similar` on a new name, `concept_type` limited to the profile's list, the graph following
merges and unmerges as a rebuild would, and a migrated 1.x base reaching the graph (31 people and
organisations, 22 events; migrated relations keep producer `telcontar-1.x` and confidence 0.6).
`tests/mcp/test_concepts.py` reads the two resources through the stdio client and checks that a weak
merge asks the user and a sure one does not.

Phase 34, AI4 (knowledge units and contradictions): `tests/core/test_graph_ku.py` tests the pure
helpers (the common types plus the profile's, the contradiction id of a pair, derived validity).
`tests/core/test_commands_ku.py` tests `ku.upsert`, `contradiction.list` and `contradiction.resolve`
through `InProcessClient`: provenance, repeat changes nothing, a bad unit writes nothing, the profile
adds types and a model cannot validate, `about` a live concept, `replaces` marks the old unit
replaced and the graph agrees, a contradiction marks both units and is found again without change,
a bad contradiction is refused, a unit in an open contradiction cannot be replaced, only the user
resolves a contradiction, keeping both puts both units back in force, and a bad resolution changes
nothing. `tests/cli/test_cli_contradictions.py` tests `tct contradictions` (the list showing both
statements, resolving refused without a terminal, a person resolving after answering the question).
`tests/mcp/test_ku.py` checks through the stdio client that a bad unit is refused and that no tool
resolves contradictions. `tests/mcp/test_prompts.py` now also checks that the `graph_*` and `ku_*`
tool names a skill mentions exist.

Phase 34, AI5 (discovery journey and identity sheet): `tests/core/test_discovery.py` tests the pure
sampler (round size as the ratio capped and never beyond what is left, one document per content with
the copies counted, a pick for every zone first with ties by path, a pivot and the rarest format
explained, nothing picked twice across rounds, zones going deeper when one folder holds nearly
everything, the stop needing coverage, stability and the user's agreement, and the digest ignoring
case and spacing but not status). `tests/core/test_commands_discovery.py` tests the commands through
`InProcessClient`: a base never scanned has nothing to sample, a round of ten percent resumed until
saved and then the next one, the session and the sheet surviving a reopen of the records, a model
that cannot confirm and a person who can, a model that never overwrites what the user confirmed, bad
items all refused before anything is written, the README created once and a file without markers
never touched, the block written between the markers with the rest kept, an edit in the file read
back as a confirmation before the next render, a deleted README not made again and damaged markers
left alone, a crash between the sheet and the README not taken for an edit, the README not being a
document of the base, a closed session being read-only, the README text wrapped for a model and plain
for a person, and the same section saved again making no new version. `tests/cli/test_cli_sample.py`
tests `tct sample` (a session and a round; before a scan it says what to do).
`tests/mcp/test_discovery.py` runs the two tools through the stdio client (both are writes; a scripted
discovery writes the sheet between the markers and closes; a section sent as confirmed is the user's
chat answer, with no form, and a claim in `reason` confirms nothing; the README resource and the
`discover` prompt carry the wrapped sheet). Additions: `test_identity` (the hypothesis line and its read-back), `test_kbtoml`
(`[discovery]`), `test_tctignore` and `test_watcher` (a README with markers is not a document and its
writes are not changes), `test_cli_status` (the `README:` line), `test_prompts` and `test_server`
(the `discover` prompt, the Discovery instructions line, the tool list).
`ScriptedRuntime.discover()` in `tests/support/scripted_runtime.py` runs the loop of the
`tct-discover` skill with no model: `discovery_sample`, `doc_text` of each pick, `discovery_save` with
one scripted hypothesis and section, until the zones are covered and a round changed nothing, then
`close`.

Phase 34, AI6 (dialogue): `tests/core/test_state_search.py` has new tests for the node kinds (nodes
are found, a unit's validity and replacer, `mode` `any`, superseded documents marked and a rejected
node left out, the index following the records and a rebuild, snippets withheld under local-only
mode, a unit whose document vanished not found). `tests/core/test_graph_render.py` tests the path
list and the Mermaid text (one line per path or per relation, an unknown edge name not written,
plain ids and quoted labels, a hostile label that cannot break out of its quotes, labels cut and the
node count capped). `tests/core/test_dialogue_templates.py` takes every
Cypher template of the `tct-dialogue` skill, checks that it passes the allow-list checker, and runs
it on Relate and LadybugDB with identical rows; a template that one engine cannot run fails.
`tests/mcp/test_dialogue.py` runs through the stdio client: a unit replaced over MCP, and
correct-then-ask (a `graph_upsert` `SUPERSEDES` is visible to the next search and view), and the
`ask` prompt. `tests/mcp/test_prompts.py` checks that `ENABLED` is `check`, `discover` and `ask`.
`tests/support/graph_truth.py`, `tests/support/scripted_dialogue.py` and the scored question set
were built in AI7 (see the Dialogue benchmark and Phase 34 acceptance below).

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
  `contextual`, `no_value`. A superseded version is `contextual` (unless it was already
  `no_value`), and a near-duplicate copy is `no_value`.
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
written and the fragment ids offered. Since Phase 34 (AI5) it also has `discover(max_rounds=)`, the
loop of the `tct-discover` skill (see the Phase 34 tests above). There is no error-rate injection yet.

### Fake provider and runtime tests (Phase 37, AL3a)

The embedded runtime is tested against a fake model provider, never a real one.

- **`tests/support/fake_llm.py`** (`FakeLLM`, from the POC-4 stub) is a stdlib HTTP server on
  `127.0.0.1` that speaks the OpenAI wire formats: `/chat/completions`, streamed or not (the Azure
  path ends the same way), and `/responses`, not streamed. It returns `usage` and records every
  request (path, `Authorization` and `api-key` headers, tools offered, the reasoning effort sent,
  whether it streamed, the body). A pluggable policy reads the conversation (`Turn`: the tools
  offered, the first user message, the tool results so far) and returns the next tool call or the
  final text; `script(*steps, final=)` is the usual one. With `key` set, any other key gets a 401.
  `reject` makes the endpoint answer the 400s that the `reasoning_effort` ladder must survive:
  `param` (while an effort is sent), `tools` (while tools come with an effort other than `none`),
  `always-tools` (`none` too) and `needs-none` (a model that reasons by default and needs `none`
  with tools).
- **No real keyring.** An autouse fixture in `tests/conftest.py` sets `PYTHON_KEYRING_BACKEND` to
  `keyring.backends.fail.Keyring` (a daemon subprocess inherits it): no test reaches the OS keyring.
  A test that needs keys uses `InMemoryKeyring` (`tests/support/keyring.py`), as the
  `keyring_backend` fixture of `tests/agent/conftest.py` does.
- **No real network.** An autouse fixture in `tests/agent/conftest.py` makes `socket.connect` and
  `connect_ex` fail for any IPv4 or IPv6 address outside `127.0.0.1`, `::1` and `localhost`, so a
  test that tries to reach a real provider fails instead of spending money.
- **Contract test** (`tests/agent/test_contract.py`, D-05): the installed `pydantic-ai-slim` is
  exactly 2.82.0 (`openai` 3.x, `mcp` 2.3.x, `fastmcp-slim` 4.2.x); the toolset the model sees has
  exactly the tools of any MCP client (`TOOLS` of `tests/mcp/test_server.py`: no app-only tool,
  nothing of its own); and the core and the CLI import none of `pydantic_ai`, `openai`, `fastmcp`,
  `keyring` or `telcontar.agent.model`. On a bump of `pydantic-ai-slim`, run `tests/agent` and update
  the versions.
- **Headless runs** (Phase 37, AL3b): `tests/agent/test_driver.py` runs the driver against `FakeLLM`
  (the tools each depth offers, one run per document, usage summed, the stop at the limit, the
  cancel check), and `tests/cli/test_cli_runtime_run.py` covers `tct analyze --run` and
  `tct ventilate --llm` (the estimate, the question, `--yes`, exit 3 without a terminal or on a no,
  the report lines and the `served` object).
- **Subgraph** (Phase 37, AL4): `tests/core/test_commands_subgraph.py` covers `graph.subgraph` (the
  seed, the limits, neighbours, a cited node with no relation, local-only mode) and the read actions
  of the view, and the subgraph journey of `tests/journeys/test_views.py` opens the page in a real
  browser through Playwright.
- **Dialogue screen** (Phase 37, AL12): `tests/agent/test_chat.py` also has
  `test_a_page_polls_the_events_of_a_chat_with_a_cursor` (`runtime.chat_events` returns the events
  numbered in order with `next`, the text deltas add up to the job's text, a second call from `next`
  gives nothing, an unknown chat gives no events, and the chat actor's own call is refused with
  `approval_required`). `views/test/dialogue.test.jsx` covers the screen: a turn streams its tools and
  text, a view button opens its screen, the chat goes on with the same `chat_id` and the cursor
  carries over; a server question shows its form (the default ticked) and Accept sends the answer; a
  `job_running` refusal is explained; and each view maps to its screen, the subgraph to the dialogue.
  `views/test/app.test.jsx` has the new screen list.
- **Dialogue** (Phase 37, AL3c): `tests/agent/test_chat.py` runs `runtime.chat` against `FakeLLM`
  in an in-process client: a turn streams its text, tools and views as `runtime.chat.*` events (the
  view link comes from `Engine.view_link`, the skill's body reaches the model only once it is
  loaded) and a second turn with the `chat_id` sees the first; a journey starts from its prompt
  (`Journey` equals the server's enabled prompts); a form goes to the user as `runtime.chat.ask`,
  the chat actor's own `runtime.answer` is refused (`approval_required`), the user's accepted answer
  approves the plan (`via` `elicitation`) and an unknown request is `invalid_argument`; a model
  starts no turn and a URL form is declined without an event; a turn stops at 30 requests
  (`stopped` `limit`); and every skill of the plugin loads as a deferred capability.
- **Dashboard** (Phase 37, AL2a): `views/test/dashboard.test.jsx` tests the treemap (the documents
  counted directly in each folder; nothing drawn that cannot be, empty for no value), the page (the
  counts, the folders, the next steps) and the scan button; `views/test/app.test.jsx` covers the app
  screens; `tests/mcp/test_views.py` checks that
  `kb_dashboard` carries `ui://tct/dashboard` and opens the `dashboard` view; and the dashboard
  journey of `tests/journeys/test_views.py` opens the page in a real browser through Playwright
  under the CSP, with the map drawn (`rect` elements) and no console error.
- **Settings and profile editor** (Phase 37, AL2b): `views/test/settings.test.jsx` covers the
  settings screen (saving the language, routing and egress and pinning the base's language; adding a
  provider, storing its key without keeping it, and checking it) and the profile editor (editing
  the header from the schema and the body, then showing what the server refuses; lists, maps and
  either-or fields built from the schema). `tests/core/test_commands_profile.py` has two tests: saving
  over a built-in profile creates a local one that extends it (`profile.get` and `profile.save`, the
  `profile = "local"` switch, the merged `kb.profile`, the `profile.saved` event, and a stale digest,
  an `extends: local` and an unknown key refused with the file left as it was), and a base pins its
  language and a `mcp:*` actor cannot (`kb.set_lang` writes and removes `lang`, `kb.open` returns
  it).
- **Short answers** (Phase 37, AL11): the instructions test still checks at most 1,200 characters
  per language; `tests/agent/test_chat.py` was also touched in this wave (no new
  scenario).
- **Setup wizard** (Phase 37, AL5a): `tests/install/test_setup.py` runs `tct setup` and the steps of
  `telcontar/install/setup.py` against a fake home, an in-memory keyring and a fake provider on
  `127.0.0.1` (the plan before any change, `--dry-run`, an answer file, the refusal of a `key` field
  and of an unset `key_env`, the same answers twice giving an empty plan and the same manifest bytes,
  and `tct uninstall setup`).
- **App wizard** (Phase 37, AL5b): `tests/core/test_commands_setup.py` runs `setup.plan` and
  `setup.apply` and checks that the wizard applies the plan it showed and keeps the key out of the
  jobs (no file under the home or the base holds it). `views/test/app.test.jsx` runs the wizard at the
  first run (the language first, the wizard then in French, plan, apply, done) and
  `views/test/settings.test.jsx` the re-run from Settings (the answers sent; every `setup.apply` call
  carries the key and the digest, also after a stale digest cleared the shown plan and the user
  looked at it again; the discovery estimate on the done screen). The app journey of
  `tests/journeys/test_views.py` now drives the wizard in a real browser under a fake home, since the
  wizard looks for AI runtimes in the home folder.
- The other modules of `tests/agent/` cover the providers, the model (the ladder, Chat Completions
  and Responses, Azure), the engine client and the runtime (a `plan_apply` that needs approval gets
  `plan_not_approved`, reason `declined`; since Phase 37 AL7, `tests/agent/test_runtime.py::
  test_an_invented_tool_and_refused_calls_reach_the_model_and_the_run_goes_on`: a tool the model
  invents ("shell") is not offered and never reaches the server, the model gets "Unknown tool name",
  and three refused calls (`job_status` on an unknown job, `job_not_found`) reach the model without
  ending the run, since `tool_error_behavior="failed"`). The POC-2 and POC-4 spikes were removed from
  `develop` in AL7 (they stay at the tag `g0-spikes`); their checks are covered by `tests/mcp/`,
  `tests/agent/`, `tests/install/test_install.py` and `tests/support/` (see the
  [POC-2](../poc/mcp-sdk-v2.md) and [POC-4](../poc/embedded-runtime.md) reports).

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
| graph | rebuild time, query p50/p95 for the journey query set, disk size, peak memory (`benchmarks/graph.py`, see below) |
| tier 0 | accuracy and calibration per task and language; docs/s; peak RAM |
| ventilation | AMI, accuracy and decided share per stage (`benchmarks/ventilation.py`, see below); cost per stage is not measured |
| bundles | pairwise relation precision / recall / F1; exact duplicates found (`benchmarks/bundles.py`, see below; prints JSON) |
| capitalisation | agreement of the proposed dispositions with the value classes; in-force decision holders proposed for trash (`benchmarks/capitalisation.py`, see below; prints JSON) |
| dialogue | answer correctness, source match, superseded-citation count (`benchmarks/dialogue.py`, see below) |

### Status benchmark (Phase 30)

`uv run python -m benchmarks.run status` (`benchmarks/run.py` takes the benchmark name: `status`,
`tier0`, `graph`, `dialogue`, `ventilation`, `capitalisation` or `bundles`) runs `benchmarks/status.py`. For `sirh` S with the `default`, `relocations` and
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

### Graph benchmark (Phase 34, AI7)

`uv run python -m benchmarks.run graph [--size S|M|L] [--engine relate|ladybug|both]` (defaults: size
`M`, both engines) runs `benchmarks/graph.py` on the `sirh` corpus. It builds the base, writes the
ground truth into the graph (`tests/support/graph_truth.py`), then measures each engine in a child
process: rebuild time, query p50 and p95 for the journey query set, disk size and peak memory. The
report goes to `benchmarks/reports/graph-<date>.md` (gitignored) and the exit code is 1 when a
budget fails. Budgets on M: rebuild under 120 s; p95 under 300 ms on every query of two hops or
fewer; peak memory at most 600 MB, gated for Relate only (LadybugDB, the opt-in engine, is
reported, not gated). Measured on M: rebuild 8.4 s (Relate) and 5.6 s (LadybugDB); p95 under 220 ms
on every journey query; peak memory 360 MB (Relate) and 648 to 657 MB (LadybugDB, over the budget;
a 128 MiB buffer pool changed nothing, so `BUFFER_POOL` stays 256 MiB). The graph holds the ground
truth only (about 18,000 nodes and 24,000 relations on M), so the figures are not like for like with
the POC-1 ones ([POC-1 graph](../poc/graph-engine.md)).

### Dialogue benchmark (Phase 34, AI7)

`uv run python -m benchmarks.run dialogue [--size S|M|L]` (default `M`) runs `benchmarks/dialogue.py`
on `sirh`. A model-free asker (`tests/support/scripted_dialogue.py`) follows the `tct-dialogue`
skill: `kb.search` in mode `any`, a re-rank of the hits by word stems, then `graph_query` for the
validity of each unit and for its source fragment. It answers the question set of the ground truth.
The report lists every miss. The exit code is 1 below 90 % correct, below 90 % cited from the right
fragment, or with any citation of a replaced decision or of a superseded document. Result: `sirh` S
24 of 24 correct and cited; `sirh` M 23 of 24 (question 17 picks a sibling unit). It measures
retrieval and citation, not the answer quality of a model.

### Phase 34 acceptance

`tests/journeys/test_phase34_acceptance.py` runs the graph, the discovery and the dialogue on the
`sirh` corpus with the scripted runtime. The default suite runs S on Relate: the dialogue, and a
graph rebuilt from the records equal to the one kept up to date by the writes (nodes and relations
with exact types); and the discovery, which samples, covers every zone and survives a restart
between rounds. Marked `slow`: the same on LadybugDB, both engines on the same records
holding the same graph, the discovery on M, and the dialogue on M.
`tests/support/graph_truth.py` writes the ground truth into the graph through `graph.upsert` and
`ku.upsert` (batches of 50 units and 20 contradictions), so the test exercises the product writes.
The main actors and the theme that the discovery writes are copies of the world model of the
generator (see [Security model](../../security-model.md), section 8).
`tests/mcp/test_graph_tools.py` also checks that the whole 59-statement fuzz list is refused over MCP
on both engines and leaves the graph unchanged.

### Ventilation benchmark (Phase 35, AJ7)

`uv run python -m benchmarks.run ventilation [--corpus sirh|household|labo] [--size S|M]
[--tier0]` (defaults `sirh`, `S`) runs `benchmarks/ventilation.py` and prints its report as JSON.
The taxonomy is the corpus's categories, with folder rules read from a 30 % sample; the user places
that sample; the stages are calibrated and then run on the other 70 %. The report holds the AMI,
the accuracy of the decided documents, the decided share (all stages, and stages 1 to 3), the
accuracy per stage and the thresholds. The model is scripted from the ground truth with a 10 %
error rate, and so is the local classifier (30 %) unless `--tier0` runs the real one
(`tct models pull` first). The figures measure the engine around the models, not the models. The
synthetic folders follow the categories closely (about 9 documents in 10 share the category of most
of their folder), so rules and neighbours do better than on a real tree.

### Phase 35 acceptance

`tests/journeys/test_phase35_acceptance.py` runs the same scenario on the S corpora with both
models scripted:

- AMI at least 0.8 and at least 60 % of the documents decided by stages 1 to 3, on the three
  corpora; at least 90 % of the decided documents right on `sirh` and `household`. `labo` reaches
  87 % and is not gated on accuracy.
- `sirh`: a plan with guesses below the policy waits for the user (no placement of the uncalibrated
  model conforms); once approved, each file is where the preview said, and the undo gives the tree
  back byte for byte.
- A run wholly within the policy applies with no approval, records `policy:v1` with a control
  sample, and can be undone.

`household` and `labo` are marked `slow`. The token and `Origin` refusals of the view server are in
`tests/web/test_http.py`. Real tier-0 numbers are not measured.

### Capitalisation benchmark (Phase 36, AK6)

`uv run python -m benchmarks.run capitalisation [--corpus sirh|household|labo] [--size S|M]
[--base <path>]` (defaults `sirh`, `S`) runs `benchmarks/capitalisation.py` and prints its report as
JSON. It initialises and scans a copy of the corpus, writes the ground truth into the graph, then a
model scripted from the value classes with a 10 % error rate calls `capitalise.set`; a scripted user
decides as the truth says and `capitalise.plan` drafts the plan. The report holds the agreement, the
confusion counts, `guarded`, `holders_proposed_for_trash` and `plan_guarded`. The figures measure
the engine around the model, not the model. `--base` scores the proposals already recorded in a base
made from that corpus (for example after a real client ran the journey there) and writes nothing.
Result on `sirh` S: agreement 0.94, no holder of a decision in force proposed for trash.

### Bundles benchmark (Phase 36, AK6)

`uv run python -m benchmarks.run bundles [--corpus sirh|household] [--size S|M]` (defaults `sirh`,
`M`) runs `benchmarks/bundles.py` and prints its report as JSON. It scans a copy of the corpus,
writes the ground truth into the graph without the planted contradictions, and runs the product's
`bundle.candidates`. A model scripted from the truth with a 10 % error rate only relates documents
that the candidates put together: it misses one true relation in ten, invents as many between
unrelated candidates, records the bundles with `bundle.upsert`, and declares a planted
contradiction when its two units are side by side. Relations are compared pair by pair: duplicates
(exact and near) and versions (through whole chains); `complements`, `contradicts` and reused
fragments are left out. The figures measure the engine around the model, not the model. Results:
`sirh` S F1 0.87 and 6 of 6 exact duplicates; `sirh` M precision 0.92, recall 0.88, F1 0.90, 80 of
80 exact duplicates, about 6,000 candidate groups, and all 53 planted contradictions among them.

### Phase 36 acceptance

`tests/journeys/test_phase36_acceptance.py` runs on the S corpora, with the judgement of bundles and
of value scripted at 10 % error:

- **Bundles** (`sirh`, `household`): every exact duplicate is found, the pairwise F1 is at least
  0.85, and every planted contradiction is open and listed by the health check.
- **Capitalisation** (the three corpora): at least 80 % of the proposals are the class of the truth,
  and no document that holds a decision in force is proposed for the trash. The approved plan
  trashes no such document, applies with no failed or skipped operation, and the undo gives the
  tree back byte for byte.

`household` and `labo` are marked `slow`. `labo` has no bundles step, and its `risk` units are left
out, because the `research_papers` profile does not define that type.

The beta scenario, also `slow`, runs the journeys in turn on one `sirh` M base: discovery, bundles
and their plan (trash duplicates, archive superseded), capitalisation, ventilation (its report is
printed, not gated), dialogue, then the health check. Every plan is then undone and the tree is back
byte for byte.

### Phase 37 acceptance

`tests/journeys/test_phase37_acceptance.py` runs in process on `sirh` S, with a fake provider and a
user price of 1.0 and 2.0 USD per million tokens (the criteria are listed in
[App & runtime](app-runtime.md#acceptance-criteria)):

- **Headless** (`test_headless_runs_analyse_then_file_the_sirh_corpus_with_their_cost`):
  `tct analyze --run --yes` serves its worklist to the end (`stopped` `done`, `remaining` 0, a price
  above 0); then a validated two-category taxonomy and `tct ventilate --llm --yes`: every document the
  model was given is placed (the `llm` count equals the items served and the moves, over 100), the
  default approval mode applies the plan, and the 14 documents of 157 left undecided (system files,
  protected files, pictures) have no text a model can read, so a second placement analysis offers no
  item.
- **Interactive journey** (`test_the_check_journey_runs_in_the_apps_dialogue_and_is_undone`): the
  `check` prompt as the app's dialogue screen runs it (`runtime.chat`, `job.status` and
  `runtime.chat_events` polled, `runtime.answer` as the `app` actor): `kb_status`, `kb_duplicates`,
  `plan_create`, `plan_add_ops`, `plan_preview`, `plan_apply`; the server asks the user once and the
  user accepts; the copies are gone and the canonical files stay; `plan.undo` restores the tree byte
  for byte; the turn reports a price.
- **Language** (`test_one_language_switch_moves_the_app_the_prompts_and_both_instructions`):
  `settings.save {language: fr}` as the app, then a new MCP session resolves `fr`, has the French
  instructions and prompt titles, and a headless run sends the French instructions; then
  `kb.set_lang de` (the base's pin) wins over the user's `fr`.

The rest is tested where the code is: the wizard's answer-file run then a second run with no change
(`tests/install/test_setup.py`, Ubuntu CI), the app's wizard (`tests/core/test_commands_setup.py`),
the catalogues (`tests/web/test_catalogues.py`) and the HTTP refusals (`tests/web/test_http.py`).

**View tests in four adapters** (`views/test/adapters.js`). The `describe.each(Object.keys(adapters))`
view tests (bundle, dashboard, review, capitalisation, bundles, subgraph, taxonomy, policy) run in
`bridge` (a fake MCP Apps `App`), `local`, `app` and `host`. `host` is the view's real
`@modelcontextprotocol/ext-apps` `App` talking to the SDK's own host side, `AppBridge`
(`@modelcontextprotocol/ext-apps/app-bridge`), over an in-memory link with no iframe; the host
answers `tools/call` (`oncalltool`) and records the messages the view sends to the conversation
(`heard`). `plan.test.jsx` has its own adapter list, with `app` and `host` added (the host also
checks the message to the conversation), and `app.test.jsx` has a test that opens a bundle from the
Reviews screen and the taxonomy from the Taxonomy screen through the full app with `view.load`.

**Placement copies.** `tests/core/test_ventilation.py::test_each_copy_left_undecided_is_an_item_of_its_own`
checks that a placement worklist offers every copy of identical files (the `duplicate` count is never
set when placing).

### Phase 38 acceptance (as built)

`tests/journeys/test_phase38_acceptance.py` (9 tests, about 10 s, none `slow`) runs on Linux in the
fake home of the journeys, with the in-memory registry and keyring:

- **Policy lock** (`test_the_machine_policy_locks_settings_and_providers`): an administrator's file
  (approval floor `always`, egress `local_only`, `routing.classify` pinned to `local`, an
  `allow.provider_hosts` list) over a user config that asks for less. Through the real client,
  `settings.get` lists the three locked settings and names the file; a `settings.save` that holds one
  locked value fails with `policy_locked` and writes nothing, not even the language of the same call;
  a save of the machine's own value passes; `runtime.provider_set` on a host outside the list is
  refused, on an allowed host it is saved. `test_the_cli_exits_3_on_a_value_the_policy_locks`:
  `tct setup --answers` with a provider outside the list exits 3 with `policy_locked` and writes
  nothing. `test_a_policy_file_a_user_wrote_locks_nothing` (POSIX, not as root): the same file, owned
  by the user, is ignored (`settings.get` says why) and the refused values save.
- **Explorer round trip** (`test_the_explorer_menu_round_trip_touches_only_its_own_keys`):
  `tct install explorer` writes the four verbs under both HKCU roots, each command line
  `<tct> explorer <action> "%V"`; a second run changes neither the registry nor the install manifest;
  `tct uninstall explorer` gives the registry back as it was, with another program's menu key and the
  HKLM policy key.
- **Connect and disconnect** (`test_everything_connected_then_uninstalled_leaves_no_trace`, once with
  `--keep-data` and once with `--remove-data`): a config file of the user's own for each of the six
  runtimes, and a skill of their own; `tct setup --answers` (language, a provider and its key, a
  base), then `tct install` of the six runtimes and `explorer`; then the command line of the MSI's
  `RemoveIntegrations` action, read from `telcontar.wxs` (`uninstall --all --keep-data`), or the same
  with `--remove-data`. After it, the files of the fake home are byte-identical to the snapshot taken
  before the install, the registry is as before, the keyring holds only another program's entry, the
  base (documents and `.tct/`) has the same sizes and times, and the output tells how to delete its
  `.tct/` by hand. Kept: the data folder stays, with no install record and the setup's settings taken
  back. Removed: the data folder is gone.
- **Release files** (no network): `telcontar.wxs` parses as XML (a per-user package whose version
  comes from the build); the MCPB manifest parses and its command is its `entry_point`; the Python
  files of `packaging/windows/` parse; the `pyproject.toml` version is canonical PEP 440
  (`tests/packaging/test_version.py` checks that `version.py` maps it); each line of
  `.github/pip-audit-exceptions.txt` that the `audit` job reads has an id, a reason and a
  `review by` date that has not passed. Whether `uv.lock` holds a vulnerable version the file does not
  cover needs the advisory databases: only the `audit` job of `ci.yml` checks it.

Proven only on Windows, not on Linux: the MSI install, upgrade and uninstall and the real right-click
menu (`packaging/windows/msi_check.ps1` in `windows-build.yml`, x64 and ARM64); the menu in a real
registry (`tests/install/test_explorer_windows.py`), the policy values in a real registry and the
owner-SID check of the policy file (`tests/core/test_machine_policy_windows.py`), both in
`ci-windows.yml`.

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

Causes found and fixed after the run: the view link was only in the text part of the result,
and opencode's code mode passes only the structured part to the model (now also `view_link`);
`tct install` did not write `TCT_HOME` into the runtime's server entry, so the server read another
home (English texts, another daemon whose restart voids the links); a category had a single rule
whose keys combine with AND (now a list of alternatives, and a name pattern without a wildcard is a
contained word); the taxonomy view allowed nesting beyond `max_depth`; an emptied folder left the
plan view's choices. Changed on the user's request: approving in a view applies the plan; after a
gesture in the page the runtime goes on by itself (`ui/message` in a client with views, the
`plan_wait` tool otherwise); the taxonomy reads as intents (receives, because, except) and a plan
under a taxonomy shows them first. Left as measures for later (ROADMAP backlog): `plan.apply` speed
on Windows, the first `search`, the discovery tool-call count, plan view readability, links that die
with the daemon, the R-05 Q3 truth.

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

*Implemented in Phase 37 so far (ADR-40):* the human values in the chat (AL10) and, in AL8, the
rows "Approve a plan" (a plan only of decided operations: validated bundle roles and capitalisation
choices; the validated taxonomy's placements run through the policy, below), "Approve a policy" (the
default policy, or the one in force carried over, comes in force with the taxonomy validation, with a
consent sentence) and "Placement by the model" (the `llm` stage has a floor of 0, so a placement at or
above the policy threshold conforms). `placement.plan` also leaves the unsure filings out. The default
approval mode is `policy`. The bundle row (AL9) is built too: the tool `bundle_review` lists the proposed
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
