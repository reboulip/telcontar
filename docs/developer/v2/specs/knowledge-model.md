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
  marker lines and with whitespace collapsed. The graph does not store fragment nodes yet (Phase 34).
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

## Contradictions (Q-29)

Two KUs about the same concept with incompatible statements create a **Contradiction** object
(record kind `contradiction`): the KUs, detection evidence, a proposed resolution (most recent,
most official, or to arbitrate), status `open` → `resolved`. Only the user resolves; the record
stores who, when and the justification. Resolution sets the losing KU's validity to `replaced`.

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

## Acceptance criteria

1. Fragmenting every format of the synthetic corpora yields the expected fragment count per
   document (ground truth in the manifest), with poor-fragment merges applied.
2. Graph rebuilt from records == graph built incrementally (node and relation sets, properties).
3. On the IS/IT synthetic corpus, the planted contradictions are all detected as `open`
   contradictions after the bundles journey (recall 100 % on planted ones; precision reported).
4. `graph_query` rejects every write clause in a fuzzed list of 50 Cypher strings.

## G0 amendments (2026-12-05)

- Graph engine (D-01): Relate 1.5.0 is the default, LadybugDB 0.23.0 the fallback, both behind the
  graph access layer and one contract test suite. SQLite tables stay the last resort.
- Add the `DECIDED_BY` relation to the core ontology.
- `graph_query` accepts allow-listed Cypher only (single statement, reading clauses). With
  Relate it also runs on the read-only handle and passes an `EXPLAIN` check.
- Entry points are accent-insensitive: Relate folds accents; the LadybugDB fallback needs folded
  text or FTS5 from `state.db`.
