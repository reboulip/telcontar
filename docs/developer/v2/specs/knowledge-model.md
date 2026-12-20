# Spec — Knowledge model and graph

Covers MEC-07 (domain history), MEC-08, MEC-09, MEC-10, MEC-11, MEC-19, Q-07, Q-08, Q-29, Q-30,
ADR-09, ADR-16, ADR-17. Implemented in Phases 33 (fragments) and 34 (graph, concepts, KUs).

## Principle

The document is the unit of identity and action; the fragment is the unit of knowledge. Mentions,
entities and knowledge units attach to fragments, then aggregate to the document. The graph is a
**projection** of the text records in `.tct/records/graph/` and `.tct/records/ku/`, rebuildable
without model cost.

## Core ontology (MEC-09) — common to all profiles

| Node | Holds | Notes |
|---|---|---|
| `Document` | `doc_id`, current `content_id`, path, type, title, date, level | relations between documents: `SUPERSEDES`, `VERSION_OF`, `DUPLICATE_OF`, `COMPLEMENTS`, `CONTRADICTS` |
| `Fragment` | `fragment_id`, locator, text hash, token count | `PART_OF` → Document |
| `Folder` | relative path | physical location; `LOCATED_IN` (Document → Folder) |
| `Category` | taxonomy node id, version | `CLASSIFIED_IN` (Document → Category), `BROADER` between categories |
| `Concept` | SKOS: `prefLabel`, `altLabel[]`, definition, status | `BROADER`, `RELATED` between concepts; `ABOUT` (Document/Fragment/KU → Concept) |
| `Person` | name, aliases (resolved), roles | `AUTHOR_OF`, `MENTIONED_IN`, `MEMBER_OF` → Organisation |
| `Organisation` | name, aliases, kind (entity, department, supplier) | `MENTIONED_IN` |
| `Event` | date, kind (milestone, dated decision, delivery), label | `INVOLVES` → Person/Organisation, `SOURCED_BY` → Fragment |
| `KnowledgeUnit` | type, statement, rationale, date, validity | `EXTRACTED_FROM` → Fragment, `ABOUT` → Concept, `CONTRADICTS` / `REPLACES` between KUs |
| `Bundle` | subject, synthesis, status | `MEMBER_OF` (Document → Bundle) with role |

Profiles add **domain types** as Concept sub-kinds (IS/IT: application, work package, deliverable,
governance body, milestone, risk), declared in the profile header.

### Relation properties

Every relation carries:

| Property | Meaning |
|---|---|
| `source` | as in field provenance (`fulltext`, `human`, `local_classifier`, …) |
| `producer` | model/rule and skill version |
| `confidence` | 0..1 |
| `evidence` | fragment ids and quotes |
| `valid_from`, `valid_to` | validity period (e.g. `LOCATED_IN` since a date; `SUPERSEDES` since a version) |
| `status` | `proposed`, `validated`, `rejected` |

Ending a relation sets `valid_to`; it never deletes it. The graph keeps link history, not only
present state.

## Fragments (MEC-19, Q-30)

| Format | Fragment | Locator |
|---|---|---|
| `.pptx` | one slide (notes included) | `#slide=N` |
| `.pdf` | one page | `#page=N` |
| `.docx`, `.md`, `.html` | one titled section (heading level ≤ 2; level 3+ stays inside) | `#section=<path>` |
| `.xlsx`, `.xls`, `.csv` | one sheet (large sheets: blocks of 200 rows) | `#sheet=<name>[,rows=a-b]` |
| `.msg`, `.eml` | one message (a thread export: one per message) | `#msg=N` |
| other text | blocks of ~1,500 tokens on paragraph boundaries | `#block=N` |

- Poor fragments — under 30 tokens of body text (title slide, near-empty page) — merge into the
  next fragment of the same document.
- Each fragment has its own text hash: slide reuse across decks is detected by equal hashes (and,
  later, by similarity).
- A modified document re-analyses only fragments whose hash changed.
- Cost: 10–100× more fragment nodes than documents. The graph stores fragment nodes; their text
  stays in the local text cache.

*Implemented in Phase 33 (`telcontar.core.extraction.fragments`, fragmenter `tct-fragment@1`); where
the code differs from the table and the rules above, the code is the rule:*

- Sizes are counted in **words**, not tokens: a unit is *poor* under 30 words of body text (heading,
  marker lines and table syntax not counted), and a text block is about 1,500 words. The stored
  `tokens` is `ceil(chars / 4)`.
- A poor unit merges into the next unit, and a trailing poor unit into the previous one. The merged
  fragment keeps the locator of the unit that absorbs the others, and lists the locators it covers
  (`units`): a request for `slide=1` resolves to the merged fragment.
- A section locator is `section=N` for a level-1 heading and `section=N.M` for a level-2 heading under
  it; text before the first heading is `section=0`. `.htm` is read like `.html`. A `.csv` is one
  sheet named `csv`. A message is always `msg=1`: there is no thread splitting yet.
- A unit of more than 3,000 words is cut on paragraph boundaries into `<locator>,part=N`.
- The fragment record (kind `fragment`, id `<content_id>#<locator>`) holds `seq`, `locator`, `units`,
  `text_hash`, `chars`, `tokens` and `fragmenter`. `text_hash` is the SHA-256 of the text without its
  marker lines and with whitespace collapsed. Since Phase 34 the graph projects each fragment record as
  a `Fragment` node (see [Graph engine and access layer](#graph-engine-and-access-layer-mec-08-adr-09)).
- The acceptance test compares the counts with the manifest for every document except one that has
  a unit over 3,000 words (see [Testing & validation](testing-validation.md#phase-33-acceptance)).

## Concepts and entities (MEC-10)

- Lifecycle of a discovered concept: `proposed` → `validated` | `merged` (into another, aliases
  transferred) | `rejected`. Proposal signals: frequency, dispersion across folders, centrality.
- Validated concepts form the glossary (`tct://kb/glossary`) with aliases: acronyms, synonyms,
  code names.
- Entity resolution: candidate pairs by name similarity (RapidFuzz, token-set ratio ≥ 85, initials
  rule "J. Dupont" ~ "Jean Dupont"), confirmed by the model, then by the human for low confidence.
  Merges are reversible (a merge is a record op, journaled).

*Implemented in Phase 34 (AI3; `telcontar.core.graph.lifecycle`, `resolution`, `telcontar.core.commands.concepts`
and `graph`). Where the code differs from the bullets above, the code is the rule:*

- **Lifecycle.** A node is `proposed` (default), `validated`, `rejected` or `merged`. There is no
  proposal by signals (frequency, dispersion, centrality) yet: the runtime proposes through
  `graph_upsert`. A concept's `concept_type` must be in the profile's `domain_concept_types`
  (`kb.profile` returns them as `concept_types`); none is always allowed, and a profile with no
  concept types, such as `generic`, refuses any.
- **Merge.** A `graph_upsert` node item with `id` and `merge_into` (and optionally
  `merge_confidence`, 0.6 when absent) merges a concept, person or organisation into another node of
  the same type (people and organisations are told apart by `kind`). The loser keeps its own record
  and gets `merged_into`, `status` `merged`, `merge_confidence` and `merged_by`; its names become
  aliases of the target, and relations are never rewritten: the graph follows `merged_into`
  (see [Projection](#graph-engine-and-access-layer-mec-08-adr-09)). Refused with `invalid_argument`
  (nothing is written): an event, an id that is not an existing node, a node of another type or
  kind, a merge into itself, a target that is not a root (the message gives its root), a node that
  is already merged into another one (unmerge it first), and `merge_into` together with `unmerge`.
  Merging again into the same target changes nothing. `unmerge` on a merged node clears
  `merged_into`, `merge_confidence` and `merged_by` and sets `status` `proposed`; it refuses a node
  that is not merged, and it invalidates the graph because the in-place `apply` does not see it.
  Every merge or unmerge also writes a `graph.merge` history event: `{kind, id, into (null for an
  unmerge), confidence (null for an unmerge), via, reason}`. `via` is `user`, `elicitation`, `chat` (a model relaying the
  user's word, gate G4) or the actor when a model merged alone.
- **Who may merge.**

  | Action | A model alone | Needs a person (the CLI user, an MCP form, or the user's word relayed in the chat) |
  |---|---|---|
  | `validated`, `rejected`, source `human` | no | always |
  | merge | confidence at least 0.8, and neither node validated by a person | confidence below 0.8 (0.6 when none is given), or either node validated by a person |
  | unmerge | the merge was made by a model | the merge was made by a person |

  "Validated by a person" means `status` `validated` with `status_by` `user`, `elicitation` or `chat` (the
  user's word relayed by a model, gate G4; `telcontar.core.graph.lifecycle.PERSON`), so a merge over
  such a node, or an unmerge of a merge made from the chat, needs a person too. Without
  a person the core raises `approval_required` with `data.reason` `person_needed`. A node that a
  person validated is not changed by a model, merge or not; a `validated` node is also left alone
  by a chat relay, except for an item that itself raises trust.
- **Effective aliases and root.** `lifecycle.root_id` follows `merged_into` (at most 16 hops).
  A root's effective aliases are its own aliases, then the names of everything merged into it,
  directly or through other merges, without duplicates (compared folded) and without its own
  preferred label. These functions read records only, so they work on a read-only base and without a
  graph engine.
- **Glossary.** `kb.glossary` returns the validated root concepts (not merged), sorted by folded
  label then id, with their effective aliases. At most 500 concepts (`count` is the total,
  `truncated` says whether it was cut); at most 20 aliases of 200 characters each; the label is cut
  at 200 characters, the definition at 300, each on one line, with forged document delimiters
  removed. `concept.get` takes a concept id, follows `merged_into` to the root and returns `{id,
  requested, pref_label, alt_labels, definition, concept_type, status, merged, source,
  confidence}`: `id` is the root, `requested` what was asked, `merged` the ids merged into it, the
  definition up to 2,000 characters; an unknown id is `invalid_argument`. It answers for a concept of
  any status, not only a validated one. When local-only mode withholds text from the caller
  (`text_withheld`), its `definition` is `null`; labels stay (see
  [Security model](../../security-model.md), section 8).
- **Resolution** (`resolution.candidates`, RapidFuzz `token_set_ratio`). For each person or
  organisation named in a `graph_upsert` call, the node outcome carries `similar`: up to 5
  `{id, name, score, rule}` among the live roots of the same type (the best of a root's names
  counts). Names are folded, dots and commas removed. Rules: `honorific` (score 100: the same name
  once `m`, `mr`, `mrs`, `ms`, `mme`, `mlle`, `dr`, `frau` and `herr` are removed), `initials`
  (score 90: same last token, the other tokens agree on their first letter and one side of each pair
  is a single letter, so `J. Dupont` ~ `Jean Dupont`), else `token_set` (score at least 85). Nothing
  merges: a candidate is a question for the model, then for the user. A bare surname matches every
  person with it, which is why a low-confidence merge asks a person. An item that merges or unmerges
  gets no `similar`.

## Knowledge units (MEC-11, Q-08)

Atomic, reusable statements extracted from documents.

**Common typology** (all profiles): `decision` (with rationale), `definition`, `requirement`,
`principle`, `lesson`, `commitment`, `reference_figure`. A profile may add types (IS/IT adds
`architecture_principle`, `risk`); it may not remove common ones.

```json
{"id": "01JD…", "type": "decision", "statement": "Le lot 2 retient l'architecture cible B.",
 "rationale": "…", "date": "2026-03-14", "validity": "in_force",
 "provenance": {"fragment": "sha256:…#slide=12", "source": "fulltext", "producer": "…",
                "confidence": 0.86},
 "about": ["concept:01JD…"], "status": "proposed"}
```

`validity`: `in_force`, `replaced` (by another KU), `contradicted` (open contradiction).

*Implemented in Phase 34 (AI4; `telcontar.core.graph.ku`, `telcontar.core.commands.ku`). Where the
code differs from the text above, the code is the rule:*

- **Types.** `ku_types(profile types)` is the seven common types, then the profile's `ku_types`
  (`kb.profile` returns the list as `ku_types`). A unit of another type is refused.
- **`ku.upsert`** (MCP `ku_upsert`) records units: `{id?, type, statement (1 to 2,000 characters),
  rationale?, date? (YYYY, YYYY-MM or YYYY-MM-DD), fragment, quote? (at most 1,000), source
  (excerpt, fulltext or local_llm; never human), producer, confidence (0 to 1), about (up to 10
  concept ids), replaces?, status (proposed or rejected)}`. At most 50 units and 20 contradictions per
  call. Every item is checked first; any problem raises `invalid_argument` with `data.errors` and
  nothing is written. A model never validates: `status` is `proposed` (default) or `rejected`, and
  a rejection needs no form (it only hides a proposal; this differs from `graph_upsert`, where
  `rejected` needs a person). `fragment` must be a live fragment record (the tool checks that it
  exists, not that the model read it this turn). `about` ids must be live, not rejected, and roots
  (a merged id is refused with the id to use).
- **Which unit.** With `id`, that unit is updated. Without it, the unit with the same fragment, type
  and folded statement is updated and keeps its spelling, else a new ULID is made. The call is
  idempotent: compared without `at`, a repeat gives `changed: false` and no history event. A unit
  whose `status_by` is `user`, `elicitation` or `chat` is not changed by a model. The record carries
  `status_by` (the actor), `provenance` `{fragment, quote?, source, producer, confidence}` and
  `validity`.
- **`replaces`.** The old unit gets `replaced_by` the new id and validity `replaced`. It is refused
  when the old unit is in an open contradiction (declare a contradiction instead), when a person set
  it, or when it is the unit itself. The graph projects `replaced_by` as one `REPLACES` edge from the
  replacing unit to the replaced one (relation id `REPLACES:<replaced id>><replacer id>`); the
  in-place `apply` drops that prefix when the unit is rewritten, so the incremental graph equals a
  rebuild.
- **Validity is derived**, never chosen: `replaced` if `replaced_by` is set, else `contradicted`
  while the unit is in an open contradiction, else `in_force`. Every write recomputes it for the
  units it touched, and the graph follows (the other unit's node is refreshed in place).
- **Result** `{units [{id, created, changed, validity}], contradictions [{id, status, created,
  changed}]}`. It returns no text. A `ku.upsert` history event `{units, contradictions, reason}` is
  written only when something changed.

## Contradictions (Q-29)

Two KUs about the same concept with incompatible statements create a **Contradiction** object
(record kind `contradiction`): the KUs, detection evidence, a proposed resolution (most recent,
most official, or to arbitrate), status `open` → `resolved`. Only the user resolves; the record
stores who, when and the justification. Resolution sets the losing KU's validity to `replaced`.

*Phase 34 (AI1) adds the record kind, stored in `.tct/records/graph/contradictions.jsonl`, and its
projection: a record `{kus: [a, b], status}` gives one `CONTRADICTS` edge between the two KUs
(`open` projects as `proposed`, `resolved` as `validated`).*

*Phase 34 (AI4) writes and resolves them. There is no automatic detection: the runtime declares a
contradiction through `ku.upsert` (`contradictions`, each `{ku_a, ku_b, why (1 to 1,000), evidence?,
proposed_rule (most_recent, most_official or arbitrate, default arbitrate), proposed_winner? (ku_a or
ku_b), confidence, producer}`). The record id is the two unit ids sorted and joined by `|`, so the
same pair is one record. It holds `{kus [low, high], about (the union of the units', at most 10),
why, evidence, proposed {rule, winner?}, source local_llm, producer, confidence, status open}`, and
both units become `contradicted`. Declaring a pair that is already resolved changes nothing.*

*`contradiction.list` (`status` `open` (default), `resolved` or `all`; `limit` 1 to 200, default 50)
returns `{items [{id, status, why, kus [{id, type, statement, validity, fragment}], proposed,
resolution, matters}], count, truncated}`, with every string on one line, cut and stripped of forged
delimiters (`matters`: see below). `contradiction.resolve` (`id`, `outcome` `winner` or `both_valid`, `winner`,
`justification` 1 to 2,000 characters) is for the user only: a model actor gets `approval_required`.
It sets `status` `resolved` and `resolution {outcome, winner?, by: user, via, at, justification}`.
With a winner, the loser gets `replaced_by` the winner and validity `replaced`; the winner is
`in_force` unless another open contradiction holds it. With `both_valid`, both go back to `in_force`
by the same rule, and a winner that an earlier resolution had replaced is back in force. The same
resolution again changes nothing. A `contradiction.resolved` history event is written. The user
resolves with `tct contradictions resolve` (see [Daemon & CLI](daemon-cli.md#cli-tct)) or, since
Phase 36, by accepting the form of the MCP tool `contradiction_resolve` (see
[MCP surface](mcp-surface.md#bundle-tools)); `resolution.via` is then `elicitation`.*

*Which contradictions matter (Phase 37, AL9; `telcontar.core.bundles.matters`).* A contradiction
**matters** when it changes which document to read: it is open (not `resolved`), none of its units
has been replaced (`replaced_by`), and its units come from at least two different contents that a
reader would both open. Those contents (`bundles.to_read`) are the documents live at the latest
scan, outside an archive folder (a folder named `_archive` or starting with `archiv`,
`placements.in_archive`), that no `SUPERSEDES` replaces, and that no non-rejected bundle calls a
`duplicate` or a `superseded` member. The bundle view and the `tct://bundle/{id}` resource list only
the contradictions that matter and give the number of the others in `others`; `kb.check` reports
only those under `open_contradictions`. `contradiction.list` and `tct contradictions` still list
them all, with the flag `matters` (the CLI marks them "(changes which document to read)").

## Domain history (MEC-07, part 2)

What the documents tell — milestones, decisions, deliveries — is `Event` nodes, dated and sourced.
It succeeds 1.x's `events.jsonl`. Migration imports 1.x events as `proposed` events with source
`migrated_1x`.

## Graph engine and access layer (MEC-08, ADR-09)

- `telcontar.core.graph` exposes a small interface: `upsert_nodes`, `upsert_relations`,
  `end_relation`, `query(cypher, params, limits)`, `neighbourhood`, `paths`, `communities`,
  `centrality`, `rebuild(records)`. Callers never see the engine.
- Engine: LadybugDB pinned to one version (Q-07), if Phase 0 POC-1 passes; otherwise plan B
  (DuckDB + DuckPGQ) or the SQLite control. The decision is recorded in [decisions](../decisions.md).
- `graph_query` (MCP) accepts **read-only** Cypher, rejects writes (`CREATE`, `MERGE`, `SET`,
  `DELETE`, `CALL` of write procedures) by parsing, and bounds results (default 200 rows, 2 s,
  depth ≤ 4). It returns rows **plus** the traversed subgraph and the path to each source, for the
  subgraph view.
- Rebuild from records is a job; acceptance: rebuild of the medium synthetic corpus in under 2 min
  (target, recalibrated by POC-1).

*Implemented in Phase 34 (AI1 and AI2, `telcontar.core.graph`): the access layer, both engines, the
projection, the rebuild, and the two commands `graph.query` and `graph.upsert` (MCP `graph_query`
and `graph_upsert`; see [MCP surface](mcp-surface.md#graph-tools)). The other calls of the list above
(`end_relation`, `neighbourhood`, `paths`, `communities`, `centrality`) do not exist. Since AI6
`graph.query` can also return the subgraph as text (`view` `paths` or `mermaid`), and `kb.search`
finds concepts, entities and units and marks what a newer document or unit replaced (see
[MCP surface](mcp-surface.md#dialogue-tools)). Where the code differs from the bullets above, the
code is the rule:*

- **Interface.** `KnowledgeBase.graph` is a `GraphStore` (`store.py`) with `rebuild()`,
  `run(cypher, params, limit=, timeout=2.0)` (returns `(columns, rows)`), `explain(cypher)`,
  `counts()`, `dump()`, `apply(changes)`, `invalidate()` and `close()`. Callers never see the
  engine. A node, a relationship or a path comes back as a plain dict whose `_type` is `node`,
  `relationship` or `path`. `GraphStore.engine` is the name of the engine in use. One single-thread
  executor per base owns the engine (Relate handles belong to the thread that opened them), so
  reads queue behind writes.
- **Who opens it.** Only the process that holds the writer lock: `KnowledgeBase.graph` raises
  `kb_read_only` on a read-only base. The engine opens on first use. `KnowledgeBase.close()` closes
  the graph after the records and before `state.db`.
- **Rebuild is synchronous.** `kb.rebuild` with scope `graph` or `all` (`tct rebuild --graph`,
  `--all`) is a command, not a job. It reports `nodes`, `relations` and `skipped` (records that gave
  no row: an unknown relation type, a dangling endpoint, a pair of labels the ontology forbids).
- **Engines.** `[graph] engine` in `config.toml` is `relate` (default; `relate-db` 1.5.0, a
  dependency) or `ladybug` (LadybugDB 0.23.0; the `ladybug` extra, also in the `dev` and `test`
  groups). The graph lives in `kbs/<kb_id>/graph/<engine>/`, so changing the engine costs one
  rebuild. Neither engine package is imported until a store opens: a missing package raises
  `not_supported` with a hint, an unknown name raises `config_invalid`. An engine whose files
  cannot be opened is renamed to `<engine>.corrupt-<pid>-<id>`, never deleted, and the graph
  starts empty. Relate loads in `UNWIND` batches of 5,000 and indexes `id` per label; its `EXPLAIN`
  classifies a statement as `r`, `w`, `rw` or `s`. LadybugDB uses typed tables with every
  `(from, to)` pair declared up front, loads by `UNWIND` (not `COPY`), and `explain` returns
  `None`; its buffer pool is 256 MiB (the graph benchmark measured 648 to 657 MB of peak memory on M, over
  the 600 MB budget, and a 128 MiB pool changed nothing, so it stays; see
  [Testing & validation](testing-validation.md#graph-benchmark-phase-34-ai7)). There is no full-text index in the graph:
  entry points come from FTS5 in `state.db`.
- **Freshness.** `kbs/<kb_id>/graph/<engine>.json` holds the `state` (`building`, `ready` or
  `stale`), the engine and its version, `GRAPH_SCHEMA` and the size and mtime of every record file
  the graph is projected from (`docs/`, `contents/`, `fragments/`, `ku/`, `graph/`,
  `bundles.jsonl`). A read that
  finds any difference rebuilds first, so a new engine version or a bumped `GRAPH_SCHEMA` also
  rebuilds. A rebuild writes `building` first, so a crash cannot leave a half-loaded graph that
  looks fresh. A writer of records calls `apply([(kind, id)])` after it flushed them (`graph.upsert`
  does; `graph.query` and `kb.rebuild` are the other users of the graph): the rows are applied in
  place only when the touched files are the only ones that changed and none of the
  records is a tombstone or a merge; otherwise `apply` returns `False` and the next read rebuilds.
  A change to a `doc`, `content` or `fragment` file is never applied in place. `apply` never opens
  the store, and `invalidate()` marks it `stale`. The rebuild and the in-place path call the same
  projection functions, so the two graphs are equal.
- **Ontology** (`ontology.py`, `GRAPH_SCHEMA` 2). Labels: `Document`, `Fragment`, `Folder`,
  `Category`, `Concept`, `Person`, `Organisation`, `Event`, `KnowledgeUnit`, `Bundle` (`Category`
  is declared but nothing projects it; since Phase 36 a `bundle` record gives a `Bundle` node, the
  subject as `name` and the synthesis as `detail`, and `MEMBER_OF` from each member document with
  its role; `graph_upsert` refuses a bundle as a relation end). Relation types:
  `PART_OF`, `LOCATED_IN`, `SUPERSEDES`, `VERSION_OF`, `DUPLICATE_OF`, `COMPLEMENTS`,
  `CONTRADICTS`, `CLASSIFIED_IN`, `BROADER`, `RELATED`, `ABOUT`, `AUTHOR_OF`, `MENTIONED_IN`,
  `MEMBER_OF`, `INVOLVES`, `SOURCED_BY`, `EXTRACTED_FROM`, `REPLACES`, `DECIDED_BY`, `LEADS` and
  `SUPPLIES`, each with its allowed `(source, target)` label pairs. Every node has the same string
  columns: `id`, `name`, `alt` (a JSON list), `kind`, `date`, `status`, `validity` (KUs only) and
  `detail`. Every relation has `id`, `src`, `dst`, `role`, `source`, `producer`, `confidence`,
  `evidence` (JSON), `valid_from`, `valid_to` and `status`. An empty value is NULL, never `''`.
- **Projection** (`projection.py`, pure: no engine, no file).
  - `Document`: `name` is the `title` field, else the file name; `kind` the `type` field; `detail`
    the path; `status` `present` or `missing` (a missing document stays a node).
  - `Folder`: a base-relative POSIX folder (`.` for the root). `LOCATED_IN` has one edge per entry
    of the document's `locations`, with `valid_to` set when that location ended.
  - `Fragment`: one node per fragment record; `PART_OF` goes to every present document that has the
    fragment's content id.
  - Concept (`concept_type` is the `kind`), entity (`person` or `organisation`), event (the label
    falls back to `sentence`) and KU (`statement` is the `name`, `rationale` the `detail`) give one
    node per record. A KU also gives `EXTRACTED_FROM` (`provenance.fragment`) and `ABOUT` (`about`).
  - A `relation` record keeps its keys `from` and `to` (plain ids). A `to` that is a content id (the
    migrated 1.x shape) fans out to every present document of that content. `merged_into` is
    followed (loop-safe), so relations land on the surviving node. A migrated relation (source
    `migrated_1x`) gets confidence 0.6 and producer `telcontar-1.x` unless the record says
    otherwise.
  - Relations derived from the records (`LOCATED_IN`, `PART_OF`) have producer `tct-graph@1`,
    confidence 1.0 and status `validated`.

## Acceptance criteria

1. Fragmenting every format of the synthetic corpora yields the expected fragment count per
   document (ground truth in the manifest), with poor-fragment merges applied.
2. Graph rebuilt from records == graph built incrementally (node and relation sets, properties).
3. On the IS/IT synthetic corpus, the planted contradictions are all detected as `open`
   contradictions after the bundles journey (recall 100 % on planted ones; precision reported).
4. `graph_query` rejects every write clause in a fuzzed list of 50 Cypher strings (checked in
   Phase 34, see [Testing & validation](testing-validation.md#cypher-allow-list-phase-34-ai2)).

## G0 amendments (2026-12-05)

- Graph engine (D-01): Relate 1.5.0 is the default, LadybugDB 0.23.0 the fallback, both behind the
  graph access layer and one contract test suite. SQLite tables stay the last resort.
- Add the `DECIDED_BY` relation to the core ontology.
- `graph_query` accepts allow-listed Cypher only (single statement, reading clauses). With
  Relate it also runs on the read-only handle and passes an `EXPLAIN` check. *As implemented in
  Phase 34 (AI2): the statement runs on the store's one handle, not on a read-only one, after the
  allow-list parser and, for an engine that can classify (Relate), an `EXPLAIN` check; see
  [MCP surface](mcp-surface.md#graph-tools).*
- Entry points are accent-insensitive: Relate folds accents; the LadybugDB fallback needs folded
  text or FTS5 from `state.db`.
