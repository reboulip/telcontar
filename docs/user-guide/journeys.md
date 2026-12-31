# Journeys

A **journey** is one job you do with a base: understand it, ask it questions, file it, clean it.
Each journey ships as a **prompt** (to start it), a **skill** (the procedure the model follows)
and **tools** (to act). You can start one:

- in your AI runtime: ask for it in your own words, or start its prompt (in Claude Code, prompts
  are slash commands such as `/mcp__telcontar__discover`);
- in the local app: **Conversations** (or a journey on the **Dashboard**), pick the journey, then **Send** (this uses the
  built-in runtime). You can add your own words; only a question needs them.
  Ctrl+Enter (Cmd+Enter on a Mac) also sends;
- for some journeys, from the command line or the Windows right-click menu.

Every journey reads the base's identity sheet, status and memory first. Every file change goes
through a [plan](how-it-works.md#plans).

| Journey | Prompt | Skill | Command line |
|---|---|---|---|
| [Discovery](#discovery) | `discover` | `tct-discover` | `tct sample` |
| [Conversations](#dialogue) | `ask` | `tct-dialogue` | — |
| [Taxonomy](#taxonomy) | `taxonomy` | `tct-taxonomy` | `tct taxonomy show`, `tct taxonomy validate` |
| [Ventilation](#ventilation) | `ventilate` | `tct-ventilate` | `tct ventilate` |
| [Bundles](#bundles) | `bundles` | `tct-bundles` | `tct contradictions` |
| [Capitalisation](#capitalisation) | `capitalise` | `tct-capitalise` | — |
| [Duplicates and health check](#duplicates-and-health-check) | `check` | `tct-check` | `tct duplicates`, `tct check` |
| [Profile](#prepare-a-profile) | `profile` | `tct-profile` | — |

Analysis has its own skill, `tct-analyse-document`: the other journeys use it when a document
needs a higher [knowledge level](how-it-works.md#knowledge-levels). `tct analyze` prepares it.

In the app, open the **Dashboard**, then **Analyse the documents**. Choose how much to read, then
**See the estimate**. Nothing is sent before you press **Start**. It stops by itself at twice the
estimate, and goes on if you leave the page.

---

## Discovery

**Goal:** know what an unknown folder is about, reading as little as possible.

1. Telcontar takes stock without a model: folders, types, periods, duplicates, file properties
   (`tct stats`).
2. The model proposes a first picture: theme, purpose, period, actors, the role of each zone.
3. You confirm, correct or orient it.
4. Telcontar picks a reasoned sample: one document per zone, pivot documents, outliers. By
   default 10 % of the documents, at most 30 per round (`[discovery]` in `kb.toml`).
5. The model reads the sample and confirms or refutes its hypotheses.

Rounds go on until every zone has a document read, the hypotheses stay stable over a round, and
you agree. The result is the base's **identity sheet**, in a marked block of the root
`README.md`. A session can be resumed later.

The sheet tells a person or an assistant who opens the folder how to use it: what it is for, where
to find what, the reference documents, names and filing, what to be careful with, the words to know,
the people and organisations. You validate it part by part, in the view the assistant opens or in the
app under **Reviews**, **What this base is**: **Accept** a part, or **Comment** on what is vague or
wrong. Your comment stays out of `README.md`; ask the assistant to discover the base again, and it
writes that part again. A base whose sheet has these parts cannot be read by telcontar 2.3 or older.

On Windows, **Telcontar → Discover this folder** in the right-click menu makes the folder a base
if needed, scans it, and opens the app's conversations on this journey.

## Conversations {#dialogue}

**Goal:** ask the base questions in plain language and get answers with their sources.

The model maps your question to concepts, people and periods, follows the knowledge graph from
there, and reads the passages it needs. Each answer cites its documents and passages, and flags
doubts and contradictions. A document that a newer one replaces is never cited as current.

- In a runtime with MCP Apps, or in the app, the answer can open a **subgraph** view: the nodes it
  cites and their neighbours. A click opens the record or the passage.
- On request, the model saves a note in `.tct/notes/`, adds a durable instruction to
  `.tct/memory.md`, or records a correction ("this document is obsolete").

## Taxonomy

**Goal:** build a classification plan with the model, level by level, then apply it safely.

1. Optional instructions: the logic (process, project, type, period), the depth, conventions.
2. The model proposes a first level from what telcontar already knows, or from a template of the
   profile. Each category has a definition, criteria, a count and examples.
3. You rename, merge, split, add or remove categories. The **taxonomy editor** view shows the tree
   with its counts.
4. Large or mixed categories get a second level, and so on.
5. You **validate** the taxonomy (in the view, in a form, or `tct taxonomy validate`).
   Validating also puts its approval policy in force: from then on, sure filings run without
   asking you ([Approval and policy](approval-policy.md)).
6. The model proposes where each document goes. The plan's preview is the simulation; you approve
   it, and it is applied and journaled.

Categories are folders by default. A category can also be virtual: a label on the document, with
no move. Taxonomies are versioned in `.tct/taxonomy/`; `tct taxonomy show` lists the categories
with their documents.

## Ventilation

**Goal:** file new or not yet analysed documents into the taxonomy, at the lowest cost.

A document leaves at the first stage that is sure enough:

| Stage | Means | Cost |
|---|---|---|
| 1 Rules | name patterns, extension, folder, file properties | none |
| 2 Neighbours | similar names, titles and contents among filed documents | none, local |
| 3 Local classifier | a local model, one choice per level (opt-in: `classify = "local"`) | very low |
| 4 Model | an excerpt, then the whole text, through a runtime | high |
| 5 You | the **batch review** view, for what is left | your time |

```bash
tct ventilate                 # local stages; applies the plan when it needs no approval
tct ventilate --llm           # also asks the built-in runtime about the undecided documents
tct ventilate --calibrate     # measure each stage against the filings you chose
```

`tct ventilate` never approves. Under the [policy](approval-policy.md#the-policy), a plan of sure
filings applies alone. Otherwise the command stops with the plan id, and the plan waits for you. It
prints the operations to check by hand and the `tct undo` hint. A plan holds at most 10,000
operations: on a larger base, run the command again after each plan.

**Names.** With an approved [naming convention](approval-policy.md#rename-by-a-convention), the plan
also renames each document it files, and the new ones it cannot file yet. A document with a missing or unsure field is filed and keeps its
name. In the plan, a document moved and renamed is one line. Take it out, and its move, category and new
name are dropped together; send it to another folder, and it keeps the new name. The command counts both
("12 moves, 9 renames"). For the whole base, use `tct rename`, or **Apply the naming convention** on the
app's dashboard.

**Registers.** Then `tct ventilate` looks at the [registers](#registers) you exported before and adds what
the new documents bring. It names the ones it leaves to you: those you edited, and those in a folder of the
base. It also says how many new documents are not analysed: only an analysis fills the names and the registers.

**Calibration** compares each stage with the filings you chose. A stage's threshold becomes the
lowest confidence from which it is right at least 95 % of the time, over at least 20 cases.

With an assistant, the review opens once per run, after the last batch of proposals. In the app, the
page of an applied plan has an **Undo** button.

**In the review view** each row has the proposed folder selected. Tick the rows you agree with, or
pick another folder, which ticks the row too; a group has its own list for all its rows. Nothing is
saved until you press the button at the bottom (**Confirm 12 placements**). If a proposal changed
meanwhile, the view says how many decisions were not saved. The review of capitalisation and of
bundles works the same way.

On Windows, **Telcontar → Ventilate new files** in the right-click menu scans the base and runs
the local stages on that folder. When a plan waits for you, the app opens on its plans screen.

## Bundles

**Goal:** gather the documents about one subject, say how they relate, and keep only what
matters in view.

1. Telcontar finds candidates without a model: identical files, near-identical texts, name
   families (`v1`, `v2`, `final`, dates), groups in the knowledge graph, and knowledge units that
   may disagree.
2. The model judges each group: the subject, and the relation of each pair (duplicate, version
   of, supersedes, complements, contradicts), with evidence.
3. Each member gets a role: `canonical` (the reference), `complementary`, `superseded` or
   `duplicate`.
4. You validate or reject the bundle in the **bundle** view, change roles, and settle each
   contradiction (`tct contradictions` lists them; `tct contradictions resolve` settles one).
5. A plan carries out the roles: duplicates go to the trash, superseded documents to `_archive/`.

Validating, rejecting and settling are yours. When you validate a bundle in its view or in the batch
review, its files move at once; the page says how many before you click, and in the app an **Undo**
button follows. A file that another bundle keeps stays. The plan needs
[no other approval](approval-policy.md#plans-that-carry-out-your-own-decisions), unless your mode is
`always` or a member's content changed since: it then waits in the plans.

A bundle validated by a form in the conversation moves nothing by itself: the assistant then makes the
plan. A bundle validated before this never moves by itself either: in the app, open **Reviews**, then
**Documents that go together**, press **Compare** on the bundle, then **Move the files**.

## Capitalisation

**Goal:** decide what each document is still worth, keep its knowledge, and set the rest aside.

The value of a document lies in its knowledge units: a steering deck's decisions can outlive the
deck. The model extracts them, then states a value and one reason per document. It asks these
questions in order and stops at the first yes:

1. Would someone open it again in ordinary work, or does it prove a commitment or a decision?
   Keep it: a value of about 0.9 (reference) or 0.6 (useful).
2. Is its phase over and its result recorded elsewhere, while it holds details found nowhere else
   (a calculation, an old version, an exchange, raw notes)? Archive it: about 0.35.
3. Does it hold nothing of its own (an extra copy, an empty file, an export that can be made again)?
   Trash it: about 0.05.

In doubt between 2 and 3, it archives. The profile's thresholds turn the value into a disposition:

| Disposition | Plan |
|---|---|
| reference | stays |
| useful | stays |
| contextual | moves to `_archive/<original folder>/`; its knowledge units stay in the base |
| no value | goes to the trash |

You decide in the **batch review** view. The plan uses only your choices. A document that holds a
decision in force is never proposed for the trash.

## Duplicates and health check

**Duplicates.** `tct duplicates` lists the identical files, one group per content, and marks the
copy to keep with "(keep)". It prefers a name that does not look like a copy ("Copie de x" and
"x (2)" lose), then the folder with the most documents, then the oldest file. The `check` prompt
drafts a plan that moves the other copies to the trash. You approve it; `tct undo` brings them back.

**Health check.** `tct check` (or the `check` prompt, or the resource `tct://kb/check`) reports
without reading any content again. It changes nothing.

| Finding | Fixed by |
|---|---|
| documents whose text could not be read | [Documents to read yourself](#documents-to-read), in the app |
| duplicates | `tct duplicates`, the `check` prompt |
| superseded documents outside an archive folder | the `bundles` journey |
| open contradictions that change which document to read | `bundles`, `tct contradictions` |
| documents outside the taxonomy | `ventilate` |
| paths over 260 characters (or 400 within the base) | — |
| names that are not portable or do not follow the naming convention | the `check` prompt or [`tct rename`](approval-policy.md#rename-by-a-convention), for the convention |
| folders with low reliability | analysis (`tct analyze`) |

**In the app.** When you open a base, the **Dashboard** says in one line what the health check found new
since the last time, for example "New in this base:" with the number of duplicates. Click a part to go
where you deal with it. Each thing is new only once; `tct check` still lists everything. Opening a base
starts no scan: before the first scan, the line stays empty.

**Names.** The assistant proposes one naming convention, not a list of renames. You see examples, then
approve or ask for another form; the renames then run at once. See
[Rename by a convention](approval-policy.md#rename-by-a-convention).

## Documents to read yourself {#documents-to-read}

Some documents telcontar cannot read well: a scan, a protected or damaged file, or a document it
knows only in part. In the app, open **Reviews**, then **Documents to read yourself**.

The documents come one at a time, those that could not be read first, each with its reason. **Open
the file** shows it in the application your computer has for it (telcontar never opens a program or
a script). Say what it is in the fields, then **Save and next**, or **Skip**.

Every field that shows a value is saved as your answer, also the ones telcontar filled: check them
first. Your answer outranks what a model reads. When every field marked "needed" has a value, the
document leaves the list the next time you open it.

## Prepare a profile

**Goal:** document types and fields that fit your documents.

The assistant reads the identity sheet and a small sample, then drafts a [profile](profiles.md). Only you
can save it: see [Prepare a profile with the assistant](profiles.md#prepare-a-profile-with-the-assistant).

## Registers

`tct export` writes four registers built from the records, with no model: **decisions**,
**glossary** (validated concepts), **actors** and **chronology**, plus `INDEX.md` and
`manifest.json` on request. They go to `.tct/notes/registers/`; with `--to <folder>` they go into
the base through a plan. A file you edited by hand is never replaced.
