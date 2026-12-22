# Spec — Knowledge model and graph

What telcontar extracts from the documents, and how it links it: fragments, concepts, people, events,
knowledge units and contradictions, and the graph that joins them.

*References: MEC-07 to MEC-11, MEC-19, Q-07, Q-08, Q-29, Q-30, ADR-09, ADR-16, ADR-17.*

## Principle

The document is the unit of identity and action. The fragment is the unit of knowledge. Mentions,
entities and knowledge units (KUs) attach to fragments, then add up to the document.

The graph is a **projection** of the text records in `.tct/records/`. It can be rebuilt without model
cost.

## Core ontology (MEC-09)

All profiles share these nodes:

| Node | Holds |
|---|---|
| `Document` | path, type, title, state |
| `Fragment` | locator, text hash, tokens |
| `Folder` | a folder of the base |
| `Category` | a node of the taxonomy (declared; nothing projects it yet) |
| `Concept` | SKOS labels, definition, `concept_type` |
| `Person`, `Organisation` | name, aliases, roles or kind |
| `Event` | date, kind (milestone, decision, delivery), label |
| `KnowledgeUnit` | type, statement, rationale, date, validity |
| `Bundle` | subject, synthesis, status |

| Relations | Between |
|---|---|
| `SUPERSEDES`, `VERSION_OF`, `DUPLICATE_OF`, `COMPLEMENTS`, `CONTRADICTS` | two documents (`CONTRADICTS` also two KUs) |
| `REPLACES` | two KUs |
| `PART_OF`, `LOCATED_IN`, `CLASSIFIED_IN` | fragment → document; document → folder; document → category |
| `ABOUT` | document, fragment or KU → concept |
| `BROADER`, `RELATED` | concepts (`BROADER` also categories) |
| `EXTRACTED_FROM`, `SOURCED_BY` | KU → fragment; event → fragment |
| `AUTHOR_OF`, `MENTIONED_IN`, `MEMBER_OF`, `INVOLVES`, `DECIDED_BY`, `LEADS`, `SUPPLIES` | people, organisations, events, bundles |

A profile adds **domain types** as kinds of `Concept` (an IS/IT project: application, work package,
deliverable, risk). The exact label pairs of each relation are in `telcontar/core/graph/ontology.py`.

**Every relation carries** `source` and `producer` (as in field provenance), `confidence` (0 to 1),
`evidence` (fragment ids and quotes), `valid_from`, `valid_to` and `status` (`proposed`, `validated`,
`rejected`). Ending a relation sets `valid_to` and never deletes it, so the graph keeps the history of
the links.

## Fragments (MEC-19, Q-30)

A fragment is a contiguous slice of the text of a document. Its id is `<content_id>#<locator>`. *Code:
`telcontar.core.extraction.fragments`, fragmenter `tct-fragment@1`.*

| Format | Fragment | Locator |
|---|---|---|
| `.pptx` | one slide, with its notes | `slide=N` |
| `.pdf` | one page | `page=N` |
| `.docx`, `.md`, `.html`, `.htm` | one section, cut at headings of level 1 and 2 | `section=N`, `section=N.M`; `section=0` before the first heading |
| `.xlsx`, `.xls` | one sheet; over 200 rows, blocks of 200 rows | `sheet=<name>`, `sheet=<name>,rows=a-b` |
| `.csv` | the same, with the name `csv` | `sheet=csv` |
| `.eml`, `.msg` | one message; a thread is not split | `msg=1` |
| other text | blocks of about 1,500 words, cut between paragraphs | `block=N` |

- **Poor units.** A unit under 30 words of body text (a title slide, an almost empty page) merges into
  the next one; the last one, into the previous one. Headings, marker lines and table syntax do not
  count. The merged fragment keeps the locator of the unit that absorbs the others and lists them in
  `units`, so a request for `slide=1` finds it.
- **Long units.** A unit over 3,000 words is cut between paragraphs into `<locator>,part=N`.
- **Records.** A `fragment` record holds `seq`, `locator`, `units`, `text_hash`, `chars`, `tokens` and
  `fragmenter`. The text stays in the local cache.
- **`text_hash`** ignores the marker lines and the spacing. Equal hashes show a slide that several decks
  share. A modified document is read again only where the hash changed.
- *Known shortcut:* a CSV row is one line, so a quoted field with a line break counts as two rows.

## Concepts and entities (MEC-10)

A concept, a person, an organisation or an event is `proposed` (default), `validated`, `rejected` or
`merged`. The runtime proposes them with [`graph_upsert`](mcp-surface.md#graph_upsert). The
`concept_type` must be one of the profile's; none is always allowed.

*Code: `telcontar.core.graph.lifecycle`, `telcontar.core.graph.resolution`.*

**Merge.** `merge_into` merges a node into another of the same type.

- The loser keeps its record, with `merged_into`, `merge_confidence` and `merged_by`. Its names become
  aliases of the target. Relations are not rewritten: the graph follows `merged_into`.
- `unmerge` undoes it, and the node is `proposed` again. Each merge or unmerge writes `graph.merge` in
  the history.
- Refused with `invalid_argument`: an event, another type, a merge into itself, a target that is itself
  merged (the message gives its root), and a node that is already merged elsewhere.

| Action | A model alone | Needs a person |
|---|---|---|
| `validated`, `rejected`, source `human` | no | always |
| merge | confidence of at least 0.8, and no person validated either node | otherwise (a missing confidence counts as 0.6) |
| unmerge | a merge that a model made | a merge that a person made |

A person is the user at the CLI, a form, or the [user's word in the
chat](mcp-surface.md#the-users-word-in-the-chat). Otherwise the core raises `approval_required`. A model
never changes a node that a person validated.

**Similar names.** For each person or organisation in a call, the result gives up to 5 known nodes that
it may be (RapidFuzz). They are questions for the model, then for the user: nothing merges by itself.

| Rule | Score | Example |
|---|---|---|
| `honorific` | 100 | the same name without `Mme`, `Dr`, `Herr` and the like |
| `initials` | 90 | `J. Dupont` and `Jean Dupont` |
| `token_set` | 85 or more | the same words in another order |

A bare surname matches every person who has it. That is why a merge of low confidence asks a person.

**Glossary** (`kb.glossary`, `tct://kb/glossary`): the validated concepts that are not merged, with their
aliases and those of everything merged into them. At most 500 concepts, 20 aliases each; definitions are
cut at 300 characters. `concept.get` answers for a concept of any status, follows `merged_into` to the
root, and gives up to 2,000 characters. In local-only mode its `definition` is null for a caller that is
not local ([Security model](../../security-model.md), section 8).

## Knowledge units (MEC-11, Q-08)

A knowledge unit is one reusable statement taken from a document. *Code: `telcontar.core.graph.ku`,
`telcontar.core.commands.ku`.*

**Types** common to all profiles: `decision`, `definition`, `requirement`, `principle`, `lesson`,
`commitment`, `reference_figure`. A profile may add types (IS/IT adds `architecture_principle` and
`risk`); it cannot remove these.

```json
{"id": "01JD…", "type": "decision", "statement": "Le lot 2 retient l'architecture cible B.",
 "rationale": "…", "date": "2026-03-14", "validity": "in_force",
 "provenance": {"fragment": "sha256:…#slide=12", "source": "fulltext", "producer": "…",
                "confidence": 0.86},
 "about": ["01JD…"], "status": "proposed"}
```

**`ku.upsert`** records units: `{id?, type, statement (1 to 2,000 characters), rationale?, date? (YYYY,
YYYY-MM or YYYY-MM-DD), fragment, quote? (at most 1,000), source (excerpt, fulltext or local_llm),
producer, confidence, about (at most 10 concept ids), replaces?, status (proposed or rejected)}`.

- Every item is checked first. Any problem raises `invalid_argument` with `data.errors`, and nothing is
  written.
- `fragment` must exist; the tool does not check that the model read it. `about` ids must be live, not
  rejected, and not merged.
- **Which unit.** With `id`, that one. Without it, the unit with the same fragment, type and statement is
  updated; else a new one is made. The same call twice changes nothing.
- A model never validates a unit, and never changes one that a person set. A rejection needs no person,
  because it only hides a proposal.
- **`replaces`** marks the old unit `replaced_by` the new one. It is refused when the old unit is in an
  open contradiction (declare a contradiction instead), or when a person set it.
- The result gives ids, flags and validity, no text.

**Validity** is derived, never chosen: `replaced` when another unit replaces it, else `contradicted`
while it is in an open contradiction, else `in_force`.

## Contradictions (Q-29)

Two units that say incompatible things about the same concept. The runtime declares it; there is no
automatic detection. **Only the user resolves it.**

- **Record.** Its id is the two unit ids, sorted and joined by `|`, so a pair is one record: `{kus,
  about, why, evidence, proposed {rule, winner?}, source, producer, confidence, status}`. `rule` is
  `most_recent`, `most_official` or `arbitrate` (default). Declaring a pair already resolved changes
  nothing.
- **Declare** with `ku.upsert`: `{ku_a, ku_b, why (1 to 1,000), evidence?, proposed_rule?,
  proposed_winner?, confidence, producer}`. Both units become `contradicted`.
- **Resolve** with `contradiction.resolve`: `outcome` `winner` or `both_valid`, and a `justification`.
  The loser becomes `replaced` by the winner. With `both_valid`, both are in force again, unless another
  contradiction holds them. The record keeps who, when, how and why.
- **Where.** `tct contradictions resolve`, or the form of the MCP tool
  [`contradiction_resolve`](mcp-surface.md#contradiction_resolve). A model gets `approval_required`.

**Which contradictions matter.** A contradiction *matters* when it changes which document to read: it is
open, none of its units is replaced, and they come from two contents that a reader would both open. A
reader would not open a document in an archive folder, one that a `SUPERSEDES` replaces, or a `duplicate`
or `superseded` member of a bundle.

The bundle view, `tct://bundle/{id}` and the health check show only those (the bundle also gives the
number of `others`). `contradiction.list` and `tct contradictions` list them all, with the flag
`matters`.

## Domain history (MEC-07)

What the documents tell (milestones, decisions, deliveries) is `Event` nodes, dated and sourced. The
migration imports the 1.x events as `proposed`, with the source `migrated_1x`.

## Graph engine and access layer (MEC-08, ADR-09)

*Code: `telcontar.core.graph`. The two MCP tools are in [MCP surface](mcp-surface.md#graph-tools).*

**Engines.** `[graph] engine` in `config.toml` chooses one. Callers never see which one runs.

| Engine | Status | Notes |
|---|---|---|
| `relate` (Relate, `relate-db` 1.5.0) | default, a dependency | its `EXPLAIN` tells a read from a write |
| `ladybug` (LadybugDB 0.23.0) | the `ladybug` extra | typed tables; no such `EXPLAIN`; more memory ([benchmark](testing-validation.md#graph-benchmark)) |

- The files are in `kbs/<kb_id>/graph/<engine>/`, so a change of engine costs one rebuild.
- An engine package is imported only when a store opens. A missing one raises `not_supported`; an unknown
  name, `config_invalid`.
- An engine whose files cannot be opened is renamed `<engine>.corrupt-<pid>-<id>`, never deleted, and the
  graph is built again.
- The graph has no full-text index. Entry points come from [`kb.search`](safety-policy.md#search).

**Interface.** `KnowledgeBase.graph` is a `GraphStore`: `rebuild()`, `run(cypher, params, limit=,
timeout=2.0)`, `explain(cypher)`, `counts()`, `dump()`, `apply(changes)`, `invalidate()` and `close()`.
Nodes, relationships and paths come back as plain dicts with a `_type`.

- Only the process that holds the writer lock opens the graph; a read-only base raises `kb_read_only`.
- One thread per base owns the engine, because Relate handles belong to the thread that opened them. So
  reads queue behind writes.

**Freshness.** `graph/<engine>.json` holds the state (`building`, `ready` or `stale`), the engine
version, `GRAPH_SCHEMA`, and the size and mtime of every record file that the graph comes from.

- A read that finds a difference rebuilds first. A rebuild writes `building` first, so a crash cannot
  leave half a graph that looks fresh.
- A writer of records calls `apply`, which updates the graph in place only when nothing else changed. A
  merge, a tombstone or a change to a `doc`, `content` or `fragment` file leaves the work to the next
  read.
- Both paths use the same projection functions, so the two graphs are equal.
- `kb.rebuild` with `graph` or `all` is synchronous. `skipped` counts the records that gave no row: an
  unknown relation type, a missing end, or a pair of labels that the ontology forbids.

**Projection** (`projection.py`, without engine or file):

| From | To |
|---|---|
| document | `Document`: `name` is the title, else the file name; `kind` the type; `detail` the path; `status` `present` or `missing` |
| its locations | one `LOCATED_IN` per location; an ended one has `valid_to` |
| fragment | `Fragment`, with `PART_OF` to every present document that has this content |
| concept, entity, event | one node per record |
| KU | `KnowledgeUnit` (`name` is the statement, `detail` the rationale), `EXTRACTED_FROM`, `ABOUT`, and `REPLACES` from the replacing unit |
| contradiction | one `CONTRADICTS` between the two units (`open` is `proposed`, `resolved` is `validated`) |
| bundle | `Bundle` (`name` is the subject, `detail` the synthesis), and `MEMBER_OF` from each member with its role |

- Every node has the same text columns: `id`, `name`, `alt` (a JSON list), `kind`, `date`, `status`,
  `validity`, `detail`. An empty value is NULL.
- Relations end on the root of a merged node. A 1.x relation that points to a content goes to every
  present document of that content, with confidence 0.6 and producer `telcontar-1.x`.
- `LOCATED_IN` and `PART_OF` have the producer `tct-graph@1` and confidence 1.0.

## Acceptance criteria

1. Fragmenting every format of the synthetic corpora gives the expected number of fragments per document,
   with the poor ones merged. Checked in [Phase 33](testing-validation.md#phase-33-analysis), except for
   a document with a unit over 3,000 words.
2. The graph rebuilt from the records equals the graph built step by step (nodes, relations, properties).
3. On the IS/IT corpus, the planted contradictions are all `open` after the bundles journey.
4. `graph_query` rejects every write clause of a fuzzed list ([allow-list
   tests](testing-validation.md#cypher-allow-list)).
