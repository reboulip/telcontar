# Spec — Workflows (journeys)

Covers UC-DEC, UC-CAP, UC-BUN, UC-PDC, UC-VEN, UC-DIA, the health check (6.7), Q-09, Q-11, Q-14,
Q-27, Q-28, Q-29. Each journey ships as **a prompt** (to start it), **a skill** (to lead it) and
**tools** (to act). Every journey must complete with tools and prompts alone (ARCH-03).

Common rules:

- A journey reads the base sheet, status and working memory first (`kb/readme`, `kb/status`,
  `kb/memory`).
- Every file change goes through a plan ([Safety & policy](safety-policy.md)).
- Every long step is a job; the journey passes its ids back explicitly.
- Each journey has a **scripted acceptance scenario** on synthetic corpora, run by a scripted
  runtime (a deterministic fake LLM that answers from the corpus ground truth, with configurable
  error rate) — see [Testing & validation](testing-validation.md#scripted-runtime).

---

## UC-DEC — Discovery (Phase 34)

**Goal.** From an unknown directory to a confirmed identity sheet and an inventory report
("état des lieux"), reading as little as possible.

**Steps.** 1 pre-analysis without a model (inventory, folders, types, periods, duplicates,
metadata: `tct stats`) → 2 first picture: hypotheses on the map (theme, purpose, period, actors,
role of each zone) → 3 dialogue: the user confirms, corrects, orients → 4 reasoned sample (one
document per zone, pivot documents, extreme dates, outliers: `tct sample`) → 5 adjustment:
hypotheses confirmed or refuted, concepts and actors found → 6 inventory report. Loop 4–6 until
the stop criterion.

**Stop criterion.** Every zone has at least one document read; hypotheses stable over two rounds;
the user agrees.

**Sample size (Q-27).** 10 % of the base, capped at 30 documents per round, configurable.

**State kept.** Discovery session (`session_id`, resumable), hypotheses (status, confidence,
evidence), coverage per zone, sample read and the reason for each pick, versioned identity sheet,
first concepts and actors.

**Primitives.** Prompt `discover`; skill `tct-discover`; tools `kb_init`, `kb_scan`, `doc_text`,
`analyze`, `doc_set_metadata`, `graph_upsert`; resources `kb/readme`, `kb/status`; elicitation to
confirm hypotheses; MCP App "base map" (folders as proportional areas coloured by reliability,
d3-hierarchy) in Phase 37.

**Acceptance (synthetic IS/IT corpus, scripted runtime).** Identity sheet fields match the
generator's declared theme, period and main actors; documents read ≤ 30 per round and ≤ 3 rounds
for the medium corpus; session resumes after a daemon restart.

*Implemented in Phase 34 (AI5): the sampler, the session, the versioned sheet, the README rules, the
tools `discovery_sample` and `discovery_save`, the prompt `discover` and the skill `tct-discover`.
Where the code differs from the text above, the code is the rule: the sample has no "extreme dates"
pick (no date exists before the analysis), the stop criterion is computed on every call from zones
covered, a stable last round and the closed session, and the primitives are the two discovery tools
(see [MCP surface](mcp-surface.md#discovery-tools) and
[Repository](repository.md#base-identity-sheet-readmemd)). This item has no inventory
report.*

## UC-DIA — Dialogue (Phase 34; subgraph view Phase 37)

**Goal.** Ask the base in natural language and get sourced answers that follow the graph — no RAG
chain.

**Steps.** request → framing (sheet + glossary in context; request mapped to graph nodes and
periods) → retrieval (graph traversal from those nodes: neighbourhood, paths, community, bundle;
ranked by centrality and validity; full-text only for entry points and gaps) → deepen if needed
(targeted passages, other bundle members, the superseding version) → sourced answer (links to
records and passages; uncertainties and contradictions flagged) → iterate → persist on request
(`note_save` to `.tct/notes/`, memory instruction, state correction such as "this document is
obsolete" → a `SUPERSEDES` relation).

**Rule.** A superseded document is never cited as in force.

**Primitives.** Prompt `ask`; skill `tct-dialogue`; tools `graph_query`, `search`, `doc_get`,
`doc_text`, `note_save`; resources `concept/{id}`, `doc/{id}`, `kb/glossary`; fallback for the
subgraph view: list of paths or a Mermaid diagram in the answer. Since Phase 37 (AL4) the skill's
step 5 ends with `graph_show` once, with the ids the answer cites, which opens the subgraph view
(`ui://tct/subgraph`): the cited nodes and their neighbours, and a click opens a record or a passage.

**Acceptance.** On the IS/IT corpus question set (generator-made questions with known answers and
source fragments, e.g. "who validated the target architecture of work package 2?"): answer
correctness ≥ 90 % with the scripted runtime at 0 % error rate (tests the retrieval, not the
model), cited fragment = ground-truth fragment ≥ 90 %, zero citations of superseded documents as
current.

## UC-PDC — Classification plan, built iteratively (Phase 35)

**Goal.** Co-build a taxonomy level by level, then apply it safely, without reading the whole base.

**Steps.** optional instructions (logic: process, project/work package, type, period; max depth;
conventions) → level 1 proposal from available state (categories with definition, inclusion and
exclusion criteria, estimated count, examples) → validation (rename, merge, split, add, remove) →
refine level 2 only for large or heterogeneous categories, validate, repeat → simulation
(estimated distribution, unclassifiable share, empty or overloaded categories, technical checks)
→ plan (mkdir, moves, renames, folder READMEs) → approval → journaled, reversible execution.
Physical by default, virtual as an option (Q-09). Uncertain placements go to ventilation.

**State kept.** Versioned taxonomy YAML (categories, definitions, rules, examples, conventions),
status (draft, validated, applied), plan-vs-disk gaps, placement per document with confidence.

**Primitives.** Prompt `taxonomy`; skill `tct-taxonomy`; tools `taxonomy_save`,
`placement_suggest`, `plan_*`; resource `kb/taxonomy`; MCP App tree editor (drag and drop,
counts) with an elicitation fallback per level. Templates from the profile (Q-23).

*Implemented (Phase 35, AJ1, AJ3 and AJ6):* the versioned taxonomy and its templates,
`taxonomy_save` with its validation form, the resource `kb/taxonomy` with counts and plan-vs-disk
gaps, `tct taxonomy show|validate`, the prompt `taxonomy` and the skill `tct-taxonomy`,
`placement_suggest`, `placement_plan`, whose preview is the simulation of the moves, and the tree
editor view (names, parents, additions and removals; definitions are edited in the YAML file).
The folder READMEs are not there yet. See
[MCP surface](mcp-surface.md#taxonomy-tools) and [Placement tools](mcp-surface.md#placement-tools).

**Acceptance.** On each synthetic corpus, a taxonomy proposed from L1–L2 state reaches ≥ 0.8
adjusted mutual information with the generator's latent categories; simulated distribution equals
the applied one; full undo restores the original tree byte-for-byte.

## UC-VEN — Ventilation of unanalysed files (Phase 35)

**Goal.** File new or unanalysed documents into the target plan, with the right metadata, at the
lowest cost.

**Cascade.** A document leaves at the first stage whose confidence passes that stage's threshold:

| Stage | Means | Cost |
|---|---|---|
| 1 Rules | name patterns, extension, source folder, embedded metadata | none |
| 2 Neighbours | similarity with classified documents: names, titles, hashes | none, local |
| 3 Light classifier | tier-0 zero-shot classifier, one choice per taxonomy level | very low |
| 4 LLM | excerpt, then full text, through the runtime | high |
| 5 Human | batch review of the residue | human time |

*Implemented (Phase 35, AJ2 to AJ7):* stages 1 to 4 (each stage decides from 0.6, or from its
measured threshold after a calibration, see [Placement tools](mcp-surface.md#placement-tools)),
stage 5 as the batch review view, calibration (`tct ventilate --calibrate`), the approved policy
and `tct ventilate`. A plan holds at most 10,000 operations: a larger run is filed in several
passes, each plan made after the one before is applied (user decision, 2026-12-12). The per-stage
cost is only the ledger rows of the classifier and the model.
The acceptance runs with a scripted classifier and model (see
[Testing & validation](testing-validation.md#phase-35-acceptance)).

**Calibration.** Validated documents form a free evaluation set; precision and cost are measured
per stage and thresholds set from them (`tct ventilate --calibrate`).

**Autonomous mode (Q-14).** `tct ventilate` succeeds 1.x `--auto-class`: runs from the right-click
or a scheduled task, without line review, inside the approved policy, with a report and undo.
Since Phase 37 (AL3b) `tct ventilate --llm` also has the embedded runtime place the documents the
local stages left undecided (stages 3–4), after showing the estimate and asking (`--yes` for a
scheduled task); `tct analyze --run` does the same for the analysis worklist. Both are
[headless runs](app-runtime.md#headless-runs-al3b): one agent run per document, with the skill and only the tools of
that journey.

**State kept.** Per document: category, confidence, deciding stage, cost. Per base: calibration
report.

**Primitives.** Prompt `ventilate`; skill `tct-ventilate`; tools `placement_suggest` (stages 1–2),
`analyze` (3–4, job), `plan_*`; elicitation or MCP App for stage 5.

**Acceptance.** On synthetic corpora with ground-truth categories: overall placement accuracy
≥ 90 % with thresholds from calibration; stages 1–3 decide ≥ 60 % of documents when tier 0 is
installed; the report's per-stage cost matches the budget ledger.

## UC-BUN — Bundles (Phase 36)

**Goal.** Group documents on one subject, establish their relations, and publish a bundle sheet
that hides the complexity.

**Steps.** candidates without a model (exact duplicates by hash; near-duplicates by MinHash on text;
name families: v1, v2, final, dates; graph communities; pairs of units that could clash) → model
judgement group by group (common subject; relation per pair: duplicate, version of, supersedes,
complements, contradicts; with evidence: dates, "cancels and replaces", content) → contradictions
at KU level with a proposed resolution submitted to the user (Q-29) → role and rank of each
member (canonical, complementary, superseded, duplicate) → bundle sheet (synthesis, reference
document, members and roles, contradictions and resolutions, recommended actions) → actions by
plan (trash duplicates, archive superseded, folder README when the bundle is a folder). A bundle
may be virtual. Merging into a consolidated document is after 2.0 (Q-11).

**Primitives.** Prompt `bundles`; skill `tct-bundles`; tools `bundle_candidates` (job),
`bundle_upsert`, `ku_upsert`, `plan_*`; elicitation for arbitration; MCP App member comparison.
Bricks: MinHash/LSH written on `numpy`, RapidFuzz, `networkx` (Louvain). No `datasketch`, no
semantic similarity, no reranker and no tier-0 pre-sort ([ADR-14](../decisions.md#adr-14-local-inference-as-an-optional-extra-telcontarlocal-q-31)).

*Implemented in Phase 36 (AK1, AK2): prompt `bundles`, skill
`tct-bundles`, tools `bundle_candidates`, `bundle_upsert`, `ku_upsert` and
`contradiction_resolve`, resource `tct://bundle/{id}`, and the member comparison view
`ui://tct/bundle`, where the user changes roles, validates or rejects, and settles contradictions
(see
[MCP surface](mcp-surface.md#bundle-tools)).* A bundle records its subject, synthesis and members
with their role (one `canonical`); relations and contradictions stay in their own records, and each
role asks for an action (`duplicate`: trash; `superseded`: archive), which goes by a plan. The
model proposes; validating, rejecting and settling a contradiction are the user's. The graph has a
`Bundle` node with `MEMBER_OF` from each document.

*Links when a bundle is written* (among its members only; an ended link is marked `rejected`). A
rejection ends the `proposed` links and keeps the validated ones. Any other write ends the
`SUPERSEDES` links that point to the `canonical` member, and a person's write also those that point
to a `complementary` one. A model's write is refused when the user validated that another member
supersedes its `canonical` one, and a model never brings back a link the user rejected. A member
trashed since stays one, so the bundle can still be saved or rejected.

*Candidates (AK1; `telcontar.core.bundling`, see
[MCP surface](mcp-surface.md#bundle-candidates-and-registers)).* The
same base gives the same groups. The signals of a pair:

- `exact`: same content (the groups of `kb.duplicates`).
- `near`: estimated Jaccard of the word 5-grams of 0.5 or more (MinHash, 128 permutations, 32
  bands). A content with no text is compared by name only, and a warning says so.
- `name`: the same name once dates, version marks and copy words are removed, for a family of at
  most 12 documents (a longer one is a series, such as dated minutes); or, in the same folder with
  the same extension, a RapidFuzz `token_sort_ratio` of 90 or more (names that differ by numbers
  only are a series, not copies).
- `community`: a Louvain community of 2 to 12 documents on the graph of documents and the concepts
  and entities they speak of. Without knowledge units or relations there is none, and a warning asks
  for an `L3` analysis.
- `ku_pairs`: two units in force, of one type, about one concept, from two different texts, that no
  contradiction or replacement links yet. Identical statements (case and spacing aside) are skipped.
  At most 50 pairs per concept and unit type are kept, the closest wordings first (RapidFuzz
  `ratio`): a clash is most often the same sentence with another value. Every pair of a concept is
  compared, which takes minutes from some thousands of units.

`exact`, `near` and `name` join documents into groups of at most 30. Unit pairs and communities stay
groups of their own. A group lists at most 100 pairs. The groups of documents come first, surest
first; the groups whose only signal is `ku_pairs` can be many and come after all of them. A run is
kept in the local state of the machine, not in the base. Documents under `_archive/` are not
compared.

**Acceptance.** Against planted bundles: pairwise relation F1 ≥ 0.85 (duplicate, version of,
supersedes) with the scripted runtime at 10 % error; 100 % of exact duplicates found; planted
contradictions all surfaced.

## UC-CAP — Working documents vs documents to capitalise (Phase 36)

**Goal.** Estimate each document's capitalisation value in context, and extract what must outlive
it.

**Principle.** Value lies in knowledge units, not in the whole file: extract a steering deck's
decisions and rationale, then the deck may go to the archive.

**Steps.** criteria from the profile (adjustable) → KU extraction for analysed documents, targeted
analysis for the others → value per document with justification (density of durable KUs,
uniqueness — do they exist elsewhere?, status — superseded, draft —, type, age) → proposed
disposition by batch: reference, useful, contextual (archive after extraction), no value (trash)
(Q-28) → batch validation → plan. KUs stay in the base, linked to the archived document.

**Primitives.** Prompt `capitalise`; skill `tct-capitalise`; tools `ku_upsert`, `doc_set_metadata`,
`plan_*`; MCP App batch review (sorted table, grouped actions).

**Acceptance.** Disposition agreement with the generator's planted value classes ≥ 80 %; no
document holding an in-force decision KU is proposed for trash.

*Implemented in Phase 36 (AK3): prompt `capitalise`, skill `tct-capitalise`, tools
`capitalise_list`, `capitalise_set` and `capitalise_plan`, and the batch review view (see
[MCP surface](mcp-surface.md#capitalisation-tools)).* The model states a value and one reason per
document; the profile's thresholds turn the value into a disposition; the user decides in the view;
the plan is built from those choices only. Accepting sends the disposition that was on screen, and
is dropped if the proposal changed since. `contextual` documents go to
`_archive/<original folder>/`, `no_value` ones to the trash, and a document holding a decision in
force is never proposed for the trash or sent there by this plan; the guard also covers the
decisions read in earlier texts of an edited file. A document that changed since it was valued or
decided is in no plan until both are done again. Ventilation (its earlier runs and their plans
included) and bundle candidates ignore `_archive/`.

## Derived registers — `tct export` (Phase 36)

*Implemented in Phase 36 (AK4).* Four registers are views of the records, built on demand with no
model: the **decisions** log (decision units that are not rejected, with who decided, validity and
source), the **glossary** (validated concepts), the **actors** directory (people and organisations)
and the **chronology** (events and dated decisions). The index of the tree (`INDEX.md`) and the
manifest (`manifest.json`) are exported the same way. They are written into
`.tct/notes/registers/`, or into a folder of the base by a plan (`tct export`, tool `kb_export`; see
[MCP surface](mcp-surface.md#bundle-candidates-and-registers) and
[Repository](repository.md#derived-registers-tctnotesregisters)).

## Health check — `tct check` / prompt `check` (Phase 32 partial, Phase 36 full)

Reports, without re-reading content: duplicates; superseded documents still in a reference zone;
open contradictions; documents outside the plan; paths too long; non-conforming names; low-
reliability zones. Each finding links to the journey that fixes it.

*Implemented in Phase 36 (AK5; `telcontar.core.commands.check`): command `kb.check`, CLI
`tct check`, resource `tct://kb/check`, prompt `check` and skill `tct-check`.* It reads records and
state, proposes nothing and writes nothing. A finding is `{kind, status, count, reason, journey,
prompt, command, items, truncated}`, an item `{ref, path, detail, expected}`. `status` is `ok`,
`found` or `not_checked`; `reason` says why it was not checked, or checked only in part. With no
scan, every finding is `not_checked` (`no_scan`).

| `kind` | What it lists | Fixed by |
|---|---|---|
| `duplicates` | the copies beyond the canonical one | `check` (`tct duplicates`) |
| `superseded_in_reference` | superseded documents outside an archive folder (a folder named `_archive` or starting with `archiv` is not a reference zone) | `bundles` |
| `open_contradictions` | unresolved contradictions that change which document to read (since Phase 37, AL9; `tct contradictions` lists all), with their `why` (empty when the text is withheld) | `bundles` (`tct contradictions`) |
| `outside_plan` | documents that do not fit the highest validated or applied taxonomy (`no_taxonomy` without one) | `ventilate` (`tct ventilate`) |
| `long_paths` | paths over 260 characters absolute or 400 relative | — |
| `nonconforming_names` | names that are not portable, end with a space or a dot, hold decomposed accents, or do not follow the naming convention (`expected` is empty when the text is withheld) | — |
| `low_reliability` | folders with a reliability below 0.5 and at least 3 documents | the skill `tct-analyse-document` (`tct analyze`) |

The naming convention is that of the approved policy, else of the applied or validated taxonomy,
else of the profile. With none, only the other name checks run (`no_naming_convention`).

Phase 32 ships the **duplicate-cleanup** slice (exact duplicates → trash plan for non-canonical
copies, canonical = oldest path in the most populated folder, or user choice). It is the first
end-to-end journey and the subject of gate G2.

*Implemented in Phase 32 (AG5): `kb.duplicates`, the MCP tool `kb_duplicates`, `tct duplicates`,
the prompt `check` and the skill `tct-check`* (see [MCP surface](mcp-surface.md#prompts)).

- **The journey.** `kb_status`, then `kb_scan` if the base is stale, then `kb_duplicates`, then
  `plan_create`, `plan_add_ops` (one `trash` op per non-canonical copy, with the reason
  `exact_duplicate_non_canonical`) and `plan_preview`. The user then approves the plan (in a form,
  or with `tct plan approve`) and `plan_apply` runs it. Nothing is deleted: the copies go to
  `.tct/bin/<plan_id>/`, and `tct undo` restores them.
- **`kb.duplicates`** is read-only. It looks at the live documents of the latest scan (a trashed or
  missing document is in no group) whose content id is shared. A group is `{content_id, canonical
  {doc_id, path}, copies [{doc_id, path}], paths}`, with `paths` all the paths sorted. The result is
  `{groups, files, extra}`: `extra` is the number of copies beyond the canonical ones. Groups are
  sorted by size (largest first), then by first path.
- **The canonical copy as built.** The spec text above ("oldest path in the most populated
  folder") is not what the code does literally: it is the first of the group under this order, a
  pure function of the scan:
    0. a copy the user set aside (excluded or quarantined) comes last, and so does a name that looks
       like a copy (`looks_like_a_copy`: "Copie de x", "Copy of x", "Kopie von x", "x - Copie",
       "x (2)"): the original name wins;
    1. the folder with the most documents (every document that is not missing, in the same folder
       as the copy);
    2. then the lowest `mtime_ns` (the oldest file, from the fingerprints of the local index; a
       file with no fingerprint sorts last);
    3. then the shortest path;
    4. then the path compared without case;
    5. then the raw path.

  The user can still choose another copy, because a plan only trashes what a person approved.
- **CLI.** `tct duplicates [--json]` calls `kb.duplicates`. The JSON is the core result (it gained
  `canonical`, `copies` and `extra`; `paths` stays), and the human output prints "(keep)" after the
  canonical path of each group.

## After 2.0 (from specification 6.7 and 11)

Continuous feeding (watched drop box, automatic ventilation, digest of proposals), scheduled health
check, derived-registers beyond the four shipped in Phase 36, handover file, expected-documents
completeness check, comparison of two states beyond `tct diff`, final-archiving preparation.
