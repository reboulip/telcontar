# Spec — Workflows (journeys)

A journey is a piece of work that the user starts and a runtime leads: discover a base, ask it questions,
file its documents. Each one ships as **a prompt** (to start it), **a skill** (to lead it) and **tools**
(to act). It must be able to finish with tools and prompts alone, in any client.

*References: ARCH-03, UC-DEC, UC-CAP, UC-BUN, UC-PDC, UC-VEN, UC-DIA, Q-09, Q-11, Q-14, Q-27, Q-28,
Q-29.*

| Journey | Prompt | Skill | View |
|---|---|---|---|
| [Discovery](#uc-dec-discovery) | `discover` | `tct-discover` | dashboard |
| [Dialogue](#uc-dia-dialogue) | `ask` | `tct-dialogue` | subgraph |
| [Classification plan](#uc-pdc-classification-plan-built-iteratively) | `taxonomy` | `tct-taxonomy` | taxonomy editor |
| [Ventilation](#uc-ven-ventilation-of-unanalysed-files) | `ventilate` | `tct-ventilate` | batch review |
| [Bundles](#uc-bun-bundles) | `bundles` | `tct-bundles` | member comparison, batch review |
| [Capitalisation](#uc-cap-working-documents-vs-documents-to-capitalise) | `capitalise` | `tct-capitalise` | batch review |
| [Health check](#health-check-tct-check-prompt-check) | `check` | `tct-check` | plan |
| [Prepare a profile](#prepare-a-profile-prompt-profile) | `profile` | `tct-profile` | profile editor (app) |

The user guide tells [how to run each one](../../../user-guide/journeys.md). The tools and their limits
are in [MCP surface](mcp-surface.md).

Common rules:

- A journey first reads the identity sheet, the status and the memory of the base.
- Every file change goes through a plan ([Safety & policy](safety-policy.md)).
- Every long step is a job.
- Each journey has an acceptance scenario on a synthetic corpus, with a [scripted
  runtime](testing-validation.md#scripted-runtime) instead of a model.

## UC-DEC — Discovery

**Goal.** From an unknown folder to a confirmed identity sheet, reading as little as possible.

**Steps**

1. Look at the base without a model: folders, types, periods, duplicates (`tct stats`).
2. Make hypotheses: theme, purpose, period, actors, the role of each zone.
3. The user confirms, corrects, orients.
4. Read a small sample, chosen by the core with a reason for each document.
5. Confirm or refute the hypotheses; note the concepts and the actors found.
6. Repeat 4 and 5 until the stop.
7. The user validates the sheet section by section, or comments on a section, which the model then writes
   again ([ADR-48](../decisions.md#adr-48-the-identity-sheet-is-for-its-readers)).

**Stop.** Every zone has a document that was read, the hypotheses did not change in the last round, and
the user agrees.

**Sample (Q-27).** 10 % of the base, at most 30 documents per round; both can be changed.

**State kept.** The session (it can be resumed), the hypotheses with their evidence, the coverage per
zone, the sample with its reasons, and every version of the sheet. See [Discovery
tools](mcp-surface.md#discovery-tools) and [Repository](repository.md#base-identity-sheet-readmemd).

**Acceptance.** The sheet matches the theme, the period and the main actors of the generator; at most 30
documents per round and 3 rounds on the medium corpus; the session resumes after a restart of the daemon.

## UC-DIA — Dialogue

**Goal.** Ask the base in natural language, and get sourced answers that follow the graph. There is no
RAG chain.

**Steps**

1. Frame the question with the sheet and the glossary: which nodes, which period.
2. Search for entry points, then walk the graph: neighbours, paths, bundles, validity.
3. Read passages where the graph is not enough.
4. Answer with links to the records and passages. Say what is uncertain or contradicted.
5. On request, save a note, add to the memory, or correct the state ("this document is obsolete" becomes
   a `SUPERSEDES`).

**Rule.** A superseded document is never cited as in force.

At the end of an answer the skill calls `graph_show` once, with the nodes that it cited. A client without
views gets a list of paths or a Mermaid diagram.

**Acceptance.** On the questions of the IS/IT corpus: at least 90 % right answers, at least 90 % cited
from the right fragment, and no superseded document cited as current. This tests the retrieval, not a
model.

## UC-PDC — Classification plan, built iteratively

**Goal.** Build a taxonomy with the user, level by level, then apply it safely, without reading the whole
base.

**Steps**

1. Take the user's instructions, if any: logic, depth, conventions.
2. Propose level 1: each category with what it receives, why, and its exceptions.
3. The user renames, merges, splits, adds or removes, then validates.
4. Refine level 2 only for the large or mixed categories.
5. Draft the plan; its preview is the simulation.
6. After the approval, apply it. The undo gives the tree back.

The taxonomy is physical by default (folders), or virtual (Q-09). Documents without a sure place go to
the ventilation. The templates come from the profile (Q-23). See [Taxonomy
tools](mcp-surface.md#taxonomy-tools).

*Not built:* a README per folder.

**Acceptance.** On each corpus, a taxonomy proposed from an `L1` or `L2` state reaches an adjusted mutual
information of at least 0.8 with the categories of the generator; the simulated distribution equals the
applied one; a full undo restores the tree byte for byte.

## UC-VEN — Ventilation of unanalysed files

**Goal.** File new documents into the taxonomy at the lowest cost.

A document leaves at the first stage that is sure enough:

| Stage | Means | Cost |
|---|---|---|
| 1 Rules | name patterns, extension, folder, metadata | none |
| 2 Neighbours | similar documents already filed: names, titles, hashes | none, local |
| 3 Light classifier | a small local model, one choice per level | very low |
| 4 LLM | an excerpt, then the full text, through the runtime | high |
| 5 Person | batch review of the rest | the user's time |

With a runtime, the model opens that review once per run (`placement_review`), after the last batch.

- **Thresholds.** A stage decides from 0.6, or from its measured threshold. `tct ventilate --calibrate`
  measures it on the documents that the user validated
  ([rules](safety-policy.md#thresholds-and-calibration)).
- **Autonomous run (Q-14).** `tct ventilate` runs from the right-click menu or a scheduled task, inside
  the approved policy, with a report and an undo. `--llm` also gives the undecided documents to the
  embedded runtime ([headless runs](app-runtime.md#headless-runs)).
- **Names.** With a naming convention in an approved policy, the plan also renames each document it files, and the new ones it does not file,
  when the fields of the name are sure enough; else the document keeps its name. In `policy` mode the plan
  runs alone only when every operation conforms; in `destructive_only` and `always` it waits.
- **Large runs.** A plan holds at most 10,000 operations, a rename counting as one. A larger run is filed in several passes, each
  plan made after the one before is applied.

See [Placement tools](mcp-surface.md#placement-tools).

**Acceptance.** On corpora with known categories: at least 90 % of the placements right with calibrated
thresholds; stages 1 to 3 decide at least 60 % of the documents. How it is met: [Phase
35](testing-validation.md#phase-35-placement).

## UC-BUN — Bundles

**Goal.** Group the documents on one subject, say how they relate, and publish one sheet that hides the
complexity.

**Steps**

1. Find candidate groups without a model (below).
2. The model judges each group: the common subject, and the relation of each pair, with its evidence.
3. It declares the contradictions between knowledge units. The user settles them (Q-29).
4. Each member gets a role: `canonical`, `complementary`, `superseded` or `duplicate`.
5. The user validates the bundle.
6. A plan sends the duplicates to the trash and the superseded documents to the archive. After a
   validation in a view, telcontar makes and applies it itself
   ([ADR-46](../decisions.md#adr-46-a-reviewed-bundle-acts-at-once)).

The model proposes; validating, rejecting and settling are the user's. A bundle records its subject,
synthesis and members. Relations and contradictions stay in their own records. Merging into one document
is after 2.0 (Q-11). See [Bundle tools](mcp-surface.md#bundle-tools).

**Links written with a bundle** (among its members only; an ended link is marked `rejected`):

- A rejection ends the `proposed` links and keeps the validated ones.
- Any other write ends the `SUPERSEDES` that point to the `canonical` member; a person's write also those
  that point to a `complementary` one.
- A model's write is refused when the user validated that another member supersedes its `canonical` one.
  A model never brings back a link that the user rejected.
- A member trashed since stays one, so the bundle can still be saved.

**Candidates.** The same base gives the same groups. *Code: `telcontar.core.bundling`; MinHash on
`numpy`, RapidFuzz, `networkx`
([ADR-14](../decisions.md#adr-14-local-inference-as-an-optional-extra-telcontarlocal-q-31)).*

| Signal | Two documents are joined when |
|---|---|
| `exact` | they have the same content |
| `near` | the estimated Jaccard of their word 5-grams is 0.5 or more (128 permutations, 32 bands) |
| `name` | their names are the same without dates, version marks and copy words (family of at most 12); or, in one folder with one extension, their `token_sort_ratio` is 90 or more |
| `community` | they are in one Louvain community of 2 to 12 documents, through the concepts and entities they speak of |
| `ku_pairs` | two units in force, of one type and one concept, may clash |

- A longer family of names, or names that differ by numbers only, is a series (such as dated minutes),
  not copies.
- A content without text is compared by name only, and a warning says so. Without knowledge units there
  is no `community`: a warning asks for an `L3` analysis.
- `ku_pairs` keeps at most 50 pairs per concept and type, the closest wordings first, because a clash is
  most often the same sentence with another value. It compares every pair of a concept, which takes
  minutes from some thousands of units.
- `exact`, `near` and `name` join documents into groups of at most 30. A group lists at most 100 pairs.
  The surest groups come first; those with only `ku_pairs` come last.
- Documents under `_archive/` are not compared. A run is kept in the local state of the machine.

**Acceptance.** Against planted bundles: a pairwise F1 of at least 0.85 with 10 % of errors in the
judgement; every exact duplicate found; every planted contradiction shown.

## UC-CAP — Working documents vs documents to capitalise

**Goal.** Say what each document is still worth, and keep what must outlive it.

**Principle.** The value is in the knowledge units, not in the whole file. Extract the decisions of a
steering deck, then the deck may go to the archive.

**Steps**

1. The model gives each document a value, with one reason. It asks these questions in order and stops at
   the first yes:

    | Question | Then | Value |
    |---|---|---|
    | Would someone open it again in ordinary work, or does it prove a commitment or a decision? | keep | about 0.9 (`reference`) or 0.6 (`useful`) |
    | Is its phase over and its result recorded elsewhere, while it holds details found nowhere else (a calculation, an old version, an exchange, raw notes)? | archive | about 0.35 (`contextual`) |
    | Does it hold nothing of its own (an extra copy, an empty file, an export that can be made again)? | trash | about 0.05 (`no_value`) |

    In doubt between the last two, it archives; a result recorded nowhere is recorded first. The reason
    names, for an archive, the document that holds the result.
2. The thresholds of the profile turn the value into a disposition (Q-28):

    | Disposition | What the plan does |
    |---|---|
    | `reference`, `useful` | nothing |
    | `contextual` | archives to `_archive/<original folder>/` |
    | `no_value` | sends to the trash |

3. The user decides in the review view, by batch. The model opens it once (`capitalise_review`), after
   the last batch of values.
4. The plan is built from the user's choices only.

- **Guard.** A document that holds a decision in force is never proposed for the trash, nor sent there by
  this plan. The guard also covers the decisions read in earlier texts of an edited file.
- A document that changed since it was valued or decided is in no plan until both are done again. A
  choice is dropped when the proposal changed since it was on screen.
- The ventilation and the bundle candidates ignore `_archive/`.

See [Capitalisation tools](mcp-surface.md#capitalisation-tools).

**Acceptance.** At least 80 % of the dispositions agree with the planted value classes; no document that
holds a decision in force is proposed for the trash.

## Derived registers — `tct export`

Four registers are views of the records, built on demand without a model:

- **decisions:** the decision units that are not rejected, with who decided, the validity and the source;
- **glossary:** the validated concepts;
- **actors:** people and organisations;
- **chronology:** events and dated decisions.

The index of the tree (`INDEX.md`) and the manifest are exported the same way. They go to
`.tct/notes/registers/`, or into a folder of the base by a plan. The file rules are in
[Repository](repository.md#derived-registers-tctnotesregisters). `tct ventilate` and the `ventilate` skill
complete the ones already exported (`kb.export`, `refresh`).

## Health check — `tct check` / prompt `check`

`kb.check` lists what deserves attention, from the records and the state. It reads no content, proposes
nothing and writes nothing. *Code: `telcontar.core.commands.check`.*

| `kind` | What it lists | Fixed by |
|---|---|---|
| `read_by_hand` | documents whose text could not be read (the reason is in `detail`), one for each content | [Documents to read by hand](app-runtime.md#documents-to-read-by-hand-bl46) (`tct app`) |
| `duplicates` | the copies beyond the canonical one | `check` (`tct duplicates`) |
| `superseded_in_reference` | superseded documents outside an archive folder (`_archive`, or a name that starts with `archiv`) | `bundles` |
| `open_contradictions` | those that [change which document to read](knowledge-model.md#contradictions-q-29) | `bundles` (`tct contradictions`) |
| `outside_plan` | documents that do not fit the highest validated or applied taxonomy | `ventilate` (`tct ventilate`) |
| `long_paths` | over 260 characters absolute, or 400 relative | – |
| `nonconforming_names` | names that are not portable, end with a space or a dot, hold decomposed accents, or break the naming convention | `check` (`tct rename`) |
| `low_reliability` | folders with a reliability below 0.5 and at least 3 documents | the skill `tct-analyse-document` (`tct analyze`) |

- A finding is `{kind, status, count, reason, journey, prompt, command, items, truncated}`; an item is
  `{ref, path, detail, expected}`.
- `status` is `ok`, `found` or `not_checked`. `reason` says why it was not checked, or only in part:
  `no_scan`, `no_taxonomy`, `no_naming_convention`.
- The naming convention is that of the approved policy, else of the taxonomy, else of the profile. `{type}` is
  the label of the type in the policy's `naming.lang` (the type's id when a policy has none), else in the base's
  language. A name that is the wanted one plus the number that a collision added (`name (2).pdf`) is not
  reported.
- `why` and `expected` are empty when the policy withholds the text from the caller.
- `read_by_hand` leaves out the documents that were only read in part: else a base that was only scanned
  would report all its files.

**New since last time (BL11).** `kb.check_new`, for the user only, runs the same check and returns only the
count, by kind, of the findings that its last call did not have. What it saw is kept in the local state of
the base on this machine (`check.json`), never in the folder. Before a scan it returns nothing, and the
first time all findings are new. A kind that is `not_checked` keeps what was known. The app's
[dashboard](app-runtime.md#the-app-shell) shows it.

**The clean-up of duplicates** is the journey of the prompt `check`: status, scan if needed,
`kb_duplicates`, then a plan with one `trash` per extra copy (reason `exact_duplicate_non_canonical`).
The user approves it. The copies go to the trash, and `tct undo` brings them back.

**Names.** The same journey proposes one naming convention (`policy_propose`, `naming` only), not a list of
renames. The user sees names before and after and approves or corrects it; the renames then run, or wait
as a plan when the approval mode asks for each one. `tct undo` puts the old names back. Two versions of a
document with the same title get the same name, so the second gets ` (2)`: a version mark of the old file
name is lost unless the pattern has a field for it.

**Which copy to keep.** The first one in this order; the same scan always gives the same answer:

1. not set aside by the user (excluded, quarantined), and without a copy-like name ("Copie de x", "Copy
   of x", "x (2)");
2. in the folder that holds the most documents;
3. the oldest file (`mtime`);
4. the shortest path;
5. the first path in alphabetical order.

The user can choose another copy, because a plan trashes only what a person approved.

## Prepare a profile — prompt `profile`

The assistant reads the identity sheet and a small sample of documents, and drafts the document types and
fields that are missing, as differences from a shipped profile (`extends`). It checks the draft with
`profile_draft` and saves nothing: the user reads it and saves it in the app. Documents already analysed
keep their values until they are read again (`reproduce_by`), at the full cost. See
[Profiles](profiles.md#prepare-a-profile-with-the-assistant).

## After 2.0

A watched drop box, a scheduled health check, more registers, a handover file, a check of expected
documents, a comparison of two states beyond `tct diff`, and the preparation of final archiving.
